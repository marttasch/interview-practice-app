"""⚖️ Judge runner (EDD step 11): an LLM grades the saved outputs on S1-S5.

Reads evals/results/*.jsonl (written by run_eval), sends every output to the
judge model and saves the verdicts. Costs money (cloud judge), so try
--dry-run first.

Usage (from the project root):
    uv run python -m evals.judges.run_judge --dry-run
    uv run python -m evals.judges.run_judge
    uv run python -m evals.judges.run_judge --only v2      # only result files containing "v2"

Output: evals/results/judge/<result file>.jsonl (overwritten on every run).
"""

import argparse
import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from backend.analyser import get_client
from evals.judges.prompts import JUDGE_PROMPT_VERSION, JUDGE_SYSTEM_PROMPT
from evals.judges.schemas import JudgeResult

EVALS_DIR = Path(__file__).resolve().parents[1]
DATASET_PATH = EVALS_DIR / "datasets" / "eval_dataset.json"
RESULTS_DIR = EVALS_DIR / "results"
JUDGE_DIR = RESULTS_DIR / "judge"

JUDGE_PROVIDER = "openrouter"
JUDGE_MODEL = "anthropic/claude-haiku-5.5"   # different family than Gemma (no self-preference), see EVAL_SPEC section 6
JUDGE_TEMPERATURE = 0.0
CRITERIA = list(JudgeResult.model_fields)    # s1_skill_coverage, s2_..., ...


def build_user_message(case: dict, output: dict) -> str:
    """The data for the judge. Delimiters keep JD text from acting like instructions."""
    must_haves = "\n".join(f"- {s}" for s in case["expected"].get("must_have_skills", []))
    return (
        f"<must_have_skills>\n{must_haves}\n</must_have_skills>\n\n"
        f"<jd>\n{case['jd_text']}\n</jd>\n\n"
        f"<analysis>\n{json.dumps(output, indent=2, ensure_ascii=False)}\n</analysis>"
    )


def judge_one(case: dict, run: dict, model: str) -> dict:
    record = {
        "case_id": run["case_id"],
        "prompt_version": run["prompt_version"],
        "analysis_model": run["model"],
        "judge_model": model,
        "judge_prompt_version": JUDGE_PROMPT_VERSION,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "verdicts": None,
        "error": None,
        "usage": None,
    }
    try:
        response = get_client(JUDGE_PROVIDER).chat.completions.parse(
            model=model,
            messages=[
                {"role": "system", "content": JUDGE_SYSTEM_PROMPT},
                {"role": "user", "content": build_user_message(case, run["output"])},
            ],
            temperature=JUDGE_TEMPERATURE,
            response_format=JudgeResult,
        )
        parsed = response.choices[0].message.parsed
        if parsed is None:
            raise ValueError(f"no structured output, refusal: {response.choices[0].message.refusal}")
        record["verdicts"] = parsed.model_dump()
        record["usage"] = response.usage.model_dump() if response.usage else None
    except Exception as e:  # network, auth, invalid JSON, ...
        record["error"] = str(e)
    return record


def print_summary(table: dict[str, dict[str, list[str]]]) -> None:
    """Pass rate per result file × criterion (same idea as the pytest table)."""
    short = [c.split("_")[0].upper() for c in CRITERIA]
    width = max(len(s) for s in table) + 2
    print("\n📊 Judge pass rate (pass / judged)")
    print("result file".ljust(width) + "".join(s.rjust(8) for s in short))
    for stem, per_crit in sorted(table.items()):
        cells = []
        for c in CRITERIA:
            v = per_crit.get(c, [])
            cells.append((f"{v.count('pass')}/{len(v)}" if v else "-").rjust(8))
        print(stem.ljust(width) + "".join(cells))


def main() -> None:
    parser = argparse.ArgumentParser(description="Grade saved outputs with an LLM judge (S1-S5).")
    parser.add_argument("--model", default=JUDGE_MODEL)
    parser.add_argument("--only", default="", help="only result files whose name contains this text")
    parser.add_argument("--dry-run", action="store_true", help="only print the plan, no API calls")
    args = parser.parse_args()

    cases = {c["id"]: c for c in json.loads(DATASET_PATH.read_text(encoding="utf-8"))}
    files = [p for p in sorted(RESULTS_DIR.glob("*.jsonl")) if args.only in p.stem]
    if not files:
        parser.error(f"No result files in {RESULTS_DIR} matching {args.only!r}. Run `python -m evals.run_eval` first.")

    runs = [(p, json.loads(line)) for p in files for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]
    todo = [(p, r) for p, r in runs if r["output"] is not None]
    print(f"⚖️ judge {args.model} · prompt {JUDGE_PROMPT_VERSION} · {len(todo)} output(s) from {len(files)} file(s)")
    if skipped := len(runs) - len(todo):
        print(f"   skipping {skipped} run(s) without output (D1 failures)")
    if args.dry_run:
        for p, r in todo:
            print(f"   would judge: {p.stem} | {r['case_id']}")
        return
    if "TODO" in JUDGE_SYSTEM_PROMPT:
        parser.error("JUDGE_SYSTEM_PROMPT in evals/judges/prompts.py is still TODO. Write the rubric first ✍️")

    JUDGE_DIR.mkdir(exist_ok=True)
    table: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    total_in = total_out = 0
    for path in files:
        out_path = JUDGE_DIR / path.name
        with out_path.open("w", encoding="utf-8") as f:  # "w" = overwrite the old verdicts
            for p, run in todo:
                if p != path:
                    continue
                rec = judge_one(cases[run["case_id"]], run, args.model)
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                if rec["error"]:
                    print(f"   {path.stem} | {run['case_id']}: ❌ {rec['error'][:100]}")
                    continue
                verdicts = {c: rec["verdicts"][c]["verdict"] for c in CRITERIA}
                for c, v in verdicts.items():
                    table[path.stem][c].append(v)
                marks = " ".join(("✅" if v == "pass" else "❌") for v in verdicts.values())
                print(f"   {path.stem} | {run['case_id']}: {marks}")
                if rec["usage"]:
                    total_in += rec["usage"]["prompt_tokens"]
                    total_out += rec["usage"]["completion_tokens"]
        print(f"💾 {out_path.relative_to(EVALS_DIR.parent)}")

    if table:
        print_summary(table)
    print(f"\n🔢 tokens: {total_in} in / {total_out} out")


if __name__ == "__main__":
    main()
