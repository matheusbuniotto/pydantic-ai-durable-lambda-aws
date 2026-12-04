"""Entrada da Lambda durable: delega ao runner `agentpaths` (bundle ant + Pydantic AI Harness).

Variáveis de ambiente: ver docstring histórica em LAB-PLAN.md / README do lab.
"""
from __future__ import annotations

from typing import Any

from agentpaths.execution import execution_name as _execution_name
from agentpaths.runner import (
    AgentRegistry,
    build_run_result,
    bind_event_for_test_mode,
    default_prompt,
    shared_event_state,
    usage_limits_from_manifest,
)
from agentpaths.secrets import load_provider_keys_from_ssm
from agentpaths.bundle import load_bundle, resolve_bundle_dir

import os
import pathlib

try:
    from aws_durable_execution_sdk_python import DurableContext, durable_execution
    from pydantic_ai_harness.aws_lambda import durable_agent_handler
except ImportError as exc:  # pragma: no cover
    raise ImportError("dependências durable ausentes; use o zip do lab ou instale requirements.txt") from exc

_HERE = pathlib.Path(__file__).resolve().parent
_ALLOWED = {
    a.strip()
    for a in os.environ.get("AGENTS_ALLOWED", "demo-analyst,databricks-analyst,taxi-analyst").split(",")
    if a.strip()
}
_REGISTRY = AgentRegistry(
    bundle_root=pathlib.Path(os.environ.get("BUNDLE_ROOT", _HERE / "bundle")),
    allowed_agents=_ALLOWED,
    model_key=os.environ.get("MODEL_KEY", "test"),
)

load_provider_keys_from_ssm()


@durable_execution
@durable_agent_handler
async def handler(event: dict[str, Any], context: DurableContext) -> dict[str, Any]:
    name = str(event.get("agent", "demo-analyst"))
    bind_event_for_test_mode(event)
    agent = _REGISTRY.get(name, shared_event_state())

    bucket = os.environ.get("BUNDLE_BUCKET")
    root = resolve_bundle_dir(
        name,
        bundle_root=_REGISTRY.bundle_root,
        bundle_bucket=bucket,
        agents_prefix=os.environ.get("AGENTS_PREFIX", "agents"),
    )
    bundle = load_bundle(root)
    prompt = default_prompt(name, event)
    execution = _execution_name(context)
    return await build_run_result(
        agent=agent,
        prompt=prompt,
        bundle_name=name,
        execution=execution,
        usage_limits=usage_limits_from_manifest(bundle),
    )


# Compatibilidade com testes legados
execution_name = _execution_name
_execution_name = _execution_name