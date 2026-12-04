from __future__ import annotations

from typing import Any


def execution_name(context: Any) -> str:
    """Nome da execução durável (ARN: .../durable-execution/<nome>/<uuid>); fixo no replay."""
    try:
        arn = context.state.durable_execution_arn
        segment: str = arn.split("/durable-execution/", 1)[1].split("/")[0]
        return segment
    except Exception:  # emulador/formatos inesperados
        return "local"