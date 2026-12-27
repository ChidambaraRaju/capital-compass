"""Live Phase 1 smoke tests against the running TensorZero Gateway + OpenCode Go.

Run after starting Docker (`docker compose up -d`) and adding `OPENCODE_GO_API_KEY` to `.env`:
    uv run pytest -m live tests/integration/test_phase1_smoke.py
"""

import pytest
from pydantic import BaseModel, Field

from capital_compass.llm import check_tensorzero_health, get_llm


class SmokeTestResponse(BaseModel):
    ticker: str = Field(description="Uppercase stock ticker symbol")
    company_name: str = Field(description="Company name for the ticker")


@pytest.mark.live
async def test_tensorzero_health_endpoint() -> None:
    is_healthy = await check_tensorzero_health()
    assert is_healthy is True


@pytest.mark.live
async def test_tensorzero_structured_output_smoke() -> None:
    llm = get_llm("planner").with_structured_output(SmokeTestResponse)
    result = await llm.ainvoke("Identify the company for ticker NVDA.")

    assert isinstance(result, SmokeTestResponse)
    assert result.ticker.upper() == "NVDA"
    assert "nvidia" in result.company_name.lower()
