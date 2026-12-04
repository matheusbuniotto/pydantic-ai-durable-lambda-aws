"""Handler durável local (emulador oficial), sem AWS."""
from __future__ import annotations

import pytest
from aws_durable_execution_sdk_python_testing import DurableFunctionTestRunner

from agent.handlers import lambda_handler as handler_mod


@pytest.fixture
def local_runner(clear_agent_registry, databricks_env):
    with DurableFunctionTestRunner(handler=handler_mod.handler) as runner:
        yield runner


def _run(local_runner, event, *, expect_status="SUCCEEDED", expect_in=None):
    res = local_runner.run(input=event, execution_timeout=60)
    assert str(res.status).endswith(expect_status)
    if expect_in is not None:
        assert expect_in in str(res.result)
    return res


def test_demo_analyst_get_time(local_runner) -> None:
    _run(local_runner, {"agent": "demo-analyst", "prompt": "Que horas são?"}, expect_in="get_time")


def test_databricks_sql_from_event(local_runner, fake_databricks) -> None:
    n = len(fake_databricks.statements)
    _run(
        local_runner,
        {"agent": "databricks-analyst", "sql": "SELECT current_date() AS hoje", "limit": 5},
        expect_in="RESUMO",
    )
    assert len(fake_databricks.statements) - n == 1
    assert "LIMIT 5" in fake_databricks.statements[-1]["statement"]


def test_databricks_default_sql(local_runner) -> None:
    _run(local_runner, {"agent": "databricks-analyst"}, expect_in="RESUMO")


def test_databricks_drop_rejected(local_runner, fake_databricks) -> None:
    n = len(fake_databricks.statements)
    _run(
        local_runner,
        {"agent": "databricks-analyst", "sql": "DROP TABLE x"},
        expect_in="REJECTED",
    )
    assert len(fake_databricks.statements) == n


def test_agent_not_allowed(local_runner) -> None:
    _run(local_runner, {"agent": "../../etc"}, expect_status="FAILED")