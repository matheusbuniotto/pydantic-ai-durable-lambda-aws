from __future__ import annotations

import os
import pathlib

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
BUNDLES_ROOT = REPO_ROOT / "bundles"


@pytest.fixture(autouse=True)
def _lab_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PYDANTIC_AI_NO_BANNER", "1")
    monkeypatch.setenv("BUNDLE_ROOT", str(BUNDLES_ROOT))


@pytest.fixture
def bundles_root() -> pathlib.Path:
    return BUNDLES_ROOT


@pytest.fixture
def fake_databricks():
    from tests.support.fake_databricks import FakeDatabricks

    fd = FakeDatabricks()
    yield fd
    fd.close()


@pytest.fixture
def databricks_env(fake_databricks, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABRICKS_HOST", fake_databricks.url)
    monkeypatch.setenv("DATABRICKS_ALLOW_HTTP", "1")
    monkeypatch.setenv("DATABRICKS_WAREHOUSE_ID", "wh123")
    monkeypatch.setenv("DATABRICKS_TOKEN", "pat-fake-secret")
    monkeypatch.setenv("DATABRICKS_SSM_PREFIX", "/agent-paths/databricks")


@pytest.fixture
def clear_agent_registry():
    from agent.handlers import lambda_handler as handler_mod

    handler_mod._REGISTRY._cache.clear()
    yield
    handler_mod._REGISTRY._cache.clear()