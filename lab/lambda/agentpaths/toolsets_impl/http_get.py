"""Tool `http_get` — GET HTTP(S) com allowlist de host (config no frontmatter do bundle)."""
from __future__ import annotations

import ipaddress
import os
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

MAX_BODY = 32_000


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def _opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(_NoRedirect)


def _allowed_hosts() -> frozenset[str]:
    raw = os.environ.get("AGENTPATHS_HTTP_ALLOWED_HOSTS", "")
    return frozenset(h.strip().lower() for h in raw.split(",") if h.strip())


def _host_allowed(host: str, allow: frozenset[str]) -> bool:
    return host in allow or any(host == a or host.endswith(f".{a}") for a in allow)


def _reject_resolved_ips(host: str, port: int) -> str | None:
    try:
        ipaddress.ip_address(host)
        return "endereço IP literal não permitido na URL"
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as e:
        return f"DNS inválido: {e}"
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
            or ip.is_unspecified
        ):
            return f"host resolve para endereço não permitido ({ip})"
    return None


def _open_get(req: urllib.request.Request, timeout: float = 20) -> Any:
    return _opener().open(req, timeout=timeout)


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
    if not _host_allowed(host, allow):
        return {"state": "REJECTED", "error": f"host {host!r} fora da allowlist configurada"}
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    ip_err = _reject_resolved_ips(host, port)
    if ip_err:
        return {"state": "REJECTED", "error": ip_err}
    req = urllib.request.Request(url.strip(), method="GET", headers={"User-Agent": "agentpaths-lab/1.0"})
    try:
        with _open_get(req, timeout=20) as resp:
            ctype = resp.headers.get("Content-Type", "")
            body = resp.read(MAX_BODY + 1)
    except urllib.error.HTTPError as e:
        if 300 <= e.code < 400:
            return {"state": "FAILED", "error": "HTTP 3xx"}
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