"""🏃 Eval runner: generate outputs for prompt × case and save them.

This step calls the LLM under test (costs money 💰). The checks in unit_tests/
only READ the saved results, judges/ grades them with a separate judge model.

Usage (from the project root):
    uv run python -m evals.run_eval                       # all prompts, defaults from config.toml
    uv run python -m evals.run_eval --prompts v2.1                # short id = first word of the prompt name
    uv run python -m evals.run_eval --prompts v1 v2 --provider openrouter --model openai/gpt-6-luna
    uv run python -m evals.run_eval --dry-run             # show what would run, no API calls
    uv run python -m evals.run_eval --prompts v1 --force  # overwrite an existing result file on purpose

Output: evals/results/<prompt>__<model>.jsonl (one line per case).
If that file already exists, the prompt is SKIPPED (no calls): result files carry
human labels + calibration. Use --force to overwrite it on purpose.
"""

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from backend.analyser import (
    DEFAULT_PROVIDER,
    DEFAULT_TEMPERATURE,
    PROVIDERS,
    AnalysisError,
    analyse_jd,
)
from backend.prompts import DELIMITED_PROMPTS, SYSTEM_PROMPTS, output_model_for

EVALS_DIR = Path(__file__).resolve().parent
DATASET_PATH = EVALS_DIR / "datasets" / "eval_dataset.json"
RESULTS_DIR = EVALS_DIR / "results"


def slugify(text: str) -> str:
    """'v1 · zero-shot' -> 'v1-zero-shot' (safe for file names)."""
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def load_dataset(path: Path = DATASET_PATH) -> list[dict]:
    return json.loads(path.read_text(encoding="utf-8"))


def run_one(case: dict, prompt_version: str, *, provider: str, model: str, temperature: float) -> dict:
    """Analyse one case with one prompt. Errors are saved too (D1 will fail on them)."""
    record = {
        "case_id": case["id"],
        "prompt_version": prompt_version,
        "provider": provider,
        "model": model,
        "temperature": temperature,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "output": None,
        "error": None,
        "usage": None,
    }
    try:
        analysis, usage = analyse_jd(
            case["jd_text"],
            SYSTEM_PROMPTS[prompt_version],
            model=model,
            temperature=temperature,
            provider=provider,
            output_model=output_model_for(prompt_version),
            delimit=prompt_version in DELIMITED_PROMPTS,  # same input as in the app
        )
        record["output"] = analysis.model_dump()
        record["usage"] = usage.model_dump() if usage else None
    except AnalysisError as e:
        record["error"] = str(e)
    return record


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate eval outputs: prompt × case.")
    parser.add_argument("--prompts", nargs="+", default=list(SYSTEM_PROMPTS),
                        help="prompt names or short ids like v2.1 (default: all)")
    parser.add_argument("--provider", default=DEFAULT_PROVIDER)
    parser.add_argument("--model", default=None, help="default: the provider's default_model")
    parser.add_argument("--temperature", type=float, default=DEFAULT_TEMPERATURE)
    parser.add_argument("--dry-run", action="store_true", help="only print the plan, no API calls")
    parser.add_argument("--force", action="store_true", help="overwrite existing result files")
    args = parser.parse_args()

    model = args.model or PROVIDERS[args.provider]["default_model"]
    # short id "v2.1" -> full registry key "v2.1 · zero-shot (fixed)" (no dot typing needed)
    short_ids = {name.split()[0]: name for name in SYSTEM_PROMPTS}
    args.prompts = [short_ids.get(p, p) for p in args.prompts]
    unknown = [p for p in args.prompts if p not in SYSTEM_PROMPTS]
    if unknown:
        parser.error(f"Unknown prompt(s): {unknown}. Choose from: {list(short_ids)}")

    cases = load_dataset()
    print(f"🤖 {args.provider} / {model} / temperature {args.temperature}")
    todo = []  # (prompt, out_path) that will really run
    for p in args.prompts:
        out_path = RESULTS_DIR / f"{slugify(p)}__{slugify(model)}.jsonl"
        if out_path.exists() and not args.force:  # existing results carry human labels -> never overwrite by accident
            what = "would skip (exists)" if args.dry_run else "skip"
            print(f"⏭️  {what} {p}: results/{out_path.name} already exists (use --force to overwrite)")
        else:
            todo.append((p, out_path))
            if args.dry_run:
                print(f"   would write: results/{out_path.name}")
    skipped = len(args.prompts) - len(todo)
    print(f"📋 {len(todo)} prompt(s) × {len(cases)} case(s) = {len(todo) * len(cases)} calls ({skipped} skipped)")
    if args.dry_run or not todo:
        return

    RESULTS_DIR.mkdir(exist_ok=True)
    for prompt_version, out_path in todo:
        with out_path.open("w", encoding="utf-8") as f:  # "w" = overwrite (only new files or --force reach this)
            for case in cases:
                record = run_one(case, prompt_version, provider=args.provider, model=model, temperature=args.temperature)
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
                status = "❌ " + record["error"][:80] if record["error"] else "✅"
                print(f"   {prompt_version} | {case['id']}: {status}")
        print(f"💾 {out_path.relative_to(EVALS_DIR.parent)}")


if __name__ == "__main__":
    main()
