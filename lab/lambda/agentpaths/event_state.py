from __future__ import annotations

from typing import Any


class EventState:
    """Estado do evento corrente (modo teste); o replay re-executa com o mesmo evento."""

    __slots__ = ("_data",)

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}

    def set_from_event(self, event: dict[str, Any]) -> None:
        self._data.clear()
        self._data.update({k: event[k] for k in ("sql", "limit", "task") if k in event})

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, default)

    def snapshot(self) -> dict[str, Any]:
        return dict(self._data)