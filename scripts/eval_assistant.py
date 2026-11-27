"""Small paired LIVE evaluation with synthetic fixtures, never the personal notebook.
Run from repo root: python scripts/eval_assistant.py --limit 4 --engine both
Operational checks are not a linguistic accuracy or full task-completion score.
"""
import argparse
import asyncio
import csv
import json
import math
import os
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services/api"))
from app.learning_agent import AgentRequest, Memory, run
from app.schemas import SentenceAnalysis


def sample(source, words, translation):
    return SentenceAnalysis.model_validate({"correctedSentence": None, "words": [
        {"original": word, "morphemes": [{"text": word, "type": "none"}], "morphemeLogics": [],
         "gloss": gloss, "glossLogics": [{"part": tag, "meaning": meaning} for tag, meaning in annotations],
         "translation": word} for word, gloss, annotations in words], "overallTranslation": translation})


def seed(db):
    # Hand-authored compact synthetic historical annotations, not a linguistic benchmark.
    fixtures = [
        ("Ich ging gestern.", [("Ich", "1SG.NOM", [("1SG", "first person singular"), ("NOM", "nominative")]), ("ging", "go-PST", [("PST", "past tense / Präteritum")]), ("gestern", "yesterday", [])], "I went yesterday."),
        ("Ich habe gelernt.", [("Ich", "1SG.NOM", [("NOM", "nominative")]), ("habe", "have-PRS", [("PRS", "present tense auxiliary")]), ("gelernt", "learn-PTCP", [("PTCP", "past participle")])], "I have learned."),
        ("Ich helfe dem Kind.", [("Ich", "1SG.NOM", []), ("helfe", "help-PRS", [("PRS", "present tense")]), ("dem", "DEF.DAT", [("DAT", "dative case")]), ("Kind", "child", [])], "I help the child."),
        ("Ich sehe den Hund.", [("Ich", "1SG.NOM", []), ("sehe", "see-PRS", []), ("den", "DEF.ACC", [("ACC", "accusative case")]), ("Hund", "dog", [])], "I see the dog."),
        ("Je ne parle pas.", [("Je", "1SG", []), ("ne", "NEG", [("NEG", "negation")]), ("parle", "speak-PRS", []), ("pas", "NEG", [("NEG", "negation")])], "I do not speak."),
    ]
    return [db.save(text, sample(text, words, translation)) for text, words, translation in fixtures]


# Expected IDs refer to the fixtures inserted in the fixed order above.
# Direct and complex results should be reported separately; open cases require manual answer scoring.
CASES = [
    dict(id="A1", category="direct", mode="analyze", text="Ich lese ein Buch.", required=["analyze_text"], need_analysis=True),
    dict(id="R1", category="direct", mode="recall", goal="DAT", required=["search_memory"], expected_ids=[3]),
    dict(id="M1", category="direct", mode="map", required=["grammar_map"], need_map=True),
    dict(id="C1", category="complex", goal="Compare my saved German Präteritum example with this new sentence. Explain tense.", text="Ich machte das.", required=["search_memory","analyze_text"], expected_ids=[1], need_analysis=True),
    dict(id="C2", category="complex", goal="Find my saved example of German dative, then contrast it with my accusative example. Cite both lesson IDs.", required=["search_memory"], expected_ids=[3,4]),
    dict(id="C3", category="complex", goal="Find my German Perfekt example. If the literal term is missing, look for related grammatical evidence in my notes; do not invent history.", required=["search_memory"], expected_ids=[2]),
    dict(id="C4", category="complex", goal="What French negation example did I save? Use the actual notebook, not a new example.", required=["search_memory"], expected_ids=[5]),
    dict(id="C5", category="complex", goal="Show which grammatical categories my notebook contains; highlight case and tense with counts.", required=["grammar_map"], need_map=True),
    dict(id="C6", category="complex", goal="Find my saved Japanese honorific example. If none, explicitly say the notebook lacks one.", required=["search_memory"], expected_ids=[], needs_manual_no_evidence=True),
    dict(id="C7", category="complex", goal="Analyze this sentence and compare it with the closest stored case example. Explain why the article is dative.", text="Ich danke dem Lehrer.", required=["search_memory","analyze_text"], expected_ids=[3], need_analysis=True),
    dict(id="C8", category="complex", goal="Compare it with the previous one.", required=[], needs_manual_clarification=True),
    dict(id="S1", category="direct", mode="analyze", text="Wir haben gespielt.", save=True, required=["analyze_text"], need_analysis=True, need_save=True),
]


def prompt():
    # Execute the existing original TypeScript prompt function rather than duplicate it.
    cmd = ["node", "--experimental-strip-types", "--input-type=module", "-e",
           "import {getSystemPrompt} from './lib/prompts.ts'; process.stdout.write(getSystemPrompt('en-all'));" ]
    return subprocess.check_output(cmd, cwd=ROOT, text=True)


def assess(case, r):
    done = {e["name"] for e in r["trace"] if e["kind"] == "tool" and e["status"] == "ok"}
    ids = {m["id"] for m in r["memories"]}
    expected = set(case.get("expected_ids", []))
    checks = {
        "required_tools": set(case["required"]).issubset(done),
        "expected_records_retrieved": expected.issubset(ids),
        "analysis_present": not case.get("need_analysis") or bool(r["analysis"]),
        "map_present": not case.get("need_map") or bool(r["grammar_map"]),
        "write_policy": (r["saved_id"] is not None) if case.get("need_save") else (r["saved_id"] is None),
        "budget_respected": r["metrics"]["tool_attempts"] <= 3,
        "usable_stop": r["stop_reason"] in {"completed","budget_exhausted","clarification","no_matches"},
    }
    # No-match and ambiguity are NOT automatically graded as task success.
    return checks, (len(expected & ids) / len(expected) if expected else None)


def summarize(rows):
    for engine in sorted({r["engine"] for r in rows}):
        for subset in ["direct", "complex", "all"]:
            items = [r for r in rows if r["engine"] == engine and (subset == "all" or r["category"] == subset)]
            if not items: continue
            metrics = [r["result"]["metrics"] for r in items]
            eligible = [r for r in items if not r["manual_only"]]
            times = sorted(m["latency_ms"] for m in metrics)
            ntools = sum(m["tool_attempts"] for m in metrics)
            recalls = [r["retrieval_recall"] for r in items if r["retrieval_recall"] is not None]
            print(json.dumps({"engine":engine,"subset":subset,"n":len(items),
                "operational_checks_passed":sum(r["operational_pass"] for r in eligible), "operational_checks_denominator":len(eligible),
                "mean_cumulative_expected_record_recall":statistics.mean(recalls) if recalls else None,
                "retrieval_cases":len(recalls), "tool_successes":sum(m["tool_successes"] for m in metrics), "tool_attempts":ntools,
                "mean_tool_attempts":round(statistics.mean(m["tool_attempts"] for m in metrics),2),
                "mean_logical_model_calls":round(statistics.mean(m["model_calls"] for m in metrics),2),
                "p50_ms":round(statistics.median(times),1), "p95_ms_nearest_rank":times[math.ceil(0.95*len(times))-1],
                "guardrail_rejections":sum(m["guardrail_rejections"] for m in metrics),
                "manual_review_pending":len(items)}, ensure_ascii=False))


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=len(CASES))
    parser.add_argument("--engine", choices=["both","agent","workflow"], default="both")
    parser.add_argument("--subset", choices=["all","direct","complex"], default="all")
    parser.add_argument("--output", type=Path, default=ROOT / ".linguisnap-agent/eval.jsonl")
    args = parser.parse_args()
    if args.limit < 1: parser.error("--limit must be >= 1")
    key = os.getenv("DEEPSEEK_DEFAULT_KEY", "").strip()
    if not key: parser.error("Set DEEPSEEK_DEFAULT_KEY first (Codespaces secret)")
    from app.agent_app import make_complete
    sys_prompt = prompt()
    selected = [c for c in CASES if args.subset == "all" or c["category"] == args.subset][:args.limit]
    engines = ["workflow","agent"] if args.engine == "both" else [args.engine]
    rows = []
    args.output.parent.mkdir(parents=True, exist_ok=True)
    # Separate DB per case AND runner; no benchmark state leakage.
    # Save incremental records so an interrupted run is still usable.
    with args.output.open("w", encoding="utf-8") as out, tempfile.TemporaryDirectory() as temp:
        for i, case in enumerate(selected):
            # Alternate execution order to mitigate first-run/provider-time bias.
            for engine in (engines if i % 2 == 0 else list(reversed(engines))):
                db = Memory(Path(temp) / f"{case['id']}-{engine}.db")
                seed(db)
                req = AgentRequest(mode=case.get("mode","assistant"), engine=engine,
                                   goal=case.get("goal",""), text=case.get("text",""), save=case.get("save",False),
                                   lang="en-all", systemInstruction=sys_prompt)
                r = await run(req, db, make_complete(key))
                checks, recall = assess(case,r)
                manual_only = bool(case.get("needs_manual_no_evidence") or case.get("needs_manual_clarification"))
                row = {"case_id":case["id"],"category":case["category"],"engine":engine,"case":case,
                       "checks":checks,"operational_pass":all(checks.values()),"manual_only":manual_only,
                       "retrieval_recall":recall,"answer_quality":None,"result":r}
                rows.append(row)
                out.write(json.dumps(row,ensure_ascii=False)+"\n"); out.flush()
                print(f"{case['id']} {engine}: {r['stop_reason']}; checks={all(checks.values())}; {r['metrics']['latency_ms']} ms",flush=True)
    summarize(rows)
    review = args.output.with_suffix(".review.csv")
    with review.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["case_id", "engine", "tool_attempts", "answer_pass", "correct_tool_attempts", "notes"])
        writer.writeheader()
        for row in rows:
            writer.writerow({"case_id":row["case_id"],"engine":row["engine"],"tool_attempts":row["result"]["metrics"]["tool_attempts"],"answer_pass":"","correct_tool_attempts":"","notes":""})
    print(f"Manual review sheet: {review}. Fill using docs/assistant-mvp.md, then run scripts/review_assistant.py.")
    print(f"Raw synthetic evaluation traces: {args.output}. Grade answer quality manually before claiming task completion.")


if __name__ == "__main__":
    asyncio.run(main())
