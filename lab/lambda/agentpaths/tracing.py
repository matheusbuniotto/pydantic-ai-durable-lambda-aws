from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

from pydantic_ai import Agent
from pydantic_ai.messages import AgentStreamEvent


@dataclass
class RunTrace:
    """Eventos de alto nível coletados via event_stream_handler (checkpointados no durable quando ativo)."""

    events: list[str] = field(default_factory=list)

    def handler(self, ctx: Any, stream: AsyncIterator[AgentStreamEvent]) -> AsyncIterator[AgentStreamEvent]:
        return self._consume(ctx, stream)

    async def _consume(self, ctx: Any, stream: AsyncIterator[AgentStreamEvent]) -> AsyncIterator[AgentStreamEvent]:
        async for event in stream:
            self.events.append(type(event).__name__)
            yield event


def summarize_trace(trace: RunTrace) -> list[str]:
    return list(trace.events)