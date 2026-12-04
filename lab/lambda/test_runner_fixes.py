"""Testes dos fixes de revisão: permissões, SQL limit, cache de bundle."""
from __future__ import annotations

import asyncio
import pathlib
import sys
from unittest.mock import patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from pydantic_ai_harness.guardrails import GuardrailResult, ToolCallInfo

from agentpaths import bundle as bundle_mod
from agentpaths.context import bind_session, session
from agentpaths.permissions import (
    MEMORY_MUTATION_TOOLS,
    RUNTIME_CAPABILITY_TOOLS,
    ToolPolicy,
    evaluate_tool_call,
    is_tool_allowed,
)
import handler

from agentpaths.bundle import load_bundle
from agentpaths.runner import effective_run_timeout_s

ROOT = pathlib.Path(__file__).resolve().parent.parent / "bundle"
ok = fail = 0


def check(name: str, cond: bool) -> None:
    global ok, fail
    ok += bool(cond)
    fail += int(not cond)
    print(("PASS " if cond else "FAIL ") + name)


def test_prepare_tools_exposes_memory_and_skills() -> None:
    policy = ToolPolicy(bundle_tools=frozenset({"run_sql_readonly"}))
    for name in ("read_memory", "read_skill_file", "load_capability"):
        check(f"{name} permitido", is_tool_allowed(policy, name))
    check("write_memory bloqueado", not is_tool_allowed(policy, "write_memory"))
    check("delete_memory bloqueado", "delete_memory" in MEMORY_MUTATION_TOOLS)
    check("read_skill em RUNTIME_CAPABILITY_TOOLS", "read_skill_file" in RUNTIME_CAPABILITY_TOOLS)
    check("evil_tool bloqueado", not is_tool_allowed(policy, "evil_tool"))


def test_sql_call_limit_guardrail() -> None:
    policy = ToolPolicy(bundle_tools=frozenset({"run_sql_readonly"}), max_sql_calls=1)
    bind_session(event={}, agent_name="x", execution_name="e", tool_env={})
    session().sql_calls = 1
    call = ToolCallInfo(name="run_sql_readonly", args={}, tool_call_id="c1")
    result = asyncio.run(evaluate_tool_call(policy, call))
    check("bloqueia SQL acima do limite", result.action == "block")


def test_bundle_cached_per_container() -> None:
    handler._REGISTRY._cache.clear()
    calls: list[str] = []

    def fake_sync(bucket: str, prefix: str, agent: str) -> pathlib.Path:
        calls.append(agent)
        dest = pathlib.Path("/tmp/bundle") / agent
        dest.mkdir(parents=True, exist_ok=True)
        src = ROOT / agent
        for p in src.rglob("*"):
            if p.is_file() and not p.is_symlink():
                rel = p.relative_to(src)
                target = dest / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(p.read_bytes())
        return dest

    with patch.object(bundle_mod, "sync_agent_from_s3", side_effect=fake_sync):
        import os

        os.environ["BUNDLE_BUCKET"] = "fake-bucket"
        try:
            handler._REGISTRY.resolve("demo-analyst")
            handler._REGISTRY.resolve("demo-analyst")
            check("S3 sync uma vez por agente", calls == ["demo-analyst"])
        finally:
            os.environ.pop("BUNDLE_BUCKET", None)
            handler._REGISTRY._cache.clear()


def test_block_disallowed_tool() -> None:
    policy = ToolPolicy(bundle_tools=frozenset({"get_time"}))
    bind_session(event={}, agent_name="demo", execution_name="e", tool_env={})
    call = ToolCallInfo(name="run_sql_readonly", args={}, tool_call_id="c1")
    result = asyncio.run(evaluate_tool_call(policy, call))
    check("bloqueia tool fora da allowlist", result.action == "block")


def test_effective_run_timeout_uses_lambda_remaining() -> None:
    b = load_bundle(ROOT / "databricks-analyst")
    t = effective_run_timeout_s(b, remaining_time_in_millis=120_000)
    check("min(900, 120s-15s) = 105", t == 105.0)
    t2 = effective_run_timeout_s(b, remaining_time_in_millis=30_000)
    check("min(900, 30s-15s) = 15", t2 == 15.0)
    t3 = effective_run_timeout_s(b, remaining_time_in_millis=None)
    check("sem Lambda usa bundle 900", t3 == 900.0)


if __name__ == "__main__":
    test_prepare_tools_exposes_memory_and_skills()
    test_sql_call_limit_guardrail()
    test_bundle_cached_per_container()
    test_block_disallowed_tool()
    test_effective_run_timeout_uses_lambda_remaining()
    print(f"\n{ok} ok, {fail} falhas")
    sys.exit(1 if fail else 0)