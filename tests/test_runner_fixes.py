"""Permissões, SQL limit, cache de bundle, timeout efetivo."""
from __future__ import annotations

import asyncio
import os
import pathlib
from unittest.mock import patch

import pytest
from pydantic_ai_harness.guardrails import ToolCallInfo

import agent.bundle as bundle_mod
from agent.bundle import load_bundle
from agent.context import bind_session, session
from agent.handlers import lambda_handler as handler_mod
from agent.permissions import (
    MEMORY_MUTATION_TOOLS,
    RUNTIME_CAPABILITY_TOOLS,
    ToolPolicy,
    evaluate_tool_call,
    is_tool_allowed,
)
from agent.runtime.runner import effective_run_timeout_s


def test_prepare_tools_exposes_memory_and_skills() -> None:
    policy = ToolPolicy(bundle_tools=frozenset({"run_sql_readonly"}))
    for name in ("read_memory", "read_skill_file", "load_capability"):
        assert is_tool_allowed(policy, name)
    assert not is_tool_allowed(policy, "write_memory")
    assert "delete_memory" in MEMORY_MUTATION_TOOLS
    assert "read_skill_file" in RUNTIME_CAPABILITY_TOOLS
    assert not is_tool_allowed(policy, "evil_tool")


def test_sql_call_limit_guardrail() -> None:
    policy = ToolPolicy(bundle_tools=frozenset({"run_sql_readonly"}), max_sql_calls=1)
    bind_session(event={}, agent_name="x", execution_name="e", tool_env={})
    session().sql_calls = 1
    call = ToolCallInfo(name="run_sql_readonly", args={}, tool_call_id="c1")
    result = asyncio.run(evaluate_tool_call(policy, call))
    assert result.action == "block"


def test_bundle_cached_per_container(bundles_root: pathlib.Path) -> None:
    handler_mod._REGISTRY._cache.clear()
    calls: list[str] = []

    def fake_sync(bucket: str, prefix: str, agent: str) -> pathlib.Path:
        calls.append(agent)
        dest = pathlib.Path("/tmp/bundle") / agent
        dest.mkdir(parents=True, exist_ok=True)
        src = bundles_root / agent
        for p in src.rglob("*"):
            if p.is_file() and not p.is_symlink():
                rel = p.relative_to(src)
                target = dest / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(p.read_bytes())
        return dest

    with patch.object(bundle_mod, "sync_agent_from_s3", side_effect=fake_sync):
        os.environ["BUNDLE_BUCKET"] = "fake-bucket"
        try:
            handler_mod._REGISTRY.resolve("demo-analyst")
            handler_mod._REGISTRY.resolve("demo-analyst")
            assert calls == ["demo-analyst"]
        finally:
            os.environ.pop("BUNDLE_BUCKET", None)
            handler_mod._REGISTRY._cache.clear()


def test_block_disallowed_tool() -> None:
    policy = ToolPolicy(bundle_tools=frozenset({"get_time"}))
    bind_session(event={}, agent_name="demo", execution_name="e", tool_env={})
    call = ToolCallInfo(name="run_sql_readonly", args={}, tool_call_id="c1")
    result = asyncio.run(evaluate_tool_call(policy, call))
    assert result.action == "block"


def test_effective_run_timeout_uses_lambda_remaining(bundles_root: pathlib.Path) -> None:
    b = load_bundle(bundles_root / "databricks-analyst")
    assert effective_run_timeout_s(b, remaining_time_in_millis=120_000) == 105.0
    assert effective_run_timeout_s(b, remaining_time_in_millis=30_000) == 15.0
    assert effective_run_timeout_s(b, remaining_time_in_millis=None) == 900.0