"""Integração opcional com pydantic-monty (Code Mode do harness).

Não entra no zip da Lambda por padrão: as tools deste lab são Python declarativas
em `tools/python/` (formato ant). Code Mode faz sentido para agentes que executam
código gerado pelo modelo contra um subconjunto Monty; aqui só expomos um factory
para testes e evolução futura.
"""
from __future__ import annotations

from typing import Any


def try_code_mode_capability(**kwargs: Any) -> Any | None:
    try:
        from pydantic_ai_harness.code_mode import CodeMode
    except ImportError:
        return None
    return CodeMode(**kwargs)