"""Saída estruturada do taxi-analyst (carregada pelo runner a partir do bundle no S3).

O código deste arquivo é executado na Lambda ao montar o agente. Mantenha o bucket
`agents/` privado e restrinja quem pode publicar bundles (allowlist de nomes de agente).
"""
from __future__ import annotations

from pydantic import BaseModel, Field


class Finding(BaseModel):
    title: str
    detail: str


class TaxiReport(BaseModel):
    summary: str = Field(description="Uma frase com a conclusão principal da análise.")
    findings: list[Finding] = Field(description="Achados por consulta ou tema.")
    report_s3_key: str = Field(description="Chave S3 do report.md (sem o prefixo s3://bucket/).")


# Convenção agents.md quando o frontmatter não fixa outro nome:
Output = TaxiReport