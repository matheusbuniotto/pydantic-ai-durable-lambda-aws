"""Entrada da Lambda durable: delega ao runtime `agent` (bundle ant + Pydantic AI Harness)."""
from __future__ import annotations

import os
import pathlib
from typing import Any

from agent.context import bind_session
from agent.execution import execution_name
from agent.runtime.runner import (
    AgentRegistry,
    build_run_result,
    default_prompt,
    effective_run_timeout_s,
    usage_limits_from_manifest,
)
from agent.secrets import load_provider_keys_from_ssm

try:
    from aws_durable_execution_sdk_python import DurableContext, durable_execution
    from pydantic_ai_harness.aws_lambda import durable_agent_handler
except ImportError as exc:  # pragma: no cover
    raise ImportError("dependências durable ausentes; instale o extra aws-lambda ou o zip de deploy") from exc

_TASK_ROOT = pathlib.Path(__file__).resolve().parents[2]
_DEFAULT_BUNDLES = _TASK_ROOT / "bundles"
_ALLOWED = {
    a.strip()
    for a in os.environ.get(
        "AGENTS_ALLOWED", "demo-analyst,databricks-analyst,taxi-analyst,web-researcher"
    ).split(",")
    if a.strip()
}
_REGISTRY = AgentRegistry(
    bundle_root=pathlib.Path(os.environ.get("BUNDLE_ROOT", _DEFAULT_BUNDLES)),
    allowed_agents=_ALLOWED,
    model_key=os.environ.get("MODEL_KEY", "test"),
)

load_provider_keys_from_ssm()


@durable_execution
@durable_agent_handler
async def handler(event: dict[str, Any], context: DurableContext) -> dict[str, Any]:
    name = str(event.get("agent", "demo-analyst"))
    cached = _REGISTRY.resolve(name)
    exec_name = execution_name(context)
    bind_session(event=event, agent_name=name, execution_name=exec_name, tool_env=cached.tool_env)
    remaining = (
        context.get_remaining_time_in_millis()
        if hasattr(context, "get_remaining_time_in_millis")
        else None
    )
    return await build_run_result(
        cached=cached,
        prompt=default_prompt(name, event),
        execution=exec_name,
        usage_limits=usage_limits_from_manifest(cached.bundle),
        timeout_s=effective_run_timeout_s(cached.bundle, remaining_time_in_millis=remaining),
    )