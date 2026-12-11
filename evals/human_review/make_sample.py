"""🎲 Fixed calibration sample: which outputs each labeller labels in the review app.

Once there are 5 prompt versions × 8 cases = 40 outputs (200 rows), nobody labels
all of them. This script picks a fixed random sample of outputs (one output = one
run × one case = 5 rows, S1-S5) and splits it between the labellers:

- overlap: outputs every labeller labels. Needed to measure how much two humans
  agree with each other, so it's spread over different prompt versions.
- the rest is split as evenly as possible, every labeller gets their own share.

The pick is stratified: round-robin over the runs (prompt version + model), so
every version gets about the same number of outputs, and inside a run it takes
the case that's least covered so far, so the sample covers as many cases as it can.
A fixed seed makes it reproducible.

It only reads evals/results/*.jsonl (the same way the review app does), so no
LLM calls, free.

Usage (from the project root):
    uv run python -m evals.human_review.make_sample
    uv run python -m evals.human_review.make_sample --n-outputs 12 --n-overlap 4 --labellers martin labeller-b --seed 42

The sample file is never overwritten without --force, because labels depend on it.
Other sample file (e.g. for tests): set CALIBRATION_SAMPLE_PATH (the review app reads it too).
"""

import argparse
import json
import os
import random
import re
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from evals.human_review.build_calibration import CRITERIA, load_runs, run_label, show

SAMPLE_PATH = Path(os.environ.get("CALIBRATION_SAMPLE_PATH")
                   or Path(__file__).resolve().parent / "calibration_sample.json")
MAIN_LABELLER = "martin"   # keeps human_labels.json, the file build_calibration reads
DEFAULT_LABELLERS = [MAIN_LABELLER, "labeller-b"]
LABELLER_ID = re.compile(r"[A-Za-z0-9_-]+")   # ends up in a file name: human_labels_<id>.json

Output = tuple[str, str]   # (run, case), the first two parts of the review app's row key


# =======
# 📂 Read
# =======

def available_outputs() -> list[Output]:
    """Every saved output as (run, case), in file order. The same files and labels the review app uses."""
    outputs = [(run_label(run), run["case_id"]) for _, run in load_runs()]
    unique = list(dict.fromkeys(outputs))
    if len(unique) < len(outputs):
        print(f"⚠️ {len(outputs) - len(unique)} output(s) share a run + case key "
              "(two result files share a prompt prefix + model), counted once")
    return unique


def read_sample(path: Path) -> dict | None:
    """The sample file, or None if there is none. Raises ValueError if it doesn't look like one."""
    if not path.exists():
        return None
    sample = json.loads(path.read_text(encoding="utf-8"))
    assignments = sample.get("assignments") if isinstance(sample, dict) else None
    if not isinstance(assignments, dict) or not assignments:
        raise ValueError("no 'assignments'")
    for labeller, outputs in assignments.items():
        if not LABELLER_ID.fullmatch(labeller):   # it goes into a file name, so no / or ..
            raise ValueError(f"bad labeller id '{labeller}'")
        if not all(isinstance(o, dict) and {"run", "case"} <= o.keys() for o in outputs):
            raise ValueError(f"'{labeller}' has an output without run + case")
    return sample


# =======
# 🎲 Pick
# =======

def spread_pick(pool: list[Output], k: int, rng: random.Random) -> list[Output]:
    """Pick k outputs from the pool: round-robin over the runs, in each run the least-covered case.

    Ties are broken at random (the pool is shuffled first), so the seed decides.
    """
    by_run: dict[str, list[Output]] = defaultdict(list)
    for output in pool:
        by_run[output[0]].append(output)
    for outputs in by_run.values():
        rng.shuffle(outputs)
    runs = sorted(by_run)
    rng.shuffle(runs)

    picked: list[Output] = []
    case_count: Counter[str] = Counter()
    while len(picked) < k and any(by_run.values()):
        for run in runs:
            if len(picked) == k:
                break
            if not by_run[run]:
                continue
            best = min(by_run[run], key=lambda o: case_count[o[1]])   # first minimum = the random tie-break
            by_run[run].remove(best)
            case_count[best[1]] += 1
            picked.append(best)
    return picked


def make_sample(outputs: list[Output], n_outputs: int, n_overlap: int, labellers: list[str],
                seed: int) -> tuple[list[Output], dict[str, list[Output]]]:
    """(overlap, {labeller: overlap + own share}). Expects n_overlap <= n_outputs <= len(outputs)."""
    rng = random.Random(seed)
    chosen = spread_pick(outputs, n_outputs, rng)
    overlap = spread_pick(chosen, n_overlap, rng)
    # Interleaved over the runs, so dealing it out gives every labeller a mix of prompt versions
    rest = spread_pick([o for o in chosen if o not in overlap], n_outputs - n_overlap, rng)
    shares = {labeller: rest[i::len(labellers)] for i, labeller in enumerate(labellers)}
    return sorted(overlap), {labeller: sorted(overlap + share) for labeller, share in shares.items()}


def as_json(outputs: list[Output]) -> list[dict[str, str]]:
    return [{"run": run, "case": case} for run, case in outputs]


# =======
# 🚀 Main
# =======

def main() -> None:
    parser = argparse.ArgumentParser(description="Pick a fixed calibration sample of outputs and split it "
                                                 "between the labellers.")
    parser.add_argument("--n-outputs", type=int, default=12, help="outputs in the sample, 5 rows each (default: 12)")
    parser.add_argument("--n-overlap", type=int, default=4, help="outputs every labeller labels (default: 4)")
    parser.add_argument("--labellers", nargs="+", default=DEFAULT_LABELLERS,
                        help=f"labeller ids (default: {' '.join(DEFAULT_LABELLERS)})")
    parser.add_argument("--seed", type=int, default=42, help="random seed (default: 42)")
    parser.add_argument("--out", type=Path, default=SAMPLE_PATH, help=f"output file (default: {show(SAMPLE_PATH)})")
    parser.add_argument("--force", action="store_true", help="overwrite an existing sample file")
    args = parser.parse_args()

    if args.n_outputs < 1:
        parser.error("--n-outputs must be at least 1")
    if not 0 <= args.n_overlap <= args.n_outputs:
        parser.error("--n-overlap must be between 0 and --n-outputs")
    if len(set(args.labellers)) < len(args.labellers):
        parser.error("--labellers has a duplicate")
    if bad := [lab for lab in args.labellers if not LABELLER_ID.fullmatch(lab)]:
        parser.error(f"labeller ids may only use letters, digits, - and _ (they go into a file name): {bad}")
    out = args.out.resolve()
    if out.exists() and not args.force:
        parser.error(f"{show(out)} already exists and labels depend on it. "
                     "Use --force to replace it (labels for outputs that leave the sample stop showing).")

    outputs = available_outputs()
    if not outputs:
        parser.error("No outputs in evals/results/. Run `uv run python -m evals.run_eval` first.")
    n_outputs = min(args.n_outputs, len(outputs))
    n_overlap = min(args.n_overlap, n_outputs)
    if n_outputs < args.n_outputs:
        print(f"⚠️ Only {len(outputs)} output(s) in evals/results/, but {args.n_outputs} requested. "
              f"Using all {n_outputs}" + (f", overlap {n_overlap}" if n_overlap < args.n_overlap else "") + ".")

    overlap, assignments = make_sample(outputs, n_outputs, n_overlap, args.labellers, args.seed)
    sample = {
        "seed": args.seed,
        "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "n_outputs": n_outputs,
        "n_overlap": n_overlap,
        "n_outputs_requested": args.n_outputs,
        "n_overlap_requested": args.n_overlap,
        "labellers": args.labellers,
        "available_outputs": len(outputs),
        "overlap": as_json(overlap),
        "assignments": {labeller: as_json(outs) for labeller, outs in assignments.items()},
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(sample, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    picked = {o for outs in assignments.values() for o in outs}
    print(f"🎲 {n_outputs} of {len(outputs)} output(s), seed {args.seed}: "
          f"{len({run for run, _ in picked})} run(s), {len({case for _, case in picked})} case(s)")
    print(f"🤝 overlap: {n_overlap} output(s), every labeller labels them")
    for labeller, outs in assignments.items():
        print(f"🏷️ {labeller}: {len(outs)} output(s) ({len(outs) - n_overlap} own) "
              f"= {len(outs) * len(CRITERIA)} rows")
    print(f"💾 {show(out)}")


if __name__ == "__main__":
    main()
