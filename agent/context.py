from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any


@dataclass
class RunSession:
    """Estado por invocação (durável replay reusa o mesmo evento no handler)."""

    agent_name: str = ""
    execution_name: str = ""
    tool_env: dict[str, str] = field(default_factory=dict)
    event: dict[str, Any] = field(default_factory=dict)
    sql_calls: int = 0

    def event_get(self, key: str, default: Any = None) -> Any:
        return self.event.get(key, default)


_SESSION: ContextVar[RunSession | None] = ContextVar("agentpaths_run_session", default=None)


def session() -> RunSession:
    s = _SESSION.get()
    if s is None:
        s = RunSession()
        _SESSION.set(s)
    return s


def bind_session(
    *,
    event: dict[str, Any],
    agent_name: str,
    execution_name: str,
    tool_env: dict[str, str],
) -> None:
    s = RunSession(
        agent_name=agent_name,
        execution_name=execution_name,
        tool_env=dict(tool_env),
        event={k: event[k] for k in ("sql", "limit", "task") if k in event},
    )
    _SESSION.set(s)


def bind_event_fields(event: dict[str, Any]) -> None:
    """Atualiza só os campos do evento (modo teste / replay)."""
    s = session()
    s.event.clear()
    s.event.update({k: event[k] for k in ("sql", "limit", "task") if k in event})