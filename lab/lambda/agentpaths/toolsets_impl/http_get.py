"""Tool `http_get` — GET HTTP(S) com allowlist de host (config no frontmatter do bundle)."""
from __future__ import annotations

import os
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

MAX_BODY = 32_000


def _allowed_hosts() -> frozenset[str]:
    raw = os.environ.get("AGENTPATHS_HTTP_ALLOWED_HOSTS", "")
    return frozenset(h.strip().lower() for h in raw.split(",") if h.strip())


def http_get(url: str) -> dict[str, Any]:
    """Baixa uma URL HTTP(S) GET somente leitura. Host precisa estar na allowlist do agente."""
    if not isinstance(url, str) or not url.strip():
        return {"state": "REJECTED", "error": "url vazia"}
    try:
        parsed = urllib.parse.urlparse(url.strip())
    except ValueError as e:
        return {"state": "REJECTED", "error": str(e)}
    if parsed.scheme not in ("http", "https"):
        return {"state": "REJECTED", "error": "só http/https são permitidos"}
    host = (parsed.hostname or "").lower()
    allow = _allowed_hosts()
    if not allow:
        return {"state": "REJECTED", "error": "allowlist de hosts vazia para este agente"}
    if host not in allow and not any(host == a or host.endswith(f".{a}") for a in allow):
        return {"state": "REJECTED", "error": f"host {host!r} fora da allowlist configurada"}
    req = urllib.request.Request(url.strip(), method="GET", headers={"User-Agent": "agentpaths-lab/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            ctype = resp.headers.get("Content-Type", "")
            body = resp.read(MAX_BODY + 1)
    except urllib.error.HTTPError as e:
        return {"state": "FAILED", "error": f"HTTP {e.code}"}
    except urllib.error.URLError as e:
        return {"state": "FAILED", "error": str(e.reason)[:200]}
    truncated = len(body) > MAX_BODY
    text = body[:MAX_BODY].decode("utf-8", errors="replace")
    if not re.search(r"[\x20-\x7e\n\r\t]", text[:200]):
        return {
            "state": "SUCCEEDED",
            "content_type": ctype,
            "bytes": len(body),
            "truncated": truncated,
            "note": "corpo binário omitido",
        }
    return {
        "state": "SUCCEEDED",
        "content_type": ctype,
        "bytes": len(body),
        "truncated": truncated,
        "body": text,
    }