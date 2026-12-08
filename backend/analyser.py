"""Stage 1: the LLM call that turns a job description into a JobAnalysis."""

import os
from functools import lru_cache

import dotenv
from openai import OpenAI
from openai.types import CompletionUsage
from openai.types.chat import ChatCompletionMessageParam

from backend.models import JobAnalysis

_ = dotenv.load_dotenv(dotenv.find_dotenv())

DEFAULT_MODEL = "openai/gpt-6-luna"
DEFAULT_TEMPERATURE = 0.2


class AnalysisError(Exception):
    """The model call failed or returned no usable structured output."""


@lru_cache(maxsize=1)
def get_client() -> OpenAI:
    """Create the OpenRouter client once (lru_cache = plain-Python version of st.cache_resource)."""
    return OpenAI(
        api_key=os.environ.get("OPENROUTER_API_KEY"),
        base_url="https://openrouter.ai/api/v1",
    )


def analyse_jd(
    jd_text: str,
    system_prompt: str,
    model: str = DEFAULT_MODEL,
    temperature: float = DEFAULT_TEMPERATURE,
) -> tuple[JobAnalysis, CompletionUsage | None]:
    """Send the JD to the LLM and get a validated JobAnalysis back.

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
        response = get_client().chat.completions.parse(
            model=model,
            messages=messages,
            temperature=temperature,
            response_format=JobAnalysis,
        )
    except Exception as e:  # network, auth, invalid JSON, ...
        raise AnalysisError(f"Model call failed ({model}): {e}") from e

    message = response.choices[0].message
    if message.parsed is None:  # e.g. the model refused
        raise AnalysisError(f"No structured output. Refusal: {message.refusal}")
    return message.parsed, response.usage
