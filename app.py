"""Streamlit UI only. All logic lives in backend/ (so evals can import it)."""

import streamlit as st

from backend.analyser import DEFAULT_PROVIDER, DEFAULT_TEMPERATURE, PROVIDERS, AnalysisError, analyse_jd
from backend.models import JobAnalysis
from backend.prompts import SYSTEM_PROMPTS
from backend.run_logger import record_run


# =======
# 🎈 UI (Stage 1: understand the role)
# =======

PRIORITY_LABEL = {"must-have": ":red-badge[Must-have]", "nice-to-have": ":orange-badge[Nice-to-have]"}
CATEGORY_LABEL = {
    "technical": ":blue-badge[:material/code: Technical]",
    "tool": ":violet-badge[:material/build: Tool]",
    "soft": ":green-badge[:material/forum: Soft skill]",
}
DIFFICULTY_LABEL = {"easy": "🟢 Easy", "medium": "🟠 Medium", "hard": "🔴 Hard"}


def render_analysis(analysis: JobAnalysis) -> None:
    """Show a JobAnalysis as a readable page instead of raw JSON."""
    role = analysis.role

    # 🏷️ Role overview
    with st.container(border=True):
        st.subheader(role.title)
        with st.container(horizontal=True):
            st.metric("Seniority", (role.seniority or "not mentioned").title(), border=True)
            st.metric("Company", role.company or "Not mentioned", border=True)
            st.metric("Skills found", len(analysis.skills), border=True)
        st.write(role.summary)

    tab_skills, tab_topics, tab_tasks, tab_json = st.tabs(
        [":material/psychology: Skills", ":material/school: Topics",
         ":material/checklist: Tasks", ":material/data_object: Raw JSON"]
    )

    # 🧠 Skills: must-have vs nice-to-have side by side
    with tab_skills:
        col_must, col_nice = st.columns(2)
        for col, priority in ((col_must, "must-have"), (col_nice, "nice-to-have")):
            skills = [s for s in analysis.skills if s.priority == priority]
            with col:
                st.markdown(f"#### {PRIORITY_LABEL[priority]} ({len(skills)})")
                if not skills:
                    st.caption("None listed in the job description.")
                for skill in skills:
                    with st.container(border=True):
                        st.markdown(f"**{skill.name}** {CATEGORY_LABEL[skill.category]}")
                        st.caption(f"“{skill.evidence}”")

    # 📚 Topics: one expander per topic with example questions
    with tab_topics:
        for topic in analysis.topics:
            with st.expander(f"{topic.name} · {DIFFICULTY_LABEL[topic.difficulty]}"):
                st.markdown(f"**Why:** {topic.why}")
                st.markdown("**Example questions:**")
                st.markdown("\n".join(f"- {q}" for q in topic.example_questions))

    # 📋 Tasks: simple table
    with tab_tasks:
        st.dataframe(
            [{"Task": t.task, "Frequency": t.frequency} for t in analysis.tasks],
            hide_index=True,
            alt=f"{len(analysis.tasks)} responsibilities of the role and how often they happen",
        )

    # 🧩 Raw JSON for debugging / prompt comparison
    with tab_json:
        st.json(analysis.model_dump())


st.set_page_config(page_title="Interview prep · JD analyser", page_icon="🎯", layout="wide")
st.title("Interview prep")
st.caption("Paste a job description to see the role, the skills it asks for and what to prepare.")

with st.sidebar:
    st.header("Developer settings")
    provider = st.radio(
        "Provider", list(PROVIDERS), index=list(PROVIDERS).index(DEFAULT_PROVIDER),
        format_func=lambda p: PROVIDERS[p]["label"],
        help="LM Studio runs on your own hardware: free, and the JD never leaves your network.",
    )
    models = PROVIDERS[provider]["models"]
    model = st.selectbox(
        "Model", models, index=models.index(PROVIDERS[provider]["default_model"]),
        accept_new_options=True, help="Edit the list in config.toml, or type any model ID.",
    )
    prompt_name = st.selectbox("System prompt", list(SYSTEM_PROMPTS))
    temperature = st.slider("Temperature", 0.0, 1.0, DEFAULT_TEMPERATURE, step=0.1)

jd = st.text_area("Job description", height=250, placeholder="Paste the job posting here…")

# session_state keeps the result across reruns (e.g. when you touch the sidebar),
# so you don't pay for a new API call every time.
if st.button("Analyse", type="primary", icon=":material/search:", disabled=not jd.strip()):
    with st.spinner("Analysing…"):
        log = {"provider": provider, "model": model,
               "prompt_version": prompt_name, "temperature": temperature}
        try:
            analysis, usage = analyse_jd(
                jd, SYSTEM_PROMPTS[prompt_name],
                model=model, temperature=temperature, provider=provider,
            )
            record_run(jd, analysis, usage=usage, **log)  # 📝 feeds the eval dataset
            st.session_state["analysis"] = analysis
            st.session_state["usage"] = usage
            st.session_state["analysis_prompt"] = prompt_name
            st.session_state["analysis_model"] = f"{provider}/{model}"
        except AnalysisError as e:  # show API / parsing problems on the page
            record_run(jd, None, error=str(e), **log)
            st.error(str(e), title="Analysis failed")

if "analysis" in st.session_state:
    usage = st.session_state.get("usage")
    if usage:
        st.caption(
            f"Model: {st.session_state['analysis_model']} · "
            f"Prompt: {st.session_state['analysis_prompt']} · "
            f"Tokens: {usage.prompt_tokens} in · {usage.completion_tokens} out"
        )
    render_analysis(st.session_state["analysis"])
