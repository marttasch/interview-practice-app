"""🧑‍⚖️ Human review app: label S1-S5 by hand, blind, one row at a time (EVAL_SPEC sections 4 + 7).

A click-through replacement for typing labels into the calibration spreadsheet.
One row = one (Run, Case, Criterion). You label it Pass / Fail / N/A + a one-line
reason, criterion by criterion: first every S1 row, then every S2 row, ... up to S5.
Each screen shows the rubric for that criterion and only the part of the output
it is about, with the JD next to it. So you judge with the same rules as the judge.

Blind on purpose: it never opens evals/results/judge/, so the judge's verdicts
can't bias you. It only reads evals/datasets/eval_dataset.json and
evals/results/*.jsonl, so it never calls an LLM (free to use).

Labellers: pick yours in the sidebar. Labels are saved on every "Save & next",
keyed by Run + Case + Criterion (the same key as the Review sheet):
- martin: evals/human_review/human_labels.json. build_calibration.py fills
  Review D + E from that file.
- anyone else (e.g. labeller-b): evals/human_review/human_labels_<id>.json,
  same format.
The app only reads the current labeller's own file, so nobody sees someone
else's labels while labelling. Other labels file (e.g. for tests): set
HUMAN_LABELS_PATH, the other labellers' files then sit next to it.

Lock: ?labeller=<id> in the URL hides the picker and fixes the labeller, e.g.
send labeller-b this link: http://localhost:8501/?labeller=labeller-b
An unknown id stops the app (no fallback to martin). This only guards against
switching by accident. It isn't real security: anyone can edit the URL.

Sample: if evals/human_review/calibration_sample.json exists (made by
make_sample.py), you only see the outputs assigned to you (the shared overlap
+ your own share). Without it you see every row. Other sample file: set
CALIBRATION_SAMPLE_PATH.

A bit of motivation: toasts at 25 / 50 / 75 % and for every finished output,
balloons at the end. It rewards progress only, never speed or a verdict.

Usage (from the project root):
    uv run python -m evals.human_review.make_sample   # optional, once
    uv run streamlit run evals/human_review/review_app.py

When martin has labelled every row: run the judge, then build the sheet without --blind:
    uv run python -m evals.judges.run_judge
    uv run python -m evals.human_review.build_calibration
"""

import itertools
import json
import os
import re
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

import streamlit as st

# `streamlit run` only puts this file's folder on the import path. Add the project
# root too, so `import evals...` works (like `python -m` does for the other scripts).
PROJECT_DIR = Path(__file__).resolve().parents[2]
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from evals.human_review.build_calibration import (  # noqa: E402  (needs the path fix above)
    CRITERIA,
    DATASET_PATH,
    GENERAL_RULES,
    LABELS_PATH,
    Criterion,
    load_runs,
    read_human_labels,
    run_label,
)
from evals.human_review.make_sample import (  # noqa: E402
    DEFAULT_LABELLERS,
    MAIN_LABELLER,
    SAMPLE_PATH,
    read_sample,
)
from evals.judges.prompts import JUDGE_SYSTEM_PROMPT  # noqa: E402  (the rubric text, not the verdicts)

RESULTS = ["Pass", "Fail", "N/A"]   # same choices as the Review sheet's dropdown
RESULT_ICON = {"Pass": ":material/check_circle:", "Fail": ":material/cancel:", "N/A": ":material/do_not_disturb_on:"}
UNLABELLED_ICON = ":material/radio_button_unchecked:"
RESULT_EMOJI = {"Pass": "✅ Pass", "Fail": "❌ Fail", "N/A": "➖ N/A"}   # button text only, the saved value stays plain
PRIORITY_BADGE = {"must-have": ":orange-badge[⭐ must-have]", "nice-to-have": ":blue-badge[➕ nice-to-have]"}
PRIORITY_COLOR = {"must-have": "orange", "nice-to-have": "blue"}   # JD highlight colors on S3
CATEGORIES = ["technical", "tool", "soft"]
MILESTONES = [25, 50, 75]   # % of your rows that get a toast (100 % gets the balloons)
CHEERS = [   # rotate per saved label. Progress only: nothing about speed or about Pass / Fail
    "Careful eyes make good data.",
    "One more row for a fairer judge.",
    "Nice and steady.",
    "The judge will have to live up to this.",
    "Every label makes the eval a bit more honest.",
    "Good call, whatever the call was.",
]


class ReviewRow(NamedTuple):
    key: tuple[str, str, str]   # (Run, Case, Criterion), the same key as the Review sheet
    crit: Criterion
    run: dict                   # one saved output line (case_id, prompt_version, model, output, ...)


# =======
# 📂 Load data (cached, refresh with the "Reload files" button)
# =======

@st.cache_data
def load_data() -> tuple[dict[str, dict], list[dict]]:
    """(cases by id, saved outputs). The same files build_calibration reads, never the judge folder."""
    cases = {c["id"]: c for c in json.loads(DATASET_PATH.read_text(encoding="utf-8"))}
    runs = [run for _, run in load_runs()]   # every output that exists (output != null)
    return cases, runs


def build_rows(runs: list[dict]) -> list[ReviewRow]:
    """Criterion by criterion: all S1 rows, then all S2 rows, ... S5.

    Inside one criterion we go case by case, so the same JD stays on screen
    for every run of that case (less re-reading).
    """
    case_order = list(dict.fromkeys(run["case_id"] for run in runs))   # unique, in run order
    by_case = sorted(runs, key=lambda run: case_order.index(run["case_id"]))   # stable: keeps the file order
    return [ReviewRow((run_label(run), run["case_id"], crit.id), crit, run) for crit in CRITERIA for run in by_case]


def assigned_outputs(sample: dict, labeller: str) -> set[tuple[str, str]]:
    """The (run, case) outputs this labeller labels: the overlap + their own share."""
    return {(o["run"], o["case"]) for o in sample["assignments"].get(labeller, [])}


# =======
# 🏷️ Labels files (human_labels.json + one per other labeller)
# =======

def labels_path(labeller: str) -> Path:
    """martin keeps human_labels.json (build_calibration reads it), anyone else gets human_labels_<id>.json."""
    if labeller == MAIN_LABELLER:
        return LABELS_PATH
    return LABELS_PATH.with_name(f"{LABELS_PATH.stem}_{labeller}{LABELS_PATH.suffix}")


def is_labelled(labels: dict, key: tuple[str, str, str]) -> bool:
    return labels.get(key, {}).get("result") in RESULTS


def save_label(path: Path, key: tuple[str, str, str], result: str, reason: str, rubric_note: str) -> dict:
    """Save one label to `path` and return all labels in it.

    Re-reads the file first (another tab may have saved meanwhile), then writes
    atomically: a temp file next to it + os.replace. So a crash mid-write can
    never leave a half-written labels file behind.
    """
    labels = read_human_labels(path)
    run, case, criterion = key
    labels[key] = {
        "run": run, "case": case, "criterion": criterion,
        "result": result, "reason": reason, "rubric_note": rubric_note,
        "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    # "run | case | criterion" keys are only for reading the file, sorted so diffs stay small
    data = {" | ".join(k): rec for k, rec in sorted(labels.items())}

    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp, path)   # atomic: the old file or the new one, never half of it
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return labels


# =======
# 🔦 Highlight the evidence quotes in the JD (same normalising as check D2)
# =======

# D2 (evals/unit_tests/test_analyser.py) compares quote and JD after normalising both:
# lowercase, no markdown * _, straight quotes/dashes, single spaces. We do the same,
# but also remember where each normalised character came from, so a match can be
# highlighted in the original (markdown) JD text.
SAME_CHAR = {"’": "'", "‘": "'", "“": '"', "”": '"', "—": "-", "–": "-"}


def normalise_with_map(text: str) -> tuple[str, list[int]]:
    """D2's normalise(text), plus origin[i] = the index in `text` that character i came from."""
    chars: list[str] = []
    origin: list[int] = []
    for i, ch in enumerate(text):
        if ch in "*_":                          # markdown markers don't count
            continue
        if ch.isspace():
            if chars and chars[-1] != " ":      # a run of spaces/newlines becomes one space
                chars.append(" ")
                origin.append(i)
            continue
        for low in SAME_CHAR.get(ch, ch).lower():   # .lower() can return 2 characters (rare)
            chars.append(low)
            origin.append(i)
    if chars and chars[-1] == " ":              # no trailing space (like .strip())
        chars.pop()
        origin.pop()
    return "".join(chars), origin


def find_quote(quote: str, jd_norm: str, origin: list[int]) -> list[tuple[int, int]]:
    """Every place the quote appears in the JD, as (start, end) positions in the original JD text."""
    needle = normalise_with_map(quote)[0]
    spans = []
    start = jd_norm.find(needle) if needle else -1   # an empty quote proves nothing: not found
    while start != -1:
        end = start + len(needle)
        spans.append((origin[start], origin[end - 1] + 1))
        start = jd_norm.find(needle, end)
    return spans


def no_math(text: str) -> str:
    """Streamlit reads $...$ as LaTeX math. Escape the dollar signs, so salaries stay plain text."""
    return text.replace("$", "\\$")


def render_line(line: str, marks: list[tuple[tuple[str, str], ...]]) -> str:
    """One JD line as markdown, with :color-background[...] + a number badge on the highlighted parts."""
    if not any(marks):
        return no_math(line)   # no highlight: the line stays exactly as it is
    # A highlight can't cut through **bold**, so this line loses its bold markers
    bold = {i for m in re.finditer(r"\*\*|__", line) for i in (m.start(), m.start() + 1)}
    kept = [(ch, mark) for i, (ch, mark) in enumerate(zip(line, marks)) if i not in bold]
    parts = []
    for mark, group in itertools.groupby(kept, key=lambda pair: pair[1]):   # runs with the same highlight
        text = no_math("".join(ch for ch, _ in group))
        if not mark or not text.strip():
            parts.append(text)
            continue
        color = mark[0][1]
        tags = ", ".join(tag for tag, _ in mark)
        text = text.replace("[", "\\[").replace("]", "\\]")   # a ] would end the highlight early
        space = " " if parts and parts[-1].endswith("]") else ""   # so ":...[" right after a "]" still parses
        parts.append(f"{space}:{color}-background[{text}] :{color}-badge[{tags}]")
    return "".join(parts)


def highlight_jd(jd: str, quotes: list[tuple[str, str, str]]) -> tuple[str, list[bool]]:
    """The JD as markdown with every quote highlighted.

    quotes = [(tag, quote, color), ...], e.g. ("3", "Ruby on Rails (Must have)", "orange").
    Returns (markdown, found_verbatim per quote).
    """
    jd_norm, origin = normalise_with_map(jd)
    marks: list[tuple[tuple[str, str], ...]] = [()] * len(jd)   # per JD character: the (tag, color)s on it
    found = []
    for tag, quote, color in quotes:
        spans = find_quote(quote, jd_norm, origin)
        found.append(bool(spans))
        for start, end in spans:
            for i in range(start, end):
                marks[i] += ((tag, color),)
    lines, line_start = [], 0
    for line in jd.split("\n"):
        lines.append(render_line(line, marks[line_start:line_start + len(line)]))
        line_start += len(line) + 1   # +1 for the "\n"
    return "\n".join(lines), found


# =======
# 📜 Rubric text from the judge prompt (evals/judges/prompts.py), so it's never out of sync
# =======

def prompt_section(title_start: str) -> str:
    """The body of the first '### <title_start>...' section in the judge prompt, up to the next heading."""
    lines = JUDGE_SYSTEM_PROMPT.splitlines()
    for i, line in enumerate(lines):
        if line.startswith(f"### {title_start}"):
            body = itertools.takewhile(lambda nxt: not nxt.startswith("#"), lines[i + 1:])
            return "\n".join(body).strip()
    return ""


def show_prompt_section(title_start: str) -> None:
    st.markdown(prompt_section(title_start) or f":gray[(no '### {title_start}' section in evals/judges/prompts.py)]")


# =======
# 🧭 Navigation (callbacks run before the next rerun)
# =======

def widget_key(field: str, labeller: str, key: tuple[str, str, str]) -> str:
    """One widget key per labeller + row, so every row gets its own inputs (prefilled from its saved label).

    The labeller is part of it, so a switch never carries one labeller's input over to the next.
    """
    return f"{field}|{labeller}|{'|'.join(key)}"


def next_unlabelled(keys: list[tuple[str, str, str]], labels: dict, after: int) -> int:
    """The first unlabelled row after `after` (wraps around), or `after` if every other row is labelled."""
    for step in range(1, len(keys) + 1):
        i = (after + step) % len(keys)
        if not is_labelled(labels, keys[i]):
            return i
    return after


def go_to(pos: int) -> None:
    st.session_state.pos = pos


def save_and_next(keys: list[tuple[str, str, str]], pos: int, labeller: str) -> None:
    """'Save & next': check the input, save it, move to the next row."""
    key = keys[pos]
    result = st.session_state.get(widget_key("result", labeller, key))
    reason = (st.session_state.get(widget_key("reason", labeller, key)) or "").strip()
    note = (st.session_state.get(widget_key("note", labeller, key)) or "").strip()
    if result not in RESULTS:
        st.session_state.flash = ("error", "Pick Pass, Fail or N/A first.")
        return
    if not reason:
        st.session_state.flash = ("error", "Write a one-line reason first: what you checked and what you found.")
        return
    path = labels_path(labeller)
    before = read_human_labels(path)
    labels = save_label(path, key, result, reason, note)
    st.session_state.flash = ("saved", f"Saved {result}: {' · '.join(key)}")
    queue_rewards(keys, key, before, labels, labeller)
    # Last row: jump back to a row you skipped (if any)
    st.session_state.pos = pos + 1 if pos + 1 < len(keys) else next_unlabelled(keys, labels, pos)


def switch_labeller() -> None:
    """A new labeller starts at their first unlabelled row, without the last labeller's messages."""
    for name in ("pos", "flash", "rewards"):
        st.session_state.pop(name, None)


# =======
# 🎉 Small rewards: progress only, never speed or a verdict (that would bias the labels)
# =======

def cheer(n: int) -> str:
    return CHEERS[n % len(CHEERS)]


def output_done(labels: dict, keys: list[tuple[str, str, str]], output: tuple[str, str]) -> bool:
    """Are all criteria of this (run, case) output labelled?"""
    return all(is_labelled(labels, k) for k in keys if k[:2] == output)


def queue_rewards(keys: list[tuple[str, str, str]], key: tuple[str, str, str], before: dict, after: dict,
                  labeller: str) -> None:
    """After a save: count it, and queue a toast if it crossed a milestone or finished an output.

    `fired` remembers every toast, so it shows once per session, even if you edit labels later.
    """
    saved = st.session_state.saved_count
    saved[labeller] = saved.get(labeller, 0) + 1
    fired, rewards = st.session_state.fired, st.session_state.setdefault("rewards", [])

    done_before = sum(is_labelled(before, k) for k in keys)
    done_after = sum(is_labelled(after, k) for k in keys)
    crossed = [pct for pct in MILESTONES if done_before * 100 < pct * len(keys) <= done_after * 100
               and (labeller, pct) not in fired]
    fired.update((labeller, pct) for pct in crossed)
    if crossed and done_after < len(keys):   # the last row gets the balloons instead
        rewards.append((f"{max(crossed)} % of your rows labelled! {cheer(saved[labeller])}", ":material/flag:"))

    output = key[:2]
    if (labeller, output) not in fired and output_done(after, keys, output) and not output_done(before, keys, output):
        fired.add((labeller, output))
        outputs = list(dict.fromkeys(k[:2] for k in keys))
        n_done = sum(output_done(after, keys, o) for o in outputs)
        rewards.append((f"Output {n_done}/{len(outputs)} done!", ":material/task_alt:"))


# =======
# 🎨 Criterion views: only the part of the output each criterion is about
# =======

def show_criterion(crit: Criterion) -> None:
    """The rubric card: what to check and when it passes."""
    with st.container(border=True):
        st.markdown(f"#### {crit.id} · {crit.name}")
        st.markdown(f"**Question:** {crit.question}  \n**Pass rule:** {crit.pass_rule}  \n"
                    f"**Target:** {crit.threshold} · weight {crit.weight}")
        st.caption(f"**General rules:** {GENERAL_RULES}")
        with st.expander(f"Judge prompt wording for {crit.id}"):
            show_prompt_section(f"{crit.id} ")


def show_s1(case: dict | None, out: dict, found: list[bool]) -> None:
    must_haves = case["expected"].get("must_have_skills", []) if case else []
    left, right = st.columns(2)
    with left:
        st.markdown(f"**🏷️ Must-haves, hand-labelled ({len(must_haves)})**")
        if must_haves:
            st.markdown("\n".join(f"- {m}" for m in must_haves))
        else:
            st.info("No must-have labels for this case.")
    with right:
        st.markdown(f"**🧠 Output skills ({len(out['skills'])})**")
        st.markdown("\n".join(f"- {s['name']} {PRIORITY_BADGE.get(s['priority'], s['priority'])}"
                              for s in out["skills"]))
    with st.expander("Topics and tasks (a must-have that's only here counts as missing)"):
        st.markdown("**📚 Topics:** " + (" · ".join(t["name"] for t in out["topics"]) or "(none)"))
        st.markdown("**📋 Tasks:** " + (" · ".join(t["task"] for t in out["tasks"]) or "(none)"))


def show_s2(case: dict | None, out: dict, found: list[bool]) -> None:
    st.caption(f"{sum(found)} of {len(found)} quotes found verbatim in the JD (same check as D2). "
               "The numbers match the highlights in the JD.")
    for n, (skill, ok) in enumerate(zip(out["skills"], found), 1):
        badge = ":green-badge[:material/check: found in JD]" if ok else ":red-badge[:material/warning: not found verbatim]"
        st.markdown(f"**{n}. {skill['name']}** {badge}")
        st.markdown("> " + no_math(skill["evidence"]).replace("\n", "\n> "))


def show_s3(case: dict | None, out: dict, found: list[bool]) -> None:
    st.caption("Where does each quote sit in the JD? Check the heading above it and words like "
               "must / ideally / a plus. The numbers match the JD highlights (orange = must-have, blue = nice-to-have).")
    for n, skill in enumerate(out["skills"], 1):
        st.markdown(f"**{n}. {skill['name']}** {PRIORITY_BADGE.get(skill['priority'], skill['priority'])}")
        st.caption(f"“{no_math(skill['evidence'])}”")


def show_s4(case: dict | None, out: dict, found: list[bool]) -> None:
    with st.expander("Category definitions (from the judge prompt)", expanded=True):
        show_prompt_section("Skills")
    extra = [c for c in dict.fromkeys(s["category"] for s in out["skills"]) if c not in CATEGORIES]
    for category in CATEGORIES + extra:   # extra = labels outside the schema (shouldn't happen, D1 checks it)
        skills = [s for s in out["skills"] if s["category"] == category]
        st.markdown(f"**{category}** ({len(skills)})")
        if skills:
            # The quote shows what a vague name like "Backend Technology" really means
            st.markdown("\n".join(f"- {s['name']} :gray[“{no_math(s['evidence'])}”]" for s in skills))
        else:
            st.caption("(none)")


def show_s5(case: dict | None, out: dict, found: list[bool]) -> None:
    with st.expander("Definitions: skill vs. topic vs. task (from the judge prompt)", expanded=True):
        show_prompt_section("skill vs. topic vs. task")
    for title, items in [("🧠 Skills", [s["name"] for s in out["skills"]]),
                         ("📚 Topics", [t["name"] for t in out["topics"]]),
                         ("📋 Tasks", [t["task"] for t in out["tasks"]])]:
        st.markdown(f"**{title} ({len(items)})**")
        st.markdown("\n".join(f"- {item}" for item in items) or ":gray[(none)]")


VIEWS = {  # criterion id -> (panel title, render function)
    "S1": ("Must-haves vs. output skills", show_s1),
    "S2": ("Skills and their evidence quotes", show_s2),
    "S3": ("Skills and their priority", show_s3),
    "S4": ("Skills by category", show_s4),
    "S5": ("Skills, topics and tasks", show_s5),
}


# =======
# 🎈 Page
# =======

st.set_page_config(page_title="Human review: S1-S5 labels", page_icon="🧑‍⚖️", layout="wide")

cases, runs = load_data()
if not runs:
    st.error("No outputs in evals/results/. Run `uv run python -m evals.run_eval` first.")
    st.stop()

try:
    sample = read_sample(SAMPLE_PATH)   # read on every rerun: tiny file, always fresh
except Exception as e:  # broken file: stop instead of showing the wrong rows
    st.error(f"Can't read the sample file `{SAMPLE_PATH}` ({e}). Fix or move it, then reload the page.")
    st.stop()

# Who is labelling? Everything below only uses this labeller's own labels file.
labellers = list(sample["assignments"]) if sample else DEFAULT_LABELLERS
if st.session_state.get("labeller") not in labellers:   # e.g. a new sample file without that labeller
    st.session_state.pop("labeller", None)
locked = st.query_params.get("labeller")   # ?labeller=<id>: no picker, only this labeller
if locked is not None and locked not in labellers:   # no fallback to martin: that would show his labels
    st.error(f"Unknown labeller `{locked}` in the URL. Known labellers: {', '.join(labellers)}. "
             "Check the link you got.")
    st.stop()
with st.sidebar:
    st.header("🧑‍⚖️ Human review")
    if locked is not None:
        if st.session_state.get("labeller") != locked:   # first run, or the URL changed in this session
            switch_labeller()
            st.session_state.labeller = locked
        labeller = locked
        st.markdown(f"Labelling as: **{locked}** (locked)")
    else:
        labeller = st.selectbox("Labeller", labellers, key="labeller", on_change=switch_labeller,
                                help="Your labels go to your own file. Nobody sees anyone else's labels here.")
labeller_file = labels_path(labeller)

# Sample: only this labeller's outputs (the overlap + their own share)
missing = 0
if sample:
    assigned = assigned_outputs(sample, labeller)
    present = {(run_label(run), run["case_id"]) for run in runs}
    missing = len(assigned - present)
    runs = [run for run in runs if (run_label(run), run["case_id"]) in assigned]
    sample_mode = f"🎲 Sample: {len(assigned)} outputs ({len(sample.get('overlap', []))} overlap)"
    if not runs:
        st.error(f"None of the outputs assigned to `{labeller}` in `{SAMPLE_PATH.name}` are in evals/results/. "
                 "Did the results change? Make a new sample with `make_sample.py --force`.")
        st.stop()
else:
    sample_mode = "No sample file: showing all rows"
rows = build_rows(runs)
keys = [row.key for row in rows]

try:
    labels = read_human_labels(labeller_file)   # read on every rerun: tiny file, always fresh
except Exception as e:  # broken file: stop instead of overwriting your labels
    st.error(f"Can't read `{labeller_file}` ({e}). Fix or move the file, then reload the page.")
    st.stop()

# Session state, all in one place
if "pos" not in st.session_state:   # start at the first unlabelled row
    st.session_state.pos = next((i for i, k in enumerate(keys) if not is_labelled(labels, k)), 0)
st.session_state.pos = min(st.session_state.pos, len(rows) - 1)   # fewer rows after a reload?
st.session_state.setdefault("celebrated_by", set())   # labellers who got their balloons
st.session_state.setdefault("fired", set())           # reward toasts already shown: (labeller, milestone or output)
st.session_state.setdefault("saved_count", {})        # labels saved this session, per labeller
flash = st.session_state.pop("flash", None)           # message from the last callback (saved / error)
rewards = st.session_state.pop("rewards", [])         # reward toasts from the last save

pos = st.session_state.pos
row = rows[pos]
crit_rows = {crit.id: [i for i, r in enumerate(rows) if r.crit.id == crit.id] for crit in CRITERIA}
done = sum(is_labelled(labels, k) for k in keys)
n_saved = st.session_state.saved_count.get(labeller, 0)

with st.sidebar:
    labels_shown = (labeller_file.relative_to(PROJECT_DIR) if labeller_file.is_relative_to(PROJECT_DIR)
                    else labeller_file)
    st.caption(f"🙈 Blind: the judge's verdicts and other labellers' labels are never loaded.  \n"
               f"💾 Labels: `{labels_shown}`  \n{sample_mode}")
    st.caption(f"✍️ {n_saved} label(s) saved this session" + (f" · {cheer(n_saved)}" if n_saved else ""))
    if st.button("Reload files", icon=":material/refresh:"):
        st.cache_data.clear()
        st.rerun()
    panel_height = st.slider("Panel height (px)", 300, 1500, 600, step=50)

    st.subheader("Rows")
    for crit in CRITERIA:
        idx = crit_rows[crit.id]
        n_done = sum(is_labelled(labels, keys[i]) for i in idx)
        with st.expander(f"{crit.id} {crit.name} · {n_done}/{len(idx)}", expanded=crit.id == row.crit.id):
            for i in idx:
                run, case_id, _ = keys[i]
                st.button(f"{case_id} · {run}", key=f"goto|{i}",
                          icon=RESULT_ICON.get(labels.get(keys[i], {}).get("result"), UNLABELLED_ICON),
                          type="primary" if i == pos else "tertiary", width="stretch",
                          on_click=go_to, args=(i,))

st.title("🧑‍⚖️ Human review: S1-S5")

# 🎉 Every row labelled: celebrate once, then show the next step
if done == len(keys):
    if labeller not in st.session_state.celebrated_by:
        st.balloons()
        st.session_state.celebrated_by.add(labeller)
    if labeller == MAIN_LABELLER:
        st.success("Next: run the judge (`uv run python -m evals.judges.run_judge`), then build the calibration "
                   "sheet **without** `--blind` (`uv run python -m evals.human_review.build_calibration`). "
                   "Your labels come from human_labels.json, so you can still fix any row here and rebuild.",
                   title=f"All {len(keys)} rows labelled 🎉", icon=":material/celebration:")
    else:   # no judge or calibration steps here: those would show the judge's verdicts and martin's labels
        st.success(f"Thank you! Your labels are saved in `{labels_shown}`. Hand that file to Martin. "
                   "You can still fix any row here before you do.",
                   title=f"All {len(keys)} rows labelled 🎉", icon=":material/celebration:")
else:
    st.session_state.celebrated_by.discard(labeller)

if missing:
    st.warning(f"{missing} output(s) assigned to you in `{SAMPLE_PATH.name}` aren't in evals/results/ anymore. "
               "Did the results change?")

if len(set(keys)) < len(keys):
    st.warning("Two result files share a prompt prefix + model, so some rows share one label key "
               "(same problem as in build_calibration). Rename one of the prompt versions.")

# Progress: overall + per criterion
st.progress(done / len(keys), text=f"{done} of {len(keys)} rows labelled")
with st.container(horizontal=True):
    for crit in CRITERIA:
        idx = crit_rows[crit.id]
        n_done = sum(is_labelled(labels, keys[i]) for i in idx)
        complete = n_done == len(idx)
        st.badge(f"{crit.id} {n_done}/{len(idx)}", icon=":material/check_circle:" if complete else ":material/pending:",
                 color="green" if complete else "gray")

# Where am I?
idx = crit_rows[row.crit.id]
st.subheader(f"Row {pos + 1} of {len(rows)}: {row.crit.id} {row.crit.name}")
st.caption(f"Run `{row.key[0]}` · Case `{row.key[1]}` · {row.crit.id} row {idx.index(pos) + 1} of {len(idx)}")

show_criterion(row.crit)

# The evidence (left) next to the JD (right)
case = cases.get(row.run["case_id"])
out = row.run["output"]
jd = case["jd_text"] if case else ""
quotes = []
if row.crit.id == "S2":
    quotes = [(str(n), s["evidence"], "orange") for n, s in enumerate(out["skills"], 1)]
elif row.crit.id == "S3":
    quotes = [(str(n), s["evidence"], PRIORITY_COLOR.get(s["priority"], "gray")) for n, s in enumerate(out["skills"], 1)]
jd_markdown, found = highlight_jd(jd, quotes)

col_view, col_jd = st.columns(2, border=True)
with col_view:
    title, show_view = VIEWS[row.crit.id]
    st.markdown(f"**{title}**")
    with st.container(height=panel_height, border=False):
        show_view(case, out, found)
with col_jd:
    st.markdown("**Job description**" + (" · highlighted: the evidence quotes" if quotes else ""))
    with st.container(height=panel_height, border=False):
        if case:
            st.markdown(jd_markdown)
        else:
            st.warning(f"Case `{row.run['case_id']}` isn't in the dataset, so there's no JD (and no must-haves).")
    with st.expander("Raw output JSON"):
        st.json(out, expanded=2)

# Your label
if flash and flash[0] == "saved":
    st.toast(flash[1], icon=":material/check:")
for text, icon in rewards:
    st.toast(text, icon=icon)
saved = labels.get(row.key, {})
with st.form("label_form"):
    st.markdown(f"**Your label for {row.crit.id}** · {row.key[1]} · {row.key[0]}")
    if flash and flash[0] == "error":
        st.error(flash[1])
    st.segmented_control("Verdict", RESULTS, format_func=RESULT_EMOJI.get,
                         key=widget_key("result", labeller, row.key),
                         default=saved.get("result") if saved.get("result") in RESULTS else None)
    st.text_input("Reason (one line, required)", value=saved.get("reason", ""),
                  key=widget_key("reason", labeller, row.key), required=True,
                  placeholder="What you checked and what you found, e.g. 'Ruby on Rails not in skills'")
    st.text_input("Rubric note (optional)", value=saved.get("rubric_note", ""),
                  key=widget_key("note", labeller, row.key),
                  placeholder="A problem with the rubric itself, e.g. 'pass rule unclear for merged skills'")
    st.form_submit_button("Save & next", type="primary", icon=":material/save:", key="save",
                          on_click=save_and_next, args=(keys, pos, labeller))
    st.caption((f"Last saved {saved['updated_at']}. " if saved.get("updated_at") else "Not labelled yet. ")
               + "Enter in a text field = Save & next.")

with st.container(horizontal=True):
    st.button("Back", icon=":material/arrow_back:", key="back", disabled=pos == 0, on_click=go_to, args=(pos - 1,))
    st.button("Next", icon=":material/arrow_forward:", key="next", disabled=pos == len(rows) - 1,
              on_click=go_to, args=(pos + 1,))
    st.button("Jump to next unlabelled", icon=":material/skip_next:", key="jump", disabled=done == len(keys),
              on_click=go_to, args=(next_unlabelled(keys, labels, pos),))
st.caption("Back / Next / Jump don't save: unsaved changes on this row are dropped.")
