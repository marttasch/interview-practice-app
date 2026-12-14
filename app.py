"""Streamlit UI only. All logic lives in backend/ (so evals can import it)."""

from datetime import datetime

import streamlit as st
from openai.types import CompletionUsage

from backend.analyser import (
    DEFAULT_PROMPT, DEFAULT_PROVIDER, DEFAULT_TEMPERATURE, DEVELOPER_MODE, PROVIDERS, AnalysisError, analyse_jd,
)
from backend.models import JobAnalysis
from backend.prompts import DELIMITED_PROMPTS, SYSTEM_PROMPTS, output_model_for
from backend.run_logger import load_runs, record_run


# =======
# 🎈 UI
# =======

# Priority uses yellow/gray on purpose: red/orange already mean "hard/medium" on the Topics tab
PRIORITY_LABEL = {
    "must-have": ":yellow-badge[:material/star: Must-have]",
    "nice-to-have": ":gray-badge[:material/add_circle: Nice-to-have]",
}
CATEGORY_LABEL = {
    "technical": ":blue-badge[:material/code: Technical]",
    "tool": ":violet-badge[:material/build: Tool]",
    "soft": ":green-badge[:material/forum: Soft skill]",
}
CATEGORY_PILL = {"technical": ":material/code: Technical", "tool": ":material/build: Tool",
                 "soft": ":material/forum: Soft skill"}
PRIORITY_ORDER = list(PRIORITY_LABEL)  # must-have -> nice-to-have
CATEGORY_ORDER = list(CATEGORY_LABEL)  # technical -> tool -> soft
DIFFICULTY_LABEL = {
    "hard": ":red-badge[:material/local_fire_department: Hard]",
    "medium": ":orange-badge[:material/trending_up: Medium]",
    "easy": ":green-badge[:material/check_circle: Easy]",
}
DIFFICULTY_ORDER = list(DIFFICULTY_LABEL)  # hard -> medium -> easy
FREQUENCY_LABEL = {
    "daily": ":blue-badge[:material/today: Daily]",
    "weekly": ":violet-badge[:material/date_range: Weekly]",
    "monthly": ":gray-badge[:material/calendar_month: Monthly]",
}
FREQUENCY_ORDER = list(FREQUENCY_LABEL)  # daily -> weekly -> monthly


def page_css() -> str:
    """Small CSS tweaks Streamlit has no option for (tabs, bigger role chips, JD card)."""
    mode = st.context.theme.type or "dark"  # "light" / "dark", follows the user's choice
    accent = st.get_option(f"theme.{mode}.primaryColor")
    return f"""<style>
        /* 🗂️ Tabs: bordered, bigger "real tabs"; the active one in the accent color */
        .stTabs [role="tablist"] {{ gap: 0.5rem; }}
        /* 📌 Sticky tab header: the tab bar + each tab's summary/filter (.st-key-tab_head_*)
           stay under the app header while you scroll, so you always see where you are.
           top: app header 3.75rem + tab bar 3rem (measured: 54px at 18px base font).
           6.7rem = the head slides a hair UNDER the bar, so no gap shows between them */
        .stTabs [role="tablist"] {{
            position: sticky;
            top: 3.75rem;
            z-index: 11;
            padding-top: 0.5rem;
        }}
        /* sticky goes on Streamlit's wrapper div: the keyed container sits alone in it,
           and sticky can't move outside its parent (it would never stick) */
        [data-testid="stLayoutWrapper"]:has(> [class*="st-key-tab_head"]) {{
            position: sticky;
            top: 6.7rem;
            z-index: 10;
            padding: 0.5rem 0;
            border-bottom: 1px solid rgba(128, 128, 128, 0.35);
        }}
        /* 🎨 Solid page background for the sticky parts, so cards don't shine through.
           CSS can't read the theme color, so every box from .stApp (which has it) down
           to the sticky parts INHERITS it: always the right color, light or dark,
           even right after switching themes (Python's st.context.theme can lag behind). */
        .stApp *:has(.stTabs [role="tablist"]), .stApp *:has([class*="st-key-tab_head"]),
        .stTabs [role="tablist"], [class*="st-key-tab_head"] {{
            background-color: inherit;
        }}
        .stTabs [data-testid="stTab"] {{
            padding: 0.6rem 1.2rem;
            border: 1px solid rgba(128, 128, 128, 0.35);
            border-bottom: none;
            border-radius: 0.75rem 0.75rem 0 0;
        }}
        .stTabs [data-testid="stTab"] p {{ font-size: 1.1rem; font-weight: 600; }}
        /* 🟧 Active tab + selected filter pills: SOLID accent + white text, exactly
           like the primary "Analyse" button (Streamlit's default is a dim, see-through
           tint that looks muddy brown on a dark background) */
        .stTabs [data-testid="stTab"][aria-selected="true"],
        [data-testid="stBaseButton-pillsActive"] {{
            background: {accent};
            border-color: {accent};
        }}
        .stTabs [data-testid="stTab"][aria-selected="true"] *,
        [data-testid="stBaseButton-pillsActive"] * {{ color: #fff; }}
        /* 🏷️ Seniority / company chips: Streamlit sets a small inline size, so !important */
        .st-key-role_tags .stMarkdownBadge {{
            font-size: 1.15rem !important;
            padding: 0.3rem 0.8rem !important;
        }}
        /* 📝 Job description card: accent border + a very faint accent tint (hex + "0a" = ~4% alpha),
           so the one place the user has to act stands out from the result cards */
        .st-key-jd_box {{
            border: 2px solid {accent} !important;
            background: {accent}0a;
        }}
        /* 🔍 Analyse button: the main action, so a bit bigger + bold */
        .st-key-analyse_btn button {{ padding: 0.6rem 1.6rem; }}
        .st-key-analyse_btn button p {{ font-size: 1.15rem; font-weight: 700; }}
        /* icon grows with the text (Streamlit gives it its own fixed size) */
        .st-key-analyse_btn [data-testid="stIconMaterial"] {{ font-size: 1.4rem; font-weight: 700; }}
    </style>"""


def render_analysis(analysis: JobAnalysis) -> None:
    """Show a JobAnalysis as a readable page instead of raw JSON."""
    role = analysis.role

    # 🏷️ Role overview: title + tags, readable summary, then the key numbers
    with st.container(border=True):
        st.header(role.title, anchor=False)
        # Each chip gets a small, light label above it ("Seniority" / "Company")
        tags = [("Seniority", f":blue-badge[:material/military_tech: {role.seniority.title()}]")
                if role.seniority else None,
                ("Company", f":gray-badge[:material/apartment: {role.company}]")
                if role.company else None]
        if tags := [t for t in tags if t]:
            # key -> CSS class for the bigger chips
            with st.container(horizontal=True, gap="large", key="role_tags"):
                for label, chip in tags:
                    with st.container(gap=None, width="content"):
                        st.caption(label)
                        st.markdown(chip)
        st.markdown(role.summary)
        # 📊 3 equal columns + one delta line each, so the cards share width AND height
        hard = sum(t.difficulty == "hard" for t in analysis.topics)
        daily = sum(t.frequency == "daily" for t in analysis.tasks)
        must_haves = sum(s.priority == "must-have" for s in analysis.skills)
        stats = [
            (":material/psychology: Skills", len(analysis.skills), f"{must_haves} must-have"),
            (":material/school: Topics to prepare", len(analysis.topics), f"{hard} hard"),
            (":material/checklist: Tasks", len(analysis.tasks), f"{daily} daily"),
        ]
        for col, (label, value, delta) in zip(st.columns(3), stats):
            col.metric(label, value, delta=delta, delta_color="off", delta_arrow="off",
                       border=True, height="stretch")

    tab_skills, tab_topics, tab_tasks, tab_json = st.tabs(
        [":material/psychology: Skills", ":material/school: Topics",
         ":material/checklist: Tasks", ":material/data_object: Raw JSON"]
    )

    # 🧠 Skills: one sorted card list (must-have first), filterable by category
    with tab_skills:
        skills = sorted(analysis.skills, key=lambda s: (
            PRIORITY_ORDER.index(s.priority), CATEGORY_ORDER.index(s.category)))
        counts = " · ".join(
            f"{PRIORITY_LABEL[p]} {n}" for p in PRIORITY_ORDER
            if (n := sum(s.priority == p for s in skills))
        )
        # 📌 key -> sticky tab header (CSS .st-key-tab_head_*)
        with st.container(key="tab_head_skills"):
            st.markdown(f"**{len(skills)} skills asked for** {counts}")
            # 🔎 Filter: only offer categories that actually appear in this JD
            present = [c for c in CATEGORY_ORDER if any(s.category == c for s in skills)]
            st.caption(":material/filter_list: Show skills by category (click to hide or show)")
            picked = st.pills(
                "Filter by category", present, selection_mode="multi", default=present,
                format_func=lambda c: CATEGORY_PILL[c], label_visibility="collapsed",
            )
        shown = [s for s in skills if s.category in picked]
        if not shown:
            st.caption("No skills to show. Pick a category above.")
        for skill in shown:
            # Chips always UNDER the name (like Topics + Tasks): a side-by-side row
            # wrapped on long names, so the chips jumped between right and below.
            with st.container(border=True, gap="small"):
                st.markdown(f"**{skill.name}**")
                st.markdown(f"{PRIORITY_LABEL[skill.priority]} {CATEGORY_LABEL[skill.category]}")
                # normal text size (st.caption was too small to read)
                st.markdown(f":gray[:material/format_quote: *{skill.evidence}*]")

    # 📚 Topics: responsive card grid, hardest first
    with tab_topics:
        topics = sorted(analysis.topics, key=lambda t: DIFFICULTY_ORDER.index(t.difficulty))
        counts = " · ".join(
            f"{DIFFICULTY_LABEL[d]} {n}" for d in DIFFICULTY_ORDER
            if (n := sum(t.difficulty == d for t in topics))
        )
        with st.container(key="tab_head_topics"):  # 📌 sticky tab header
            st.markdown(f"**{len(topics)} topics to prepare** {counts}")
        # 📐 Responsive grid via CSS: a card is at least 460px wide, so the grid
        # drops to 1 column when there's no room for 2 (e.g. half-screen window).
        # (st.columns only stacks below 640px and would break the hard->easy order.)
        st.html("""<style>
            .st-key-topic_grid {
                display: grid;
                grid-template-columns: repeat(auto-fill, minmax(min(100%, 460px), 1fr));
            }
        </style>""")
        with st.container(key="topic_grid"):
            for topic in topics:
                with st.container(border=True):
                    st.markdown(f"#### {topic.name}")
                    st.markdown(DIFFICULTY_LABEL[topic.difficulty])
                    st.markdown(f":material/lightbulb: **Why it matters:** {topic.why}")
                    # 💬 separate inner box, so the questions stand out from the explanation
                    with st.container(border=True):
                        st.markdown(":blue[:material/record_voice_over: **Possible interview questions**]")
                        st.markdown("\n".join(f"{n}. {q}" for n, q in enumerate(topic.example_questions, 1)))

    # 📋 Tasks: one-column card list, most frequent first
    with tab_tasks:
        tasks = sorted(analysis.tasks, key=lambda t: FREQUENCY_ORDER.index(t.frequency))
        counts = " · ".join(
            f"{FREQUENCY_LABEL[f]} {n}" for f in FREQUENCY_ORDER
            if (n := sum(t.frequency == f for t in tasks))
        )
        with st.container(key="tab_head_tasks"):  # 📌 sticky tab header
            st.markdown(f"**{len(tasks)} tasks in this role** {counts}")
        if not tasks:
            st.caption("No tasks found in the job description.")
        for task in tasks:
            # Tag always UNDER the text (bottom left): a side-by-side row wrapped
            # on long tasks, so the tag jumped between right and bottom.
            with st.container(border=True, gap="small"):
                st.markdown(f":material/task_alt: {task.task}")
                st.markdown(FREQUENCY_LABEL[task.frequency])

    # 🧩 Raw JSON for debugging / prompt comparison
    with tab_json:
        st.json(analysis.model_dump())


st.set_page_config(page_title="Interview Preparation", page_icon="🎯", layout="wide")
st.html(page_css())  # once for the whole page: the JD card needs it before any result exists
st.title("🎯 Interview Preparation")
# Same icons as the result tabs, so the intro maps 1:1 to what the user sees later
st.markdown(
    "📋 Paste a job description and an AI model turns it into your **interview prep plan**, "
    "starting with a short role summary.  \n"
    ":material/psychology: **Skills:** technical, tool and soft skills the ad asks for "
    "(must-have or nice-to-have, each backed by a quote)  \n"
    ":material/checklist: **Tasks:** the duties of the job and how often you'd do them  \n"
    ":material/school: **Topics:** derived from skills and tasks, what an interviewer will likely probe, "
    "ranked by difficulty, with example questions to practise"
)


# =======
# 📜 Run history (developer mode): replay a logged run instead of reading the JSONL
# =======

def run_time(run: dict) -> str:
    """Log timestamps are UTC: show them in local time."""
    return datetime.fromisoformat(run["timestamp"]).astimezone().strftime("%d.%m. %H:%M")


def run_label(run: dict) -> str:
    """One line per run for the picker: when · status · model · prompt."""
    when = run_time(run)
    status = "✅" if run["status"] == "success" else "❌"
    return f"{when} {status} {run['model']} · {run['prompt_version']}"


def show_result(analysis: JobAnalysis | None, usage: CompletionUsage | None, *,
                provider: str, model: str, prompt: str, error: str | None = None,
                run: dict | None = None) -> None:
    """Put a result (fresh or from the log) into session_state, so it survives reruns."""
    st.session_state["result"] = {
        "analysis": analysis, "usage": usage, "error": error,
        "model": f"{provider}/{model}", "prompt": prompt, "run": run,
    }


def load_run(run: dict) -> None:
    """Button callback: restore a logged run (incl. its JD in the text area)."""
    st.session_state["jd"] = run["input"]["jd_text"]  # allowed in a callback: runs before the widget
    show_result(
        # the prompt's own schema, so v6 refusals (role = null) load too
        output_model_for(run["prompt_version"]).model_validate(run["output"]) if run["output"] else None,
        CompletionUsage.model_validate(run["usage"]) if run.get("usage") else None,
        provider=run["provider"], model=run["model"], prompt=run["prompt_version"],
        error=run.get("error"), run=run,
    )


# =======
# 🎛️ Settings: developer sidebar, or fixed defaults for normal users
# =======

provider, model = DEFAULT_PROVIDER, PROVIDERS[DEFAULT_PROVIDER]["default_model"]
prompt_name, temperature = DEFAULT_PROMPT, DEFAULT_TEMPERATURE

if DEVELOPER_MODE:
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
        prompt_name = st.selectbox("System prompt", list(SYSTEM_PROMPTS),
                                   index=list(SYSTEM_PROMPTS).index(DEFAULT_PROMPT))
        temperature = st.slider("Temperature", 0.0, 1.0, DEFAULT_TEMPERATURE, step=0.1)

        st.divider()
        st.header("Run history")
        runs = load_runs()[::-1]  # newest first
        if not runs:
            st.caption("No logged runs yet.")
        else:
            only_ok = st.toggle("Only successful runs")
            shown = [r for r in runs if r["status"] == "success"] if only_ok else runs
            run = st.selectbox(f"Logged runs ({len(shown)})", shown, format_func=run_label)
            st.button("Load run", icon=":material/history:", on_click=load_run, args=(run,),
                      disabled=run is None, width="stretch")

# 📝 Input card: heading + text area + button in one highlighted box (key -> CSS class .st-key-jd_box)
with st.container(border=True, key="jd_box"):
    st.subheader(":material/description: Job description", anchor=False)
    st.caption("Paste your job description here.")  # small + light gray: a hint, not a heading
    # label hidden: the subheader above already says what goes here (label stays for screen readers)
    jd = st.text_area("Job description", key="jd", height=250, label_visibility="collapsed",
                      placeholder="Paste the full job posting here: role, requirements, responsibilities…")
    # session_state keeps the result across reruns (e.g. when you touch the sidebar),
    # so you don't pay for a new API call every time.
    analyse = st.button("Analyse", type="primary", icon=":material/search:", disabled=not jd.strip(),
                        key="analyse_btn")  # key -> CSS class .st-key-analyse_btn

if analyse:
    with st.spinner("Analysing…"):
        log = {"provider": provider, "model": model,
               "prompt_version": prompt_name, "temperature": temperature}
        meta = {"provider": provider, "model": model, "prompt": prompt_name}
        try:
            analysis, usage = analyse_jd(
                jd, SYSTEM_PROMPTS[prompt_name],
                model=model, temperature=temperature, provider=provider,
                output_model=output_model_for(prompt_name),
                delimit=prompt_name in DELIMITED_PROMPTS,  # 🛡️ v6: JD inside <job_description> tags
            )
            record_run(jd, analysis, usage=usage, **log)  # 📝 feeds the eval dataset
            show_result(analysis, usage, **meta)
        except AnalysisError as e:  # show API / parsing problems on the page
            record_run(jd, None, error=str(e), **log)
            show_result(None, None, error=str(e), **meta)

if result := st.session_state.get("result"):
    if run := result["run"]:
        st.info(f"Viewing logged run `{run['run_id'][:8]}` from {run_time(run)} · "
                f"temperature {run['temperature']}", icon=":material/history:")
    if DEVELOPER_MODE:  # model / prompt / tokens are dev info, not for normal users
        parts = [f"Model: {result['model']}", f"Prompt: {result['prompt']}"]
        if usage := result["usage"]:
            parts.append(f"Tokens: {usage.prompt_tokens} in · {usage.completion_tokens} out")
            if (cost := getattr(usage, "cost", None)) is not None:  # OpenRouter only, LM Studio has none
                parts.append(f"Cost: ${cost:.4f}")
        st.caption(" · ".join(parts))
    if result["error"]:
        st.error(result["error"], title="Analysis failed")
    if (analysis := result["analysis"]) and getattr(analysis, "refusal", None):
        # 🛡️ v6 declined (off-topic / injection): show its polite message, no empty analysis
        st.info(analysis.refusal, icon=":material/info:")
    elif analysis and analysis.role:
        render_analysis(analysis)
    elif analysis:  # no role and no refusal: nothing useful to show
        st.warning("The model returned no analysis. Please try again with a full job description.")
