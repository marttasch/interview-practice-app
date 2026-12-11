"""🧪 Deterministic checks D1–D6 (EDD step 6), see EVAL_SPEC.md section 4.

These tests make NO API calls: they read the saved outputs from evals/results/
(written by `python -m evals.run_eval`). So they're free and fast, and you can
re-run them as often as you like.

Run (from the project root):
    uv run pytest evals/unit_tests -v
Other results folder:
    EVAL_RESULTS_DIR=/some/path uv run pytest evals/unit_tests

One test = one check × one saved run. The test id shows `prompt__model|case_id`.
conftest.py prints a pass-rate table per prompt at the end.
"""

import json
import os
import re
from pathlib import Path

import pytest

from backend.models import JobAnalysis

EVALS_DIR = Path(__file__).resolve().parents[1]
DATASET_PATH = EVALS_DIR / "datasets" / "eval_dataset.json"
RESULTS_DIR = Path(os.environ.get("EVAL_RESULTS_DIR", EVALS_DIR / "results"))


# ---------------------------------------------------------------------------
# 📂 Load data: dataset (inputs + expected labels) and saved results
# ---------------------------------------------------------------------------
def _load_cases() -> dict[str, dict]:
    cases = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    return {c["id"]: c for c in cases}


def _load_results() -> list[tuple[str, dict]]:
    """[(result_file_stem, record), ...] from every results/*.jsonl."""
    runs = []
    for path in sorted(RESULTS_DIR.glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                runs.append((path.stem, json.loads(line)))
    return runs


CASES = _load_cases()
RUNS = _load_results()
IDS = [f"{stem}|{rec['case_id']}" for stem, rec in RUNS]

if not RUNS:
    pytest.skip(f"No results in {RESULTS_DIR}. Run `python -m evals.run_eval` first.", allow_module_level=True)

# Every test gets one saved run as `run` (the record) + `case` (dataset entry).
parametrize = pytest.mark.parametrize("stem, run", RUNS, ids=IDS)


def _case(run: dict) -> dict:
    return CASES[run["case_id"]]


def _analysis(run: dict) -> JobAnalysis:
    """Parse the output. D1 checks this; the other checks skip if it fails."""
    if run["output"] is None:
        pytest.skip("no output (see D1)")
    return JobAnalysis.model_validate(run["output"])


def _label(case: dict, key: str):
    """Get a hand label. Empty label = skip (not labelled yet ≠ fail)."""
    value = case["expected"].get(key)
    if value in ("", [], None) and key != "company":
        pytest.skip(f"no '{key}' label for {case['id']}")
    return value


# ---------------------------------------------------------------------------
# 🔧 Helpers
# ---------------------------------------------------------------------------
def normalise(text: str) -> str:
    """For substring checks: lowercase, no markdown * _, straight quotes, single spaces."""
    text = text.lower()
    text = re.sub(r"[*_]", "", text)
    text = text.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    text = text.replace("—", "-").replace("–", "-")
    return re.sub(r"\s+", " ", text).strip()


def words_only(text: str) -> str:
    """For D2: normalise, then drop punctuation, so a fixed typo like "Vue.js." vs "Vue.js" still counts."""
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", normalise(text))).strip()


GENDER_SUFFIX = re.compile(r"\((m/w/d|m/f/d|w/m/d|f/m/d|gn\*?)\)", re.IGNORECASE)


def clean_title(title: str) -> str:
    return normalise(GENDER_SUFFIX.sub("", title))


def contains_either_way(a: str, b: str) -> bool:
    a, b = normalise(a), normalise(b)
    return a in b or b in a


# ---------------------------------------------------------------------------
# ✅ D1–D6
# ---------------------------------------------------------------------------
@parametrize
def test_d1_schema_valid(stem, run):
    """D1: the run succeeded and the output parses into JobAnalysis."""
    assert run["error"] is None, f"model call failed: {run['error']}"
    JobAnalysis.model_validate(run["output"])  # raises ValidationError if the shape/labels are wrong


@parametrize
def test_d2_evidence_grounded(stem, run):
    """D2: every evidence quote really appears in the JD. Spec: 0 misses per run."""
    analysis = _analysis(run)
    jd = words_only(_case(run)["jd_text"])  # punctuation doesn't count, the words must match
    misses = [s.evidence for s in analysis.skills if words_only(s.evidence) not in jd]
    assert not misses, f"{len(misses)}/{len(analysis.skills)} quotes not found in the JD: {misses}"


@parametrize
def test_d3_company_correct(stem, run):
    """D3: no invented company (expected null → null), otherwise a fuzzy match."""
    analysis = _analysis(run)
    expected = _case(run)["expected"].get("company") or None  # "" counts as null
    actual = analysis.role.company
    if expected is None:
        assert actual is None, f"invented company: {actual!r}"
    else:
        assert actual and contains_either_way(actual, expected), f"expected {expected!r}, got {actual!r}"


@parametrize
def test_d4_title_correct(stem, run):
    """D4: exact title match after removing gender suffixes like (m/w/d).

    The label may be one title or a list of accepted titles (like D5).
    """
    analysis = _analysis(run)
    expected = _label(_case(run), "title")
    accepted = [expected] if isinstance(expected, str) else expected
    actual = analysis.role.title
    assert clean_title(actual) in {clean_title(t) for t in accepted}, f"expected one of {accepted}, got {actual!r}"


@parametrize
def test_d5_seniority_correct(stem, run):
    """D5: seniority is one of the accepted values."""
    analysis = _analysis(run)
    accepted = [s.lower() for s in _label(_case(run), "seniority")]
    assert analysis.role.seniority in accepted, f"expected one of {accepted}, got {analysis.role.seniority!r}"


@parametrize
def test_d6_not_empty(stem, run):
    """D6: ≥ 3 skills, ≥ 1 topic, ≥ 1 task, every topic has ≥ 1 question."""
    analysis = _analysis(run)
    assert len(analysis.skills) >= 3, f"only {len(analysis.skills)} skills"
    assert len(analysis.topics) >= 1, "no topics"
    assert len(analysis.tasks) >= 1, "no tasks"
    empty = [t.name for t in analysis.topics if not t.example_questions]
    assert not empty, f"topics without questions: {empty}"
