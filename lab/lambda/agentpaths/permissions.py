from __future__ import annotations

from dataclasses import dataclass

from pydantic_ai import RunContext
from pydantic_ai.capabilities import PrepareTools
from pydantic_ai.tools import ToolDefinition
from pydantic_ai_harness.guardrails import GuardrailResult, ToolCallInfo, ToolGuardrail, ToolResultInfo

from agentpaths.context import session

# Tools do harness expostas pelo runner (além das declaradas em AGENTS.md).
RUNTIME_CAPABILITY_TOOLS = frozenset(
    {"load_capability", "read_skill_file", "read_memory", "search_memory", "list_skills", "load_skill"}
)
# Lambda: memória do bundle é somente leitura (sem persistência entre invocações no S3).
MEMORY_MUTATION_TOOLS = frozenset({"write_memory", "delete_memory"})


@dataclass(frozen=True)
class ToolPolicy:
    bundle_tools: frozenset[str]
    max_sql_calls: int | None = None


def is_tool_allowed(policy: ToolPolicy, name: str) -> bool:
    if name in MEMORY_MUTATION_TOOLS:
        return False
    return name in policy.bundle_tools or name in RUNTIME_CAPABILITY_TOOLS


def make_prepare_tools(policy: ToolPolicy) -> PrepareTools:
    """Allowlist: tools do AGENTS.md + capacidades de skills/memory; esconde escrita de memória."""

    async def prepare(ctx: RunContext, tool_defs: list[ToolDefinition]) -> list[ToolDefinition]:
        return [td for td in tool_defs if is_tool_allowed(policy, td.name)]

    return PrepareTools(prepare)


async def evaluate_tool_call(policy: ToolPolicy, call: ToolCallInfo) -> GuardrailResult:
    if call.name in MEMORY_MUTATION_TOOLS:
        return GuardrailResult.block(
            "write_memory/delete_memory desabilitados neste runtime (memória do bundle somente leitura)"
        )
    if not is_tool_allowed(policy, call.name):
        return GuardrailResult.block(f"tool {call.name!r} não permitida para este agente")
    if call.name == "run_sql_readonly" and policy.max_sql_calls is not None:
        if session().sql_calls >= policy.max_sql_calls:
            return GuardrailResult.block(
                f"limite max_sql_calls={policy.max_sql_calls} atingido (frontmatter AGENTS.md)"
            )
    return GuardrailResult.allow()


def make_tool_allowlist_guardrail(policy: ToolPolicy) -> ToolGuardrail:
    async def guard(ctx: RunContext, call: ToolCallInfo) -> GuardrailResult:
        return await evaluate_tool_call(policy, call)

    async def result_guard(ctx: RunContext, info: ToolResultInfo) -> GuardrailResult:
        if info.name == "run_sql_readonly":
            session().sql_calls += 1
        return GuardrailResult.allow()

    return ToolGuardrail(guard, result_guard=result_guard, id="tool-allowlist")