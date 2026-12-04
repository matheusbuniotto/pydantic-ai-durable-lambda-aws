"""Tool `write_report_s3(name, content_md, data_json)` - grava o relatório do agente no S3 (schema em ../write_report_s3.json).

Segurança por construção (o modelo NÃO escolhe bucket, prefixo nem chave):
  s3://<REPORT_BUCKET|BUNDLE_BUCKET>/outputs/<agente>/<execution_name>/report.md   (+ data.json se vier)
  - agente e execution_name vêm do HANDLER (AGENTPATHS_AGENT / AGENTPATHS_EXECUTION_NAME), sanitizados;
  - `name` é só o título do relatório (sanitizado, vai em metadata e no retorno), não entra na chave;
  - SSE-S3 (AES256), sem ACL (o bucket bloqueia acesso público), tags owner/lab/project;
  - a chave é fixa por execução: no replay do durable o PutObject repete o mesmo objeto (idempotente);
  - limites: report.md até 200 KB, data.json até 500 KB e precisa ser JSON válido.
Como a tool é um step durável, o resultado fica no checkpoint e o S3 não é reescrito quando a execução é retomada.
"""
from __future__ import annotations

import json
import os
import re
from typing import Any

PREFIX = "outputs"
TAGGING = "owner=matheus&lab=agent-paths&project=agent-paths"
MAX_MD, MAX_JSON = 200_000, 500_000


def _safe(text: str, allow_space: bool = False, limit: int = 80) -> str:
    pattern = r"[^A-Za-z0-9 ._-]" if allow_space else r"[^A-Za-z0-9._-]"
    out = re.sub(r"\.{2,}", "_", re.sub(pattern, "_", str(text))).strip(" .")[:limit]
    if not out or set(out) <= {"."}:
        raise ValueError("nome vazio após sanitização")
    return out


def report_key(agent: str, execution_name: str, filename: str = "report.md") -> str:
    return f"{PREFIX}/{_safe(agent)}/{_safe(execution_name)}/{filename}"


def write_report_s3(name: str, content_md: str, data_json: str | None = None) -> dict[str, Any]:
    """Grava o relatório final em Markdown (e opcionalmente os dados em JSON) no S3 e devolve onde ficou.

    Args:
        name: título curto do relatório (letras, números, espaço, ponto, hífen).
        content_md: o relatório em Markdown (até 200 KB).
        data_json: opcional, os dados de apoio como texto JSON válido (até 500 KB).
    """
    import boto3

    bucket = os.environ.get("REPORT_BUCKET") or os.environ.get("BUNDLE_BUCKET")
    agent, execution = os.environ.get("AGENTPATHS_AGENT"), os.environ.get("AGENTPATHS_EXECUTION_NAME")
    if not (bucket and agent and execution):
        raise RuntimeError("REPORT_BUCKET/BUNDLE_BUCKET e o contexto da execução (handler) são obrigatórios")
    try:
        title = _safe(name, allow_space=True)
        md = content_md.encode("utf-8")
        if not md.strip() or len(md) > MAX_MD:
            raise ValueError(f"content_md vazio ou maior que {MAX_MD} bytes")
        data = None
        if data_json:
            json.loads(data_json)  # valida
            data = data_json.encode("utf-8")
            if len(data) > MAX_JSON:
                raise ValueError(f"data_json maior que {MAX_JSON} bytes")
    except ValueError as e:  # entrada ruim volta ao modelo; erro de infraestrutura levanta (o step tenta de novo)
        return {"state": "REJECTED", "error": str(e)}
    s3 = boto3.client("s3")
    common = {"Bucket": bucket, "ServerSideEncryption": "AES256", "Tagging": TAGGING}
    key_md = report_key(agent, execution)
    s3.put_object(Key=key_md, Body=md, ContentType="text/markdown; charset=utf-8", Metadata={"report-name": title}, **common)
    out: dict[str, Any] = {"state": "WRITTEN", "name": title, "report": f"s3://{bucket}/{key_md}", "report_bytes": len(md)}
    if data is not None:
        key_json = report_key(agent, execution, "data.json")
        s3.put_object(Key=key_json, Body=data, ContentType="application/json", **common)
        out.update({"data": f"s3://{bucket}/{key_json}", "data_bytes": len(data)})
    return out
