"""Log every analysis run to a JSONL file (EDD step 3: logged runs -> dataset).

JSONL = one JSON object per line, so a new run is simply appended.
Pretty view in the terminal: jq . evals/datasets/raw_runs.jsonl
"""

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

from openai.types import CompletionUsage

from backend.models import JobAnalysis

# Anchored to the project root, so it works no matter where you start the app from.
DEFAULT_RUNS_PATH = Path(__file__).resolve().parents[1] / "evals" / "datasets" / "raw_runs.jsonl"


def record_run(
    jd_text: str,
    analysis: JobAnalysis | None,
    *,
    provider: str,
    model: str,
    prompt_version: str,
    temperature: float,
    usage: CompletionUsage | None = None,
    error: str | None = None,
    output_path: Path = DEFAULT_RUNS_PATH,
) -> str:
    """Append one run as a JSON line and return its run_id.

    Failed runs are logged too (status="error"): failures are the most
    interesting cases for the eval dataset.
    """
    run_id = str(uuid.uuid4())
    record = {
        "run_id": run_id,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "status": "error" if error else "success",
        "provider": provider,
        "model": model,
        "prompt_version": prompt_version,
        "temperature": temperature,
        "input": {"jd_text": jd_text},
        "output": analysis.model_dump() if analysis else None,
        "error": error,
        "usage": usage.model_dump() if usage else None,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    return run_id


def load_runs(path: Path = DEFAULT_RUNS_PATH) -> list[dict]:
    """Read all logged runs (empty list if there is no log yet)."""
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]
