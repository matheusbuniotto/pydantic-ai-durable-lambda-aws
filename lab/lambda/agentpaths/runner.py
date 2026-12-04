from __future__ import annotations

import os
import pathlib
from dataclasses import dataclass
from typing import Any, cast

from pydantic import BaseModel
from pydantic_ai import Agent
from pydantic_ai.models.test import TestModel
from pydantic_ai.usage import UsageLimits
from pydantic_ai_harness.aws_lambda import AWSLambdaDurability

from agentpaths.bundle import (
    AGENT_NAME_RE,
    TMP_BUNDLE,
    load_bundle,
    resolve_bundle_dir,
)
from agentpaths.context import bind_session, session
from agentpaths.output_schema import load_output_model, serialize_agent_output
from agentpaths.permissions import ToolPolicy, make_prepare_tools, make_tool_allowlist_guardrail
from agentpaths.scripted_models import scripted_sql_model, scripted_taxi_report_model
from agentpaths.types import AgentBundle

_BASE_ENV_KEYS = frozenset(os.environ)
_LAMBDA_MEMORY_NOTE = (
    "\n\nNeste runtime (Lambda), a memória do bundle é somente leitura: "
    "use `read_memory` e `search_memory` para consultar notas; "
    "não use `write_memory` nem `delete_memory`.\n"
)


def ensure_memory_md(bundle: AgentBundle) -> None:
    """Garante MEMORY.md para inject da capability Memory (só em cópias /tmp/bundle)."""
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
    candidates: list[pathlib.Path] = []
    if mf:
        candidates.append(mem / mf if not mf.startswith("memory/") else bundle.root / mf)
        candidates.append(mem / pathlib.Path(mf).name)
    candidates.append(mem / "seed.md")
    for src in candidates:
        if src.is_file():
            target.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
            return


def _resolve_model(
    bundle: AgentBundle,
    model_key: str,
    output_type: type[BaseModel] | None,
) -> Any:
    rt = bundle.runtime
    tools = bundle.tool_names

    def event_get(key: str, default: Any = None) -> Any:
        return session().event_get(key, default)

    spec = rt.model_map.get(model_key, model_key)
    if spec == "test":
        if "write_report_s3" in tools and rt.test_plan:
            return scripted_taxi_report_model(rt, event_get, output_type)
        if "run_sql_readonly" in tools:
            return scripted_sql_model("run_sql_readonly", rt, event_get)
        return TestModel(call_tools=sorted(tools))
    return spec


def build_agent(
    bundle: AgentBundle,
    model_key: str,
    output_type: type[BaseModel] | None,
) -> Agent:
    manifest = bundle.manifest
    mounted = bundle.mounts
    if mounted is None:
        raise RuntimeError("bundle sem mounts; chame load_bundle()")

    ensure_memory_md(bundle)
    instructions = manifest.instructions_body
    mem_dir = bundle.root / "memory"
    if mem_dir.is_dir():
        instructions += _LAMBDA_MEMORY_NOTE

    limits = manifest.limits
    max_sql = int(limits["max_sql_calls"]) if limits.get("max_sql_calls") is not None else None
    policy = ToolPolicy(bundle_tools=mounted.tool_names, max_sql_calls=max_sql)

    model = _resolve_model(bundle, model_key, output_type)
    settings: dict[str, Any] = {"max_retries": 0}

    capabilities: list[Any] = [
        make_prepare_tools(policy),
        make_tool_allowlist_guardrail(policy),
        *mounted.capabilities,
        AWSLambdaDurability(),
    ]

    if output_type is not None:
        return cast(
            Agent[Any, Any],
            Agent(  # type: ignore[call-overload]
                model,
                name=manifest.name,
                instructions=instructions,
                capabilities=capabilities,
                toolsets=list(mounted.toolsets),
                model_settings=settings,
                output_type=output_type,
            ),
        )
    return cast(
        Agent[Any, Any],
        Agent(  # type: ignore[call-overload]
            model,
            name=manifest.name,
            instructions=instructions,
            capabilities=capabilities,
            toolsets=list(mounted.toolsets),
            model_settings=settings,
        ),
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


_LAMBDA_RUN_MARGIN_S = 15


def run_timeout_seconds(bundle: AgentBundle) -> int | None:
    lim = bundle.runtime.durable.get("execution_timeout_s")
    if lim is None:
        return None
    return int(lim)


def effective_run_timeout_s(
    bundle: AgentBundle,
    *,
    remaining_time_in_millis: int | None,
) -> float | None:
    """Timeout do agent.run: min(bundle, tempo restante da Lambda menos margem)."""
    cap = run_timeout_seconds(bundle)
    if remaining_time_in_millis is None:
        return float(cap) if cap is not None else None
    lambda_budget = max(0.0, remaining_time_in_millis / 1000.0 - _LAMBDA_RUN_MARGIN_S)
    if cap is not None:
        effective = min(float(cap), lambda_budget)
    else:
        effective = lambda_budget
    if effective <= 0:
        return None
    return effective


@dataclass(frozen=True)
class CachedAgent:
    bundle: AgentBundle
    agent: Agent[Any, Any]
    tool_env: dict[str, str]
    output_schema_name: str | None


class AgentRegistry:
    def __init__(self, *, bundle_root: pathlib.Path, allowed_agents: set[str], model_key: str) -> None:
        self._bundle_root = bundle_root
        self._allowed = allowed_agents
        self._model_key = model_key
        self._cache: dict[str, CachedAgent] = {}

    @property
    def bundle_root(self) -> pathlib.Path:
        return self._bundle_root

    def resolve(self, name: str) -> CachedAgent:
        if not AGENT_NAME_RE.match(name) or name not in self._allowed:
            raise ValueError(f"agente não permitido: {name!r} (permitidos: {sorted(self._allowed)})")
        if name in self._cache:
            return self._cache[name]
        bucket = os.environ.get("BUNDLE_BUCKET")
        root = resolve_bundle_dir(
            name,
            bundle_root=self._bundle_root,
            bundle_bucket=bucket,
            agents_prefix=os.environ.get("AGENTS_PREFIX", "agents"),
        )
        bundle = load_bundle(root)
        loaded = load_output_model(bundle)
        output_type: type[BaseModel] | None = loaded[0] if loaded else None
        output_schema_name = loaded[1] if loaded else None
        agent = build_agent(bundle, self._model_key, output_type)
        mounts = bundle.mounts
        assert mounts is not None
        tool_env = {
            k: str(v)
            for k, v in bundle.runtime.tool_env_defaults.items()
            if k not in _BASE_ENV_KEYS
        }
        tool_env.update(mounts.tool_env)
        cached = CachedAgent(
            bundle=bundle,
            agent=agent,
            tool_env=tool_env,
            output_schema_name=output_schema_name,
        )
        self._cache[name] = cached
        return cached


DEFAULT_PROMPTS: dict[str, str] = {
    "demo-analyst": "Que horas são? Responda no formato do resumo executivo.",
    "databricks-analyst": "Qual é a data de hoje no Databricks? Use a tool.",
    "taxi-analyst": "Faça uma análise geral das corridas: volume por hora, tarifa por distância e principais zonas.",
    "web-researcher": "Busque a página inicial de example.com e resuma em uma frase.",
}


async def build_run_result(
    *,
    cached: CachedAgent,
    prompt: str,
    execution: str,
    usage_limits: UsageLimits | None,
    timeout_s: float | None,
) -> dict[str, Any]:
    session().sql_calls = 0
    os.environ.update(cached.tool_env)
    os.environ["AGENTPATHS_AGENT"] = cached.bundle.manifest.name
    os.environ["AGENTPATHS_EXECUTION_NAME"] = execution

    kwargs: dict[str, Any] = {}
    if usage_limits is not None:
        kwargs["usage_limits"] = usage_limits
    if timeout_s is not None:
        kwargs["timeout"] = float(timeout_s)

    result = await cached.agent.run(prompt, **kwargs)
    out, schema = serialize_agent_output(result.output, cached.output_schema_name)
    payload: dict[str, Any] = {
        "agent": cached.bundle.manifest.name,
        "execution": execution,
        "output": out,
        "usage": str(result.usage),
    }
    if schema:
        payload["output_schema"] = schema
    return payload


def default_prompt(agent: str, event: dict[str, Any]) -> str:
    return str(event.get("task") or event.get("prompt") or DEFAULT_PROMPTS.get(agent, DEFAULT_PROMPTS["demo-analyst"]))