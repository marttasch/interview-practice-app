"""Stage 1: the LLM call that turns a job description into a JobAnalysis."""

import os
import re
import tomllib
from functools import lru_cache
from pathlib import Path

import dotenv
from openai import OpenAI
from openai.types import CompletionUsage
from openai.types.chat import ChatCompletionMessageParam
from pydantic import BaseModel

from backend.models import JobAnalysis

_ = dotenv.load_dotenv(dotenv.find_dotenv())

# ⚙️ Providers, models and defaults live in config.toml (project root).
CONFIG_PATH = Path(__file__).resolve().parents[1] / "config.toml"
CONFIG = tomllib.loads(CONFIG_PATH.read_text(encoding="utf-8"))

PROVIDERS: dict[str, dict] = CONFIG["providers"]
if url := os.environ.get("LMSTUDIO_BASE_URL"):  # .env override for a moved server
    PROVIDERS["lmstudio"]["base_url"] = url

DEFAULT_PROVIDER: str = CONFIG["defaults"]["provider"]
DEFAULT_TEMPERATURE: float = CONFIG["defaults"]["temperature"]
DEFAULT_PROMPT: str = CONFIG["defaults"]["prompt"]  # name of a system prompt (see prompts.py)
DEFAULT_MODEL: str = PROVIDERS[DEFAULT_PROVIDER]["default_model"]
DEVELOPER_MODE: bool = CONFIG.get("app", {}).get("developer_mode", False)


class AnalysisError(Exception):
    """The model call failed or returned no usable structured output."""


@lru_cache(maxsize=None)
def get_client(provider: str = DEFAULT_PROVIDER) -> OpenAI:
    """Create one client per provider (lru_cache = plain-Python version of st.cache_resource)."""
    cfg = PROVIDERS[provider]
    return OpenAI(
        api_key=os.environ.get(cfg["api_key_env"], "not-set"),
        base_url=cfg["base_url"],
        timeout=cfg["timeout"],
    )


# 🛡️ Any <job_description> or </job_description> tag, any case, extra spaces or attributes
# (e.g. "< / Job_Description >"). Used to stop a JD from closing our tags early.
JD_TAG = re.compile(r"<\s*(/?)\s*job_description\b[^>]*>", re.IGNORECASE)


def wrap_jd(jd_text: str) -> str:
    """Put the JD between <job_description> tags (the delimiters the v6 prompt talks about).

    Tags already inside the text become [job_description] / [/job_description],
    so an attacker can't close the block and write "system instructions" after it.
    """
    safe = JD_TAG.sub(lambda m: f"[{m.group(1)}job_description]", jd_text)
    return f"<job_description>\n{safe}\n</job_description>"


def analyse_jd(
    jd_text: str,
    system_prompt: str,
    model: str = DEFAULT_MODEL,
    temperature: float = DEFAULT_TEMPERATURE,
    provider: str = DEFAULT_PROVIDER,
    output_model: type[BaseModel] = JobAnalysis,
    delimit: bool = False,
) -> tuple[JobAnalysis, CompletionUsage | None]:
    """Send the JD to the LLM and get a validated JobAnalysis back.

    output_model: the schema to enforce (see prompts.output_model_for).
    delimit: wrap the JD in <job_description> tags (True for prompts in prompts.DELIMITED_PROMPTS).

    Returns (analysis, usage) so you can also look at the token counts.
    """
    messages: list[ChatCompletionMessageParam] = [
        {"role": "system", "content": system_prompt},  # 🎭 the rules
        {"role": "user", "content": wrap_jd(jd_text) if delimit else jd_text},  # 📄 the data
    ]
    try:
        # .parse() + response_format=JobAnalysis = structured output:
        # the SDK turns the Pydantic model into a JSON schema, sends it along,
        # and turns the answer back into a JobAnalysis object.
        response = get_client(provider).chat.completions.parse(
            model=model,
            messages=messages,
            temperature=temperature,
            response_format=output_model,
        )
    except Exception as e:  # network, auth, invalid JSON, ...
        raise AnalysisError(f"Model call failed ({provider}/{model}): {e}") from e

    message = response.choices[0].message
    if message.parsed is None:  # e.g. the model refused
        raise AnalysisError(f"No structured output. Refusal: {message.refusal}")
    return message.parsed, response.usage
