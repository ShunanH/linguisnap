"""Aggregate manually graded answers and tool trajectories from eval_assistant.py."""
import argparse
import csv
import json
from pathlib import Path


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("traces", type=Path)
    p.add_argument("reviews", type=Path)
    args = p.parse_args()
    rows = [json.loads(line) for line in args.traces.read_text(encoding="utf-8").splitlines() if line.strip()]
    by_key = {(r["case_id"],r["engine"]):r for r in rows}
    grades = {}
    with args.reviews.open(encoding="utf-8-sig", newline="") as f:
        for grade in csv.DictReader(f):
            key = (grade["case_id"],grade["engine"])
            if key not in by_key or key in grades:
                p.error(f"Unknown or duplicate case: {key}")
            if not grade["answer_pass"].strip() and not grade["correct_tool_attempts"].strip():
                continue
            try:
                answer_pass = int(grade["answer_pass"])
                correct = int(grade["correct_tool_attempts"])
                n = by_key[key]["result"]["metrics"]["tool_attempts"]
                if answer_pass not in (0,1) or not 0 <= correct <= n:
                    raise ValueError()
            except ValueError:
                p.error(f"Invalid grade for {key}; answer_pass=0 or 1, correct_tool_attempts=0..{by_key[key]['result']['metrics']['tool_attempts']}")
            grades[key] = (answer_pass,correct)
    for engine in sorted({r["engine"] for r in rows}):
        for subset in ["direct","complex","all"]:
            total = [r for r in rows if r["engine"] == engine and (subset=="all" or r["category"]==subset)]
            done = [r for r in total if (r["case_id"],engine) in grades]
            if not total: continue
            ntool = sum(r["result"]["metrics"]["tool_attempts"] for r in done)
            correct = sum(grades[(r["case_id"],engine)][1] for r in done)
            passed = sum(bool(grades[(r["case_id"],engine)][0]) and r["operational_pass"] for r in done)
            print(json.dumps({"engine":engine,"subset":subset,"graded_cases":len(done),"total_cases":len(total),
              "task_completion_passed":passed,"task_completion_denominator":len(done),
              "task_completion_rate":passed/len(done) if done else None,
              "correct_tool_attempts":correct,"graded_tool_attempts":ntool,
              "tool_selection_and_argument_accuracy":correct/ntool if ntool else None},ensure_ascii=False))

if __name__ == "__main__":
    main()
