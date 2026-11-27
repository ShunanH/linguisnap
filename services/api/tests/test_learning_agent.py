import asyncio
import json
from pathlib import Path

import pytest
from app.learning_agent import AgentRequest, Memory, run, tags_for
from app.schemas import SentenceAnalysis


def example(text="Ich ging.", gloss="go-PST", grammar="past tense"):
    return SentenceAnalysis.model_validate({"correctedSentence": None, "words": [{"original": text,
        "morphemes": [{"text": text, "type": "root"}], "morphemeLogics": [], "gloss": gloss,
        "glossLogics": [{"part": gloss.split("-")[-1], "meaning": grammar}], "translation": grammar}], "overallTranslation": grammar})


def request(**kwargs):
    return AgentRequest(systemInstruction="Return analysis JSON", **kwargs)


class Fake:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.calls = []

    async def __call__(self, system, user, max_tokens):
        self.calls.append((system, json.loads(user) if user.startswith("{") else user))
        value = next(self.responses)
        if isinstance(value, Exception):
            raise value
        return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def finish():
    return {"action": "finish"}


def search(q):
    return {"action": "search_memory", "query": q, "limit": 3}


def answer(ids=()):
    return {"answer": "Review the evidence.", "memory_ids": list(ids)}


def execute(req, mem, fake, **kwargs):
    return asyncio.run(run(req, mem, fake, **kwargs))


@pytest.fixture
def mem(tmp_path):
    return Memory(tmp_path / "memory.db")


def test_analysis_save_and_persistence(mem):
    f = Fake(example().model_dump())
    r = execute(request(mode="analyze", text="Ich ging.", save=True), mem, f)
    assert r["saved_id"] == 1 and r["metrics"]["model_calls"] == 1 and r["metrics"]["planner_calls"] == 0
    assert Memory(mem.path).search("PST")[0]["source"] == "Ich ging."
    assert mem.save("Ich ging.", example()) == 1
    assert len(mem.records()) == 1


def test_no_write_without_consent(mem):
    r = execute(request(mode="analyze", text="Ich ging."), mem, Fake(example().model_dump()))
    assert r["analysis"] and r["saved_id"] is None and mem.records() == []


def test_recall_zero_model_calls(mem):
    mid = mem.save("Ich ging.", example())
    r = execute(request(mode="recall", goal="PST"), mem, Fake())
    assert [m["id"] for m in r["memories"]] == [mid]
    assert r["metrics"]["model_calls"] == 0


def test_empty_recall(mem):
    r = execute(request(mode="recall", goal="PST"), mem, Fake())
    assert r["stop_reason"] == "no_matches" and r["metrics"]["tool_attempts"] == 1


def test_adaptive_observation_and_query(mem):
    mid = mem.save("Ich ging.", example())
    f = Fake(search("XYZ"), search("PST"), finish(), answer([mid]))
    r = execute(request(goal="Find my previous past tense example"), mem, f)
    assert r["cited_memory_ids"] == [mid]
    assert f.calls[1][1]["observations"][0]["result"]["count"] == 0
    assert f.calls[2][1]["observations"][1]["result"]["count"] == 1
    assert [t["args"]["query"] for t in r["trace"] if t["kind"] == "tool"] == ["XYZ", "PST"]


def test_compare_history_and_current(mem):
    mid = mem.save("Ich ging.", example())
    f = Fake(search("PST"), {"action": "analyze_text"}, example("Ich lernte.").model_dump(), finish(), answer([mid]))
    r = execute(request(goal="Compare", text="Ich lernte."), mem, f)
    assert r["analysis"] and r["cited_memory_ids"] == [mid]
    assert r["metrics"]["tool_attempts"] == 2 and r["metrics"]["model_calls"] == 5


def test_grammar_map_zero_model_calls(mem):
    mem.save("Ich ging.", example())
    r = execute(request(mode="map"), mem, Fake())
    assert any(g["category"] == "Tense / aspect / mood" and g["tags"][0]["tag"] == "PST" for g in r["grammar_map"])
    assert r["metrics"]["model_calls"] == 0


def test_reject_unknown_tool_and_recover(mem):
    f = Fake({"action": "arbitrary_sql", "query": "DROP TABLE lessons"}, search("PST"), finish(), answer())
    r = execute(request(goal="Review"), mem, f)
    assert r["metrics"]["guardrail_rejections"] == 1 and r["metrics"]["tool_attempts"] == 1
    assert mem.records() == []


def test_reject_bad_args_and_exhaust_planner(mem):
    f = Fake({"action": "search_memory", "query": "PST", "limit": 99}, {"action": "analyze_text", "text": "injected"}, "not json")
    r = execute(request(goal="Review"), mem, f)
    assert r["stop_reason"] == "planner_error" and r["metrics"]["guardrail_rejections"] == 3
    assert r["metrics"]["tool_attempts"] == 0


def test_duplicate_and_budget(mem):
    f = Fake(search("PST"), search("PST"), search("DAT"), answer())
    r = execute(request(goal="Review"), mem, f)
    assert r["stop_reason"] == "budget_exhausted"
    assert r["metrics"]["tool_attempts"] == 3 and r["metrics"]["tool_failures"] == 1
    assert any(t.get("error") == "duplicate_action" for t in r["trace"])


def test_analysis_failure_then_recovery(mem):
    f = Fake({"action": "analyze_text"}, "malformed", {"action": "analyze_text"}, example().model_dump(), finish(), answer())
    r = execute(request(goal="Explain", text="Ich ging.", save=True), mem, f)
    assert r["metrics"]["tool_failures"] == 1 and r["saved_id"] == 1
    assert r["metrics"]["tool_successes"] == 1


def test_missing_source_and_clarify(mem):
    f = Fake({"action": "analyze_text"}, {"action": "finish", "status": "clarify", "question": "Which sentence?"})
    r = execute(request(goal="Analyze that"), mem, f)
    assert r["stop_reason"] == "clarification" and r["answer"] == "Which sentence?"
    assert r["metrics"]["tool_failures"] == 1


def test_hallucinated_citation_rejected(mem):
    f = Fake(finish(), {"answer": "[M999]", "memory_ids": [999]})
    r = execute(request(goal="Review"), mem, f)
    assert r["stop_reason"] == "partial_synthesis_error" and not r["cited_memory_ids"]


def test_workflow_fixed_fallback(mem):
    mid = mem.save("Ich ging.", example())
    f = Fake({"steps": [search("unknown")]}, answer([mid]))
    r = execute(request(goal="Review", engine="workflow"), mem, f)
    assert r["metrics"]["planner_calls"] == 1 and r["metrics"]["tool_attempts"] == 2
    assert r["memories"][0]["id"] == mid


def test_deadline(mem):
    async def slow(*args):
        await asyncio.sleep(10)
        return "{}"
    r = execute(request(goal="Review"), mem, slow, timeout=0.02)
    assert r["stop_reason"] == "deadline_exceeded" and r["metrics"]["model_calls"] == 1
    assert any(t["status"] == "cancelled" for t in r["trace"])


def test_multilingual_and_sql_literal(mem):
    mem.save("我学习了", example("我学习了", "study-PFV", "完成体"))
    assert mem.search("完成体") and mem.search("PFV")
    assert not mem.search("'; DROP TABLE lessons; --")
    assert len(mem.records()) == 1


def test_invalid_analysis_not_saved(mem):
    r = execute(request(mode="analyze", text="test", save=True), mem, Fake({"words": [], "overallTranslation": ""}))
    assert r["stop_reason"] == "tool_error" and mem.records() == []


def test_tag_extraction():
    assert tags_for(example(gloss="go-PST.3SG")) == ["3SG", "PST"]


def test_star_migration_and_filter(tmp_path):
    import sqlite3
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE lessons(id INTEGER PRIMARY KEY, source TEXT NOT NULL, analysis TEXT NOT NULL, tags TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE(source, analysis))")
        db.execute("INSERT INTO lessons(source,analysis,tags) VALUES (?,?,?)", ("Ich ging.", example().model_dump_json(), '["PST"]'))
    mem = Memory(path)
    assert mem.records()[0]["id"] == 1 and not mem.records()[0]["starred"]
    assert mem.set_star(1, True)
    assert Memory(path).is_starred(1)
    assert mem.search("PST", starred_only=True)[0]["id"] == 1
    assert mem.set_star(1, False) and not mem.search("PST", starred_only=True)
    assert len(mem.records()) == 1


def test_combined_search_and_star_priority(mem):
    old = mem.save("ging", example("ging", "go-PST"))
    new = mem.save("lernte", example("lernte", "learn-PST"))
    perf = mem.save("gelernt", example("gelernt", "learn-PERF", "perfect"))
    mem.set_star(old, True)
    assert mem.search("PST")[0]["id"] == old
    assert {m["id"] for m in mem.search("PST PERF")} == {old, new, perf}
    r = execute(request(mode="recall", starred_only=True), mem, Fake())
    assert [m["id"] for m in r["memories"]] == [old]
    assert r["metrics"]["model_calls"] == 0
