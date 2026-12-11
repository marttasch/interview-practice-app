"""⚖️ Judge runner (EDD step 11): an LLM grades the saved outputs on S1-S5.

Reads evals/results/*.jsonl (written by run_eval), sends every output to the
judge model and saves the verdicts. Costs money (cloud judge), so try
--dry-run first.

Majority vote: every output is judged 3 times (JUDGE_VOTES), the majority decides
per criterion. Why: one run flipped ~5 % of the verdicts on the same output
(noise test, iteration 1), and the flips sat exactly on the borderline rows.

Usage (from the project root):
    uv run python -m evals.judges.run_judge --dry-run
    uv run python -m evals.judges.run_judge
    uv run python -m evals.judges.run_judge --only v2      # only result files containing "v2"
    uv run python -m evals.judges.run_judge --votes 1      # a single run per output (cheaper, noisier)
    uv run python -m evals.judges.run_judge --stability    # print the noise report again (free)

Output: evals/results/judge/<result file>.jsonl (overwritten on every run).
One line per output: the majority verdict per criterion + all single votes.
"""

import argparse
import json
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from openai import APIConnectionError, APITimeoutError, InternalServerError, RateLimitError

from backend.analyser import get_client
from evals.judges.prompts import JUDGE_PROMPT_VERSION, JUDGE_SYSTEM_PROMPT
from evals.judges.schemas import JudgeResult

EVALS_DIR = Path(__file__).resolve().parents[1]
DATASET_PATH = EVALS_DIR / "datasets" / "eval_dataset.json"
RESULTS_DIR = EVALS_DIR / "results"
JUDGE_DIR = RESULTS_DIR / "judge"

JUDGE_PROVIDER = "openrouter"
JUDGE_MODEL = "anthropic/claude-haiku-5.5"   # different family than Gemma (no self-preference), see EVAL_SPEC section 6
# Upstream provider OpenRouter must use for the judge (no fallbacks). Mixed providers = extra verdict noise.
# google-vertex/global = the only endpoint my account's ZDR (zero data retention) setting allows.
# Part of the judge's identity: if it changes, re-calibrate the judge.
JUDGE_UPSTREAM = "google-vertex/global"
JUDGE_TEMPERATURE = 0.0
CRITERIA = list(JudgeResult.model_fields)    # s1_skill_coverage, s2_..., ...
# S1/S2: "in doubt, fail". S3-S5: "borderline doesn't count". Used for a tie (only when a vote failed).
STRICT_CRITERIA = {"s1_skill_coverage", "s2_evidence_supports_skill"}

# =======
# 🗳️ Votes, pause, retry
# =======
JUDGE_VOTES = 3        # majority of 3 per output, keep it odd so there's always a majority
PAUSE_S = 1.0          # small pause before every call, against rate limits
RETRIES = 3            # extra tries on rate limit / server hiccups ...
RETRY_WAIT_S = 5       # ... waiting 5 s, 10 s, 20 s
RETRYABLE = (RateLimitError, APIConnectionError, APITimeoutError, InternalServerError)


def criterion_name(field: str) -> str:
    """s4_category → 'S4 category' (the number alone is hard to remember)."""
    num, _, rest = field.partition("_")
    return f"{num.upper()} {rest.replace('_', ' ')}"


def build_user_message(case: dict, output: dict) -> str:
    """The data for the judge. Delimiters keep JD text from acting like instructions."""
    must_haves = "\n".join(f"- {s}" for s in case["expected"].get("must_have_skills", []))
    # grade the analysis only, not the CoT notes
    output = {k: v for k, v in output.items() if k != "reasoning"}
    return (
        f"<must_have_skills>\n{must_haves}\n</must_have_skills>\n\n"
        f"<jd>\n{case['jd_text']}\n</jd>\n\n"
        f"<analysis>\n{json.dumps(output, indent=2, ensure_ascii=False)}\n</analysis>"
    )


def ask_judge(case: dict, run: dict, model: str) -> tuple[dict, dict]:
    """ONE judge call → (verdicts, usage). Retries on rate limits and server hiccups."""
    for attempt in range(RETRIES + 1):
        time.sleep(PAUSE_S)
        try:
            response = get_client(JUDGE_PROVIDER).chat.completions.parse(
                model=model,
                messages=[
                    {"role": "system", "content": JUDGE_SYSTEM_PROMPT},
                    {"role": "user", "content": build_user_message(case, run["output"])},
                ],
                temperature=JUDGE_TEMPERATURE,
                response_format=JudgeResult,
                extra_body={"provider": {"order": [JUDGE_UPSTREAM], "allow_fallbacks": False}},
            )
            break
        except RETRYABLE as e:
            if attempt == RETRIES:
                raise
            wait = RETRY_WAIT_S * 2 ** attempt
            print(f"      ⏳ {type(e).__name__}, retry {attempt + 1}/{RETRIES} in {wait} s")
            time.sleep(wait)
    parsed = response.choices[0].message.parsed
    if parsed is None:
        raise ValueError(f"no structured output, refusal: {response.choices[0].message.refusal}")
    return parsed.model_dump(), (response.usage.model_dump() if response.usage else {})


def majority(results: list[dict]) -> dict:
    """One verdict per criterion from several votes. Reason + failed items come from a vote that agrees."""
    combined = {}
    for c in CRITERIA:
        votes = [r[c]["verdict"] for r in results]
        passes, fails = votes.count("pass"), votes.count("fail")
        if passes != fails:
            verdict = "pass" if passes > fails else "fail"
        else:  # tie, only possible when a vote failed: same rule as the rubric
            verdict = "fail" if c in STRICT_CRITERIA else "pass"
        agreeing = next(r[c] for r in results if r[c]["verdict"] == verdict)
        combined[c] = {**agreeing, "votes": votes}
    return combined


def judge_one(case: dict, run: dict, model: str, votes: int) -> dict:
    """Judge one output `votes` times and keep the majority."""
    record = {
        "case_id": run["case_id"],
        "prompt_version": run["prompt_version"],
        "analysis_model": run["model"],
        "judge_model": model,
        "judge_upstream": JUDGE_UPSTREAM,
        "judge_prompt_version": JUDGE_PROMPT_VERSION,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "votes": votes,
        "verdicts": None,
        "error": None,
        "vote_errors": [],
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "cost": 0.0},
    }
    results = []
    for _ in range(votes):
        try:
            verdicts, usage = ask_judge(case, run, model)
        except Exception as e:  # network, auth, invalid JSON, retries used up ...
            record["vote_errors"].append(str(e))
            continue
        results.append(verdicts)
        for key in record["usage"]:
            record["usage"][key] += usage.get(key) or 0
    if results:
        record["verdicts"] = majority(results)
    else:
        record["error"] = "all votes failed: " + " | ".join(record["vote_errors"])[:300]
    return record


# =======
# 📊 Reports
# =======
def print_summary(table: dict[str, dict[str, list[str]]]) -> None:
    """Pass rate per result file × criterion (majority verdicts, same idea as the pytest table)."""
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


def print_stability(records: list[tuple[str, dict]]) -> None:
    """🎲 Same output, same judge prompt, several votes: which verdicts weren't unanimous?"""
    judged = [(stem, rec) for stem, rec in records if rec.get("verdicts") and rec.get("votes", 1) > 1]
    if not judged:
        print("No multi-vote results yet. Run the judge with --votes 3 first.")
        return
    width = max(len(criterion_name(c)) for c in CRITERIA) + 2
    print(f"\n🎲 Judge stability: {judged[0][1]['votes']} votes per output (same output, same judge prompt)")
    print("criterion".ljust(width) + "unanimous")
    unanimous_total = 0
    flips = []
    for c in CRITERIA:
        unanimous = 0
        for stem, rec in judged:
            votes = rec["verdicts"][c]["votes"]
            if len(set(votes)) == 1:
                unanimous += 1
            else:
                flips.append(f"   {criterion_name(c)} · {stem} | {rec['case_id']}: "
                             f"{', '.join(votes)} → {rec['verdicts'][c]['verdict']}")
        unanimous_total += unanimous
        print(criterion_name(c).ljust(width) + f"{unanimous}/{len(judged)}")
    total = len(judged) * len(CRITERIA)
    print(f"total: {unanimous_total}/{total} verdicts unanimous ({unanimous_total / total:.0%})")
    if flips:
        print("\nNot unanimous (votes → majority):")
        print("\n".join(flips))
    if failed := sum(len(rec.get("vote_errors", [])) for _, rec in records):
        print(f"\n⚠️ {failed} vote(s) failed even after retries, left out")


def read_verdicts(files: list[Path]) -> list[tuple[str, dict]]:
    """Saved judge records for these result files: [(result file stem, record), ...]."""
    paths = [JUDGE_DIR / p.name for p in files]
    return [(p.stem, json.loads(line)) for p in paths if p.exists()
            for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


# =======
# ▶️ Main
# =======
def main() -> None:
    parser = argparse.ArgumentParser(description="Grade saved outputs with an LLM judge (S1-S5).")
    parser.add_argument("--model", default=JUDGE_MODEL)
    parser.add_argument("--only", default="", help="only result files whose name contains this text")
    parser.add_argument("--votes", type=int, default=JUDGE_VOTES,
                        help=f"judge every output N times, the majority decides (default {JUDGE_VOTES}, keep it odd)")
    parser.add_argument("--dry-run", action="store_true", help="only print the plan, no API calls")
    parser.add_argument("--stability", action="store_true",
                        help="only print the stability report from the saved verdicts, no API calls")
    args = parser.parse_args()
    if args.votes < 1 or args.votes % 2 == 0:
        parser.error("--votes must be odd (1, 3, 5, ...) so there's always a majority")

    cases = {c["id"]: c for c in json.loads(DATASET_PATH.read_text(encoding="utf-8"))}
    files = [p for p in sorted(RESULTS_DIR.glob("*.jsonl")) if args.only in p.stem]
    if not files:
        parser.error(f"No result files in {RESULTS_DIR} matching {args.only!r}. Run `python -m evals.run_eval` first.")
    if args.stability:
        print_stability(read_verdicts(files))
        return

    runs = [(p, json.loads(line)) for p in files for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]
    todo = [(p, r) for p, r in runs if r["output"] is not None]
    print(f"⚖️ judge {args.model} via {JUDGE_UPSTREAM} · prompt {JUDGE_PROMPT_VERSION} · {len(todo)} output(s) from {len(files)} file(s)"
          f" · {args.votes} vote(s) each = {len(todo) * args.votes} calls")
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
    total = {"prompt_tokens": 0, "completion_tokens": 0, "cost": 0.0}
    for path in files:
        out_path = JUDGE_DIR / path.name
        with out_path.open("w", encoding="utf-8") as f:  # "w" = overwrite the old verdicts
            for p, run in todo:
                if p != path:
                    continue
                rec = judge_one(cases[run["case_id"]], run, args.model, args.votes)
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                for key in total:
                    total[key] += rec["usage"][key]
                where = f"{path.stem} | {run['case_id']}"
                if rec["error"]:
                    print(f"   {where}: ❌ {rec['error'][:100]}")
                    continue
                verdicts = {c: rec["verdicts"][c]["verdict"] for c in CRITERIA}
                for c, v in verdicts.items():
                    table[path.stem][c].append(v)
                marks = " ".join(("✅" if v == "pass" else "❌") for v in verdicts.values())
                split = [criterion_name(c) for c in CRITERIA if len(set(rec["verdicts"][c]["votes"])) > 1]
                notes = (f"  🎲 not unanimous: {', '.join(split)}" if split else "") + \
                        (f"  ⚠️ {len(rec['vote_errors'])} vote(s) failed" if rec["vote_errors"] else "")
                print(f"   {where}: {marks}{notes}")
        print(f"💾 {out_path.relative_to(EVALS_DIR.parent)}")

    if table:
        print_summary(table)
    if args.votes > 1:
        print_stability(read_verdicts(files))
    print(f"\n🔢 tokens: {total['prompt_tokens']} in / {total['completion_tokens']} out · cost ${total['cost']:.4f}")


if __name__ == "__main__":
    main()
