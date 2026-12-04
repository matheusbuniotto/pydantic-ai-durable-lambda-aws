"""Opcional: integração manual com Databricks real (requer PAT no ambiente)."""
from __future__ import annotations

import os

import pytest

pytestmark = pytest.mark.skipif(
    not (os.environ.get("DATABRICKS_TOKEN") and os.environ.get("DATABRICKS_WAREHOUSE_ID")),
    reason="defina DATABRICKS_TOKEN e DATABRICKS_WAREHOUSE_ID para o teste real",
)


def test_taxi_real_databricks() -> None:
    """Placeholder: execute manualmente com credenciais reais (ver docstring histórica no git)."""
    pytest.skip("teste manual; use invoke Lambda ou script dedicado com credenciais")