from __future__ import annotations

from dataclasses import dataclass, replace

from pydantic_ai import RunContext
from pydantic_ai.capabilities import PrepareTools
from pydantic_ai.tools import ToolDefinition
from pydantic_ai_harness.guardrails import GuardrailResult, ToolCallInfo, ToolGuardrail


@dataclass(frozen=True)
class ToolPolicy:
    allowed: frozenset[str]
    require_approval: frozenset[str]


def make_prepare_tools(policy: ToolPolicy) -> PrepareTools:
    """Remove do modelo qualquer tool que não esteja declarada em AGENTS.md (allowlist)."""

    async def prepare(ctx: RunContext, tool_defs: list[ToolDefinition]) -> list[ToolDefinition]:
        out: list[ToolDefinition] = []
        for td in tool_defs:
            if td.name in {"load_capability"}:
                out.append(td)
                continue
            if td.name not in policy.allowed:
                continue
            if td.name in policy.require_approval:
                out.append(replace(td, requires_approval=True))
            else:
                out.append(td)
        return out

    return PrepareTools(prepare)


def make_tool_allowlist_guardrail(policy: ToolPolicy) -> ToolGuardrail:
    """Segunda camada: bloqueia chamadas fora da allowlist antes da execução."""

    async def guard(ctx: RunContext, call: ToolCallInfo) -> GuardrailResult:
        if call.name not in policy.allowed and call.name != "load_capability":
            return GuardrailResult.block(f"tool {call.name!r} não permitida para este agente")
        return GuardrailResult.allow()

    return ToolGuardrail(guard, id="tool-allowlist")