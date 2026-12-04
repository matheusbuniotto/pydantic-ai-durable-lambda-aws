from __future__ import annotations

import os
import pathlib
from typing import Any

from aws_durable_execution_sdk_python.config import StepSemantics
from pydantic_ai import Agent
from pydantic_ai.models.test import TestModel
from pydantic_ai.toolsets import FunctionToolset
from pydantic_ai.usage import UsageLimits
from pydantic_ai.workspaces import LocalWorkspaceBackend
from pydantic_ai_harness import Skills
from pydantic_ai_harness.aws_lambda import AWSLambdaDurability
from pydantic_ai_harness.memory import FileMemoryStore, Memory
from pydantic_ai_harness.wrap_up_at_limits import WrapUpAtLimits

from agentpaths.bundle import (
    AGENT_NAME_RE,
    TMP_BUNDLE,
    load_bundle,
    load_tool_impl,
    resolve_bundle_dir,
)
from agentpaths.event_state import EventState
from agentpaths.memory_seed import load_memory_seed
from agentpaths.permissions import ToolPolicy, make_prepare_tools, make_tool_allowlist_guardrail
from agentpaths.test_models import scripted_sql_model, scripted_taxi_report_model
from agentpaths.types import AgentBundle

_BASE_ENV_KEYS = frozenset(os.environ)
_TOOL_ENV: dict[str, dict[str, str]] = {}
_EVENT = EventState()


def ensure_memory_md(bundle: AgentBundle) -> None:
    """Garante MEMORY.md para a capability Memory (só muta cópias em /tmp/bundle, nunca o git/S3)."""
    mem = bundle.root / "memory"
    if not mem.is_dir():
        return
    target = mem / "MEMORY.md"
    if target.is_file():
        return
    try:
        bundle.root.relative_to(TMP_BUNDLE)
    except ValueError:
        return
    mf = bundle.manifest.memory_file
    candidates = []
    if mf:
        candidates.append(mem / mf if not mf.startswith("memory/") else bundle.root / mf)
        candidates.append(mem / pathlib.Path(mf).name)
    candidates.append(mem / "seed.md")
    for src in candidates:
        if src.is_file():
            target.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
            return


def _resolve_model(bundle: AgentBundle, model_key: str, event: EventState) -> Any:
    rt = bundle.runtime
    tools = bundle.manifest.tools
    spec = rt.model_map.get(model_key, model_key)
    if spec == "test":
        if "write_report_s3" in tools and rt.test_plan:
            return scripted_taxi_report_model(rt, event.get)
        if "run_sql_readonly" in tools:
            return scripted_sql_model("run_sql_readonly", rt, event.get)
        return TestModel(call_tools=tools)
    return spec


def _tool_metadata(name: str) -> dict[str, Any]:
    if name == "write_report_s3":
        return {"aws_lambda": {"step_semantics": StepSemantics.AT_MOST_ONCE_PER_RETRY}}
    return {}


def build_agent(bundle: AgentBundle, model_key: str, event: EventState) -> Agent:
    manifest = bundle.manifest
    ensure_memory_md(bundle)
    workspace = LocalWorkspaceBackend(bundle.root)
    instructions = manifest.instructions_body + load_memory_seed(bundle.root, manifest.memory_file)

    policy = ToolPolicy(
        allowed=frozenset(manifest.tools),
        require_approval=frozenset(manifest.raw.get("tools_require_approval") or ()),
    )

    toolset = FunctionToolset[None](id="bundle-tools")
    for tool_name in manifest.tools:
        impl = load_tool_impl(bundle.root, tool_name)
        toolset.tool_plain(impl, name=tool_name, metadata=_tool_metadata(tool_name))

    _TOOL_ENV[manifest.name] = {
        k: str(v)
        for k, v in bundle.runtime.tool_env_defaults.items()
        if k not in _BASE_ENV_KEYS
    }

    model = _resolve_model(bundle, model_key, event)
    settings: dict[str, Any] = {"max_retries": 0}

    capabilities: list[Any] = [
        make_prepare_tools(policy),
        make_tool_allowlist_guardrail(policy),
        WrapUpAtLimits(),
        Skills("skills", workspace=workspace, read_files=True),
    ]
    mem_dir = bundle.root / "memory"
    if mem_dir.is_dir():
        capabilities.append(
            Memory(
                FileMemoryStore("memory", workspace=workspace),
                agent_name=manifest.name,
                inject_memory=True,
            )
        )
    capabilities.append(AWSLambdaDurability())

    return Agent(
        model,
        name=manifest.name,
        instructions=instructions,
        capabilities=capabilities,
        toolsets=[toolset],
        model_settings=settings,
    )


def usage_limits_from_manifest(bundle: AgentBundle) -> UsageLimits | None:
    lim = bundle.manifest.limits
    if not lim:
        return None
    kwargs: dict[str, Any] = {}
    if "max_turns" in lim:
        kwargs["request_limit"] = int(lim["max_turns"])
    if "max_total_tokens" in lim:
        kwargs["total_tokens_limit"] = int(lim["max_total_tokens"])
    return UsageLimits(**kwargs) if kwargs else None


class AgentRegistry:
    def __init__(self, *, bundle_root: pathlib.Path, allowed_agents: set[str], model_key: str) -> None:
        self._bundle_root = bundle_root
        self._allowed = allowed_agents
        self._model_key = model_key
        self._agents: dict[str, Agent] = {}

    @property
    def bundle_root(self) -> pathlib.Path:
        return self._bundle_root

    def get(self, name: str, event: EventState) -> Agent:
        if not AGENT_NAME_RE.match(name) or name not in self._allowed:
            raise ValueError(f"agente não permitido: {name!r} (permitidos: {sorted(self._allowed)})")
        if name not in self._agents:
            bucket = os.environ.get("BUNDLE_BUCKET")
            root = resolve_bundle_dir(
                name,
                bundle_root=self._bundle_root,
                bundle_bucket=bucket,
                agents_prefix=os.environ.get("AGENTS_PREFIX", "agents"),
            )
            bundle = load_bundle(root)
            self._agents[name] = build_agent(bundle, self._model_key, _EVENT)
        return self._agents[name]

    def tool_env_for(self, name: str) -> dict[str, str]:
        return _TOOL_ENV.get(name, {})


DEFAULT_PROMPTS: dict[str, str] = {
    "demo-analyst": "Que horas são? Responda no formato do resumo executivo.",
    "databricks-analyst": "Qual é a data de hoje no Databricks? Use a tool.",
    "taxi-analyst": "Faça uma análise geral das corridas: volume por hora, tarifa por distância e principais zonas.",
}


async def build_run_result(
    *,
    agent: Agent,
    prompt: str,
    bundle_name: str,
    execution: str,
    usage_limits: UsageLimits | None,
) -> dict[str, Any]:
    os.environ.update(_TOOL_ENV.get(bundle_name, {}))
    os.environ["AGENTPATHS_AGENT"] = bundle_name
    os.environ["AGENTPATHS_EXECUTION_NAME"] = execution
    kwargs: dict[str, Any] = {}
    if usage_limits is not None:
        kwargs["usage_limits"] = usage_limits
    result = await agent.run(prompt, **kwargs)
    return {
        "agent": bundle_name,
        "execution": execution,
        "output": result.output,
        "usage": str(result.usage),
    }


def default_prompt(agent: str, event: dict[str, Any]) -> str:
    return str(event.get("task") or event.get("prompt") or DEFAULT_PROMPTS.get(agent, DEFAULT_PROMPTS["demo-analyst"]))


def bind_event_for_test_mode(event: dict[str, Any]) -> None:
    _EVENT.set_from_event(event)


def shared_event_state() -> EventState:
    return _EVENT