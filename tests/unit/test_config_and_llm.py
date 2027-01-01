"""Unit tests for Phase 1 configuration, TensorZero TOML, and LLM client wiring."""

import tomllib
from pathlib import Path
from typing import get_args

from capital_compass.config import Settings
from capital_compass.llm import TensorZeroFunction, check_tensorzero_health, get_llm

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_settings_builds_tensorzero_openai_url() -> None:
    cfg = Settings(tensorzero_base_url="http://localhost:3000/")
    assert cfg.tensorzero_openai_base_url == "http://localhost:3000/openai/v1"


def test_settings_normalizes_sqlalchemy_database_url_for_psycopg() -> None:
    cfg = Settings(database_url="postgresql+psycopg://user:pass@localhost:5432/db")
    assert cfg.psycopg_database_url == "postgresql://user:pass@localhost:5432/db"
    plain = Settings(database_url="postgresql://user:pass@localhost:5432/db")
    assert plain.psycopg_database_url == "postgresql://user:pass@localhost:5432/db"


def test_get_llm_targets_tensorzero_function() -> None:
    cfg = Settings(tensorzero_base_url="http://localhost:3000")
    llm = get_llm("planner", session_id="run-123", settings=cfg)

    assert llm.model_name == "tensorzero::function_name::planner"
    assert llm.openai_api_base == "http://localhost:3000/openai/v1"
    assert llm.extra_body == {
        "tensorzero::extra_headers": [
            {
                "variant_name": "default",
                "name": "x-opencode-session",
                "value": "ses_run-123",
            }
        ]
    }


def test_tensorzero_toml_is_valid_and_matches_functions() -> None:
    toml_path = PROJECT_ROOT / "config" / "tensorzero.toml"
    assert toml_path.exists(), "config/tensorzero.toml is missing"

    data = tomllib.loads(toml_path.read_text(encoding="utf-8"))

    # Both logical tiers must exist and route to opencode_go initially
    assert "fast_model" in data["models"]
    assert "strong_model" in data["models"]
    assert data["models"]["fast_model"]["routing"] == ["opencode_go"]
    assert data["models"]["strong_model"]["routing"] == ["opencode_go"]

    # Every Python TensorZeroFunction literal must be defined in tensorzero.toml
    configured_functions = set(data["functions"].keys())
    expected_functions = set(get_args(TensorZeroFunction))
    assert expected_functions.issubset(configured_functions)


async def test_check_tensorzero_health_returns_false_when_unreachable() -> None:
    cfg = Settings(tensorzero_base_url="http://127.0.0.1:1")
    assert await check_tensorzero_health(settings=cfg, timeout=0.2) is False
