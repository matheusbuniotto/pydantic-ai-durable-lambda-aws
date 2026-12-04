"""Implementação da tool `get_time` (schema em ../get_time.json).

Usada pelos dois runtimes:
- Caminho 2 (Lambda durable): registrada como function tool do Pydantic AI (vira um step durável).
- Caminho 1 (CMA): chamada pelo cma_lab.py quando chega agent.custom_tool_use.
"""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo


def get_time(timezone_name: str = "UTC") -> str:
    now = datetime.now(timezone.utc)
    try:
        local = now.astimezone(ZoneInfo(timezone_name))
    except Exception:  # fuso inválido
        timezone_name, local = "UTC", now
    return f"UTC={now.isoformat(timespec='seconds')} | {timezone_name}={local.isoformat(timespec='seconds')}"
