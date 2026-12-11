"""Stage 1: the LLM call that turns a job description into a JobAnalysis."""

import os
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


def analyse_jd(
    jd_text: str,
    system_prompt: str,
    model: str = DEFAULT_MODEL,
    temperature: float = DEFAULT_TEMPERATURE,
    provider: str = DEFAULT_PROVIDER,
    output_model: type[BaseModel] = JobAnalysis,
) -> tuple[JobAnalysis, CompletionUsage | None]:
    """Send the JD to the LLM and get a validated JobAnalysis back.

    output_model: the schema to enforce (see prompts.output_model_for).

    Returns (analysis, usage) so you can also look at the token counts.
    """
    messages: list[ChatCompletionMessageParam] = [
        {"role": "system", "content": system_prompt},  # 🎭 the rules
        {"role": "user", "content": jd_text},          # 📄 the data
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
