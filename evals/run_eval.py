"""🏃 Eval runner (EDD step 8): generate outputs for prompt × case and save them.

This is the ONLY eval step that calls the LLM (and costs money 💰).
The checks (unit_tests/, later judges/) only READ the saved results.

Usage (from the project root):
    uv run python -m evals.run_eval                       # all prompts, defaults from config.toml
    uv run python -m evals.run_eval --prompts "v1 · zero-shot" --provider openrouter --model openai/gpt-6-luna
    uv run python -m evals.run_eval --dry-run             # show what would run, no API calls

Output: evals/results/<prompt>__<model>.jsonl (one line per case).
The file is OVERWRITTEN on every run, so it always matches the current prompt text.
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
from backend.prompts import SYSTEM_PROMPTS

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
        )
        record["output"] = analysis.model_dump()
        record["usage"] = usage.model_dump() if usage else None
    except AnalysisError as e:
        record["error"] = str(e)
    return record


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate eval outputs: prompt × case.")
    parser.add_argument("--prompts", nargs="+", default=list(SYSTEM_PROMPTS), help="prompt names (default: all)")
    parser.add_argument("--provider", default=DEFAULT_PROVIDER)
    parser.add_argument("--model", default=None, help="default: the provider's default_model")
    parser.add_argument("--temperature", type=float, default=DEFAULT_TEMPERATURE)
    parser.add_argument("--dry-run", action="store_true", help="only print the plan, no API calls")
    args = parser.parse_args()

    model = args.model or PROVIDERS[args.provider]["default_model"]
    unknown = [p for p in args.prompts if p not in SYSTEM_PROMPTS]
    if unknown:
        parser.error(f"Unknown prompt(s): {unknown}. Choose from: {list(SYSTEM_PROMPTS)}")

    cases = load_dataset()
    print(f"📋 {len(args.prompts)} prompt(s) × {len(cases)} case(s) = {len(args.prompts) * len(cases)} calls")
    print(f"🤖 {args.provider} / {model} / temperature {args.temperature}")
    if args.dry_run:
        for p in args.prompts:
            print(f"   would write: results/{slugify(p)}__{slugify(model)}.jsonl")
        return

    RESULTS_DIR.mkdir(exist_ok=True)
    for prompt_version in args.prompts:
        out_path = RESULTS_DIR / f"{slugify(prompt_version)}__{slugify(model)}.jsonl"
        with out_path.open("w", encoding="utf-8") as f:  # "w" = overwrite the old results
            for case in cases:
                record = run_one(case, prompt_version, provider=args.provider, model=model, temperature=args.temperature)
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
                status = "❌ " + record["error"][:80] if record["error"] else "✅"
                print(f"   {prompt_version} | {case['id']}: {status}")
        print(f"💾 {out_path.relative_to(EVALS_DIR.parent)}")


if __name__ == "__main__":
    main()
