"""Placeholder: painel HTTP via Lambda Function URL (futuro).

Hoje o viewer fica em `ui/agent_trace.py` (CLI). Este módulo reservará o handler ASGI/Function URL
quando o painel web for empacotado junto ao runtime.
"""
from __future__ import annotations


def handler(event: dict, context: object) -> dict:  # pragma: no cover
    return {
        "statusCode": 501,
        "headers": {"content-type": "text/plain; charset=utf-8"},
        "body": "Function URL UI ainda não implementada; use o CLI em ui.agent_trace",
    }