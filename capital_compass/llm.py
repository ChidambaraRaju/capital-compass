"""Thin LLM factory pointing LangChain at the TensorZero OpenAI-compatible gateway."""

from typing import Literal
from uuid import uuid4

import httpx
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

from capital_compass.config import Settings, get_settings

TensorZeroFunction = Literal[
    "planner",
    "research_analyst",
    "debate_advocate",
    "fact_checker_judge",
    "senior_synthesizer",
]


def get_llm(
    function_name: TensorZeroFunction,
    *,
    session_id: str | None = None,
    temperature: float | None = None,
    settings: Settings | None = None,
) -> ChatOpenAI:
    """Return a ChatOpenAI client routed through TensorZero for a specific agent role.

    TensorZero handles provider credentials, model routing, and fallbacks via
    `config/tensorzero.toml`. We attach a per-run `x-opencode-session` header via
    `tensorzero::extra_headers` (required by OpenCode Go for prompt caching and
    session routing; ignored if routing is later switched to Gemini).
    """
    cfg = settings or get_settings()
    resolved_session = session_id or uuid4().hex
    if not resolved_session.startswith("ses_"):
        resolved_session = f"ses_{resolved_session}"

    kwargs: dict = {
        "model": f"tensorzero::function_name::{function_name}",
        "base_url": cfg.tensorzero_openai_base_url,
        "api_key": SecretStr("tensorzero-managed"),
        "extra_body": {
            "tensorzero::extra_headers": [
                {
                    "variant_name": "default",
                    "name": "x-opencode-session",
                    "value": resolved_session,
                }
            ]
        },
    }
    if temperature is not None:
        kwargs["temperature"] = temperature
    return ChatOpenAI(**kwargs)


async def check_tensorzero_health(
    *,
    settings: Settings | None = None,
    timeout: float = 5.0,
) -> bool:
    """Return True if the TensorZero Gateway `/health` endpoint responds with HTTP 200."""
    cfg = settings or get_settings()
    url = f"{cfg.tensorzero_base_url.rstrip('/')}/health"
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.get(url)
            return response.status_code == 200
    except httpx.HTTPError:
        return False
