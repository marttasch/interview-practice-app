import streamlit as st
import os
import dotenv
from openai import OpenAI
from openai.types import CompletionUsage
from openai.types.chat import ChatCompletionMessageParam
from typing import Literal  # CHANGED: needed for fixed values in the models below
from pydantic import BaseModel

from prompts import SYSTEM_PROMPTS  # NEW: system prompts live in prompts.py

_ = dotenv.load_dotenv(dotenv.find_dotenv())


# NEW: @st.cache_resource creates the client ONCE instead of on every rerun
# (Streamlit reruns the whole script on every click)
@st.cache_resource
def get_client() -> OpenAI:
    return OpenAI(
        api_key=os.environ.get("OPENROUTER_API_KEY"),
        base_url="https://openrouter.ai/api/v1",
    )


client = get_client()


def get_completion(prompt, model="openai/gpt-6-luna"):
    messages: list[ChatCompletionMessageParam] = [{"role": "user", "content": prompt}]
    response = client.chat.completions.create(
        model=model,
        messages=messages,
        temperature=0, # this is the degree of randomness of the model's output
    )
    return response.choices[0].message.content


# =======

class Role(BaseModel):
    title: str
    seniority: Literal["intern", "junior", "mid", "senior", "lead"] | None
    company: str | None
    summary: str

class Skill(BaseModel):
    name: str
    category: Literal["technical", "tool", "soft"]
    priority: Literal["must-have", "nice-to-have"]
    evidence: str

class Topic(BaseModel):
    name: str
    difficulty: Literal["easy", "medium", "hard"]
    why: str
    example_questions: list[str]

class Task(BaseModel):
    task: str
    frequency: Literal["daily", "weekly", "monthly"]

class JobAnalysis(BaseModel):
    role: Role
    skills: list[Skill]
    topics: list[Topic]
    tasks: list[Task]


# =======
# API call
# =======

DEFAULT_MODEL = "openai/gpt-6-luna"


def analyse_jd(jd_text: str, system_prompt: str, model: str = DEFAULT_MODEL,
               temperature: float = 0.2) -> tuple[JobAnalysis, CompletionUsage | None]:
    """Send the JD to the LLM and get a validated JobAnalysis back.

    Returns (analysis, usage) so you can also look at the token counts.
    """
    messages: list[ChatCompletionMessageParam] = [
        {"role": "system", "content": system_prompt},  # 🎭 the rules
        {"role": "user", "content": jd_text},          # 📄 the data
    ]
    # .parse() + response_format=JobAnalysis = structured output:
    # the SDK turns the Pydantic model into a JSON schema, sends it along,
    # and turns the answer back into a JobAnalysis object.
    response = client.chat.completions.parse(
        model=model,
        messages=messages,
        temperature=temperature,
        response_format=JobAnalysis,
    )
    message = response.choices[0].message
    if message.parsed is None:  # e.g. the model refused or returned invalid JSON
        raise ValueError(f"No structured output. Refusal: {message.refusal}")
    return message.parsed, response.usage


# =======
# Minimal UI (just enough to test prompts)
# =======

st.set_page_config(page_title="Interview prep · JD analyser", page_icon="🎯")
st.title("🎯 Interview prep")

with st.sidebar:
    st.header("Developer settings")
    prompt_name = st.selectbox("System prompt", list(SYSTEM_PROMPTS))
    temperature = st.slider("Temperature", 0.0, 1.0, 0.2, step=0.1)

jd = st.text_area("Job description", height=250, placeholder="Paste the job posting here…")

if st.button("Analyse", type="primary", disabled=not jd.strip()):
    with st.spinner("Analysing…"):
        analysis, usage = analyse_jd(jd, SYSTEM_PROMPTS[prompt_name], temperature=temperature)
    if usage:
        st.caption(f"Tokens: {usage.prompt_tokens} in · {usage.completion_tokens} out")
    st.json(analysis.model_dump())
