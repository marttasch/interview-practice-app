"""🔍 Results viewer: one eval case, the job description and two prompt outputs side by side.

Read-only: it only reads evals/datasets/eval_dataset.json and evals/results/*.jsonl,
so it never calls an LLM (free to use).

Usage (from the project root):
    uv run streamlit run evals/viewer.py
"""

import json
from pathlib import Path

import streamlit as st

EVALS_DIR = Path(__file__).resolve().parent
DATASET_PATH = EVALS_DIR / "datasets" / "eval_dataset.json"
RESULTS_DIR = EVALS_DIR / "results"

PRIORITY_ICON = {"must-have": "⭐", "nice-to-have": "➕"}
DIFFICULTY_ICON = {"hard": "🔥", "medium": "📈", "easy": "✅"}


# =======
# 📂 Load data (cached, refresh with the "Reload" button)
# =======

@st.cache_data
def load_dataset() -> dict[str, dict]:
    cases = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    return {c["id"]: c for c in cases}


@st.cache_data
def load_results() -> dict[str, dict[str, dict]]:
    """{file stem: {case_id: result line}} for every results file."""
    results = {}
    for path in sorted(RESULTS_DIR.glob("*.jsonl")):
        lines = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
        results[path.stem] = {r["case_id"]: r for r in lines}
    return results


# =======
# 🎨 Render one output column
# =======

def show_output(stem: str, result: dict | None) -> None:
    st.subheader(stem.split("__")[0])
    if result is None:
        st.warning("No result for this case in this file.")
        return

    st.caption(f"🤖 `{result['model']}` · 🌡️ {result['temperature']} · 🕒 {result['timestamp'][:19]}")
    if usage := result.get("usage"):
        st.caption(f"🔢 tokens in / out: {usage.get('prompt_tokens')} / {usage.get('completion_tokens')}")
    if result.get("error"):
        st.error(result["error"])
    out = result.get("output")
    if not out:
        return

    role = out["role"]
    st.markdown(f"**{role['title']}** · {role.get('company') or '—'} · seniority: `{role.get('seniority')}`")
    st.write(role["summary"])
    if reasoning := out.get("reasoning"):  # CoT prompts only
        with st.expander("🧠 Reasoning (CoT)"):
            st.text(reasoning)

    tab_skills, tab_topics, tab_tasks, tab_raw = st.tabs(
        [f"Skills ({len(out['skills'])})", f"Topics ({len(out['topics'])})",
         f"Tasks ({len(out['tasks'])})", "Raw JSON"])
    with tab_skills:
        for s in out["skills"]:
            st.markdown(f"{PRIORITY_ICON.get(s['priority'], '')} **{s['name']}** · _{s['category']}_")
            st.caption(f"“{s['evidence']}”")
    with tab_topics:
        for t in out["topics"]:
            with st.expander(f"{DIFFICULTY_ICON.get(t['difficulty'], '')} {t['name']}"):
                st.caption(t["why"])
                for q in t["example_questions"]:
                    st.markdown(f"- {q}")
    with tab_tasks:
        for t in out["tasks"]:
            st.markdown(f"- `{t['frequency']}` {t['task']}")
    with tab_raw:
        st.json(out, expanded=False)


# =======
# 🎈 Page
# =======

st.set_page_config(page_title="Eval results viewer", page_icon="🔍", layout="wide")

cases = load_dataset()
results = load_results()

with st.sidebar:
    st.header("🔍 Results viewer")
    if st.button("🔄 Reload files"):
        st.cache_data.clear()
        st.rerun()
    if not results:
        st.error("No files in evals/results/. Run `uv run python -m evals.run_eval` first.")
        st.stop()
    case_id = st.selectbox("Case", list(cases))
    stems = list(results)
    left = st.selectbox("Output A", stems, index=0)
    right = st.selectbox("Output B", stems, index=min(1, len(stems) - 1))
    jd_height = st.slider("Panel height (px)", 300, 1500, 800, step=50)

case = cases[case_id]
st.title(f"📄 {case_id}")
if case.get("notes"):
    st.caption(f"📝 {case['notes']}")

with st.expander("🏷️ Expected labels (hand-written)", expanded=True):
    exp = case.get("expected", {})
    st.markdown(f"**{exp.get('title')}** · {exp.get('company')} · seniority: "
                + ", ".join(f"`{s}`" for s in exp.get("seniority", [])))
    st.markdown("**Must-have skills:** " + " · ".join(exp.get("must_have_skills", [])))

col_jd, col_a, col_b = st.columns([1, 1, 1], border=True)
with col_jd:
    st.subheader("Job description")
    with st.container(height=jd_height, border=False):
        st.markdown(case["jd_text"])
with col_a:
    with st.container(height=jd_height, border=False):
        show_output(left, results[left].get(case_id))
with col_b:
    with st.container(height=jd_height, border=False):
        show_output(right, results[right].get(case_id))
