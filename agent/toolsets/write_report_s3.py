"""Tool `write_report_s3` — implementação na Lambda (schema no bundle tools/write_report_s3.json)."""
from __future__ import annotations

import json
import os
import re
from typing import Any

TAGGING = "owner=matheus&lab=agent-paths&project=agent-paths"
MAX_MD, MAX_JSON = 200_000, 500_000


def _prefix() -> str:
    raw = os.environ.get("AGENTPATHS_S3_REPORT_PREFIX", "outputs").strip().strip("/")
    return raw or "outputs"


def _safe(text: str, allow_space: bool = False, limit: int = 80) -> str:
    pattern = r"[^A-Za-z0-9 ._-]" if allow_space else r"[^A-Za-z0-9._-]"
    out = re.sub(r"\.{2,}", "_", re.sub(pattern, "_", str(text))).strip(" .")[:limit]
    if not out or set(out) <= {"."}:
        raise ValueError("nome vazio após sanitização")
    return out


def report_key(agent: str, execution_name: str, filename: str = "report.md") -> str:
    return f"{_prefix()}/{_safe(agent)}/{_safe(execution_name)}/{filename}"


def write_report_s3(name: str, content_md: str, data_json: str | None = None) -> dict[str, Any]:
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
            json.loads(data_json)
            data = data_json.encode("utf-8")
            if len(data) > MAX_JSON:
                raise ValueError(f"data_json maior que {MAX_JSON} bytes")
    except ValueError as e:
        return {"state": "REJECTED", "error": str(e)}
    s3 = boto3.client("s3")
    common = {"Bucket": bucket, "ServerSideEncryption": "AES256", "Tagging": TAGGING}
    key_md = report_key(agent, execution)
    s3.put_object(
        Key=key_md, Body=md, ContentType="text/markdown; charset=utf-8", Metadata={"report-name": title}, **common
    )
    out: dict[str, Any] = {
        "state": "WRITTEN",
        "name": title,
        "report": f"s3://{bucket}/{key_md}",
        "report_bytes": len(md),
    }
    if data is not None:
        key_json = report_key(agent, execution, "data.json")
        s3.put_object(Key=key_json, Body=data, ContentType="application/json", **common)
        out.update({"data": f"s3://{bucket}/{key_json}", "data_bytes": len(data)})
    return out