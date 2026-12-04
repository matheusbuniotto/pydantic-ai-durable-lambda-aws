from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class AgentManifest:
    """Frontmatter de AGENTS.md (formato ant)."""

    name: str
    description: str
    instructions_body: str
    skills: list[str] = field(default_factory=list)
    tools: list[str] = field(default_factory=list)
    memory_file: str | None = None
    limits: dict[str, Any] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class TestSqlPlanStep:
    name: str
    title: str
    sql: str
    limit: int = 20


@dataclass(frozen=True)
class RuntimeConfig:
    region: str
    model_map: dict[str, str | Any]
    tool_env_defaults: dict[str, str] = field(default_factory=dict)
    test_mode: dict[str, Any] = field(default_factory=dict)
    durable: dict[str, Any] = field(default_factory=dict)

    @property
    def test_plan(self) -> list[TestSqlPlanStep]:
        plan = self.test_mode.get("plan") or []
        return [
            TestSqlPlanStep(
                name=str(p["name"]),
                title=str(p["title"]),
                sql=str(p["sql"]),
                limit=int(p.get("limit", 20)),
            )
            for p in plan
        ]


@dataclass(frozen=True)
class AgentBundle:
    root: Path
    manifest: AgentManifest
    runtime: RuntimeConfig