"""Registry de toolsets/capabilities: load, allowlist derivada, http.get."""
from __future__ import annotations

import asyncio
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from agentpaths.bundle import load_bundle
from agentpaths.registry.mount import BundleMountError, mount_bundle
from agentpaths.registry.toolsets import TOOLSET_REGISTRY
from agentpaths.toolsets_impl import http_get as http_mod
from pydantic_ai_harness.guardrails import ToolCallInfo

from agentpaths.permissions import ToolPolicy, evaluate_tool_call

ROOT = pathlib.Path(__file__).resolve().parent.parent / "bundle"
ok = fail = 0


def check(name: str, cond: bool) -> None:
    global ok, fail
    ok += int(cond)
    fail += int(not cond)
    print(("PASS " if cond else "FAIL ") + name)


def test_load_declared_toolsets() -> None:
    b = load_bundle(ROOT / "taxi-analyst")
    names = b.tool_names
    check("taxi monta run_sql_readonly + write_report_s3", names == frozenset({"run_sql_readonly", "write_report_s3"}))
    check("declara databricks + s3", "databricks.sql_readonly" in b.mounts.declared_toolsets)


def test_allowlist_derived() -> None:
    b = load_bundle(ROOT / "demo-analyst")
    policy = ToolPolicy(bundle_tools=b.tool_names)
    check("demo só get_time na allowlist", policy.bundle_tools == frozenset({"get_time"}))
    block = asyncio.run(
        evaluate_tool_call(policy, ToolCallInfo(name="run_sql_readonly", args={}, tool_call_id="1"))
    )
    check("run_sql fora do demo é bloqueado", block.action == "block")


def test_unknown_toolset() -> None:
    bad = ROOT / "demo-analyst"
    fm = (bad / "AGENTS.md").read_text()
    patched = fm.replace("time.now", "no.such.toolset", 1)
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        d = pathlib.Path(td)
        (d / "AGENTS.md").write_text(patched)
        (d / "runtimes").mkdir()
        (d / "runtimes" / "lambda-durable.yaml").write_text((bad / "runtimes/lambda-durable.yaml").read_text())
        (d / "tools").mkdir()
        (d / "tools" / "get_time.json").write_text((bad / "tools" / "get_time.json").read_text())
        try:
            mount_bundle(load_bundle(d))
            check("toolset desconhecido levanta erro", False)
        except BundleMountError as e:
            check("toolset desconhecido levanta erro", "desconhecido" in str(e).lower())


def test_web_without_databricks() -> None:
    for key in ("DATABRICKS_HOST", "DATABRICKS_TOKEN", "DATABRICKS_WAREHOUSE_ID"):
        os.environ.pop(key, None)
    b = load_bundle(ROOT / "web-researcher")
    check("web-researcher carrega sem Databricks", "http_get" in b.tool_names)
    check("sem run_sql", "run_sql_readonly" not in b.tool_names)


def test_http_allowlist() -> None:
    os.environ["AGENTPATHS_HTTP_ALLOWED_HOSTS"] = "example.com"
    r = http_mod.http_get("https://evil.com/")
    check("http_get REJECTED fora da allowlist", r.get("state") == "REJECTED")
    os.environ.pop("AGENTPATHS_HTTP_ALLOWED_HOSTS", None)


def test_http_literal_ip_rejected() -> None:
    os.environ["AGENTPATHS_HTTP_ALLOWED_HOSTS"] = "127.0.0.1"
    r = http_mod.http_get("http://127.0.0.1/")
    check("IP literal REJECTED", r.get("state") == "REJECTED" and "literal" in (r.get("error") or "").lower())
    os.environ.pop("AGENTPATHS_HTTP_ALLOWED_HOSTS", None)


def test_http_loopback_dns_rejected() -> None:
    import socket
    from unittest.mock import patch

    os.environ["AGENTPATHS_HTTP_ALLOWED_HOSTS"] = "example.com"

    def fake_gai(*_a: object, **_k: object) -> list[tuple]:
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))]

    with patch("agentpaths.toolsets_impl.http_get.socket.getaddrinfo", fake_gai):
        r = http_mod.http_get("https://example.com/page")
    check("resolve 127.0.0.1 REJECTED", r.get("state") == "REJECTED")
    os.environ.pop("AGENTPATHS_HTTP_ALLOWED_HOSTS", None)


def test_http_redirect_failed() -> None:
    import socket
    import urllib.error
    from unittest.mock import patch

    os.environ["AGENTPATHS_HTTP_ALLOWED_HOSTS"] = "example.com"

    def fake_gai(*_a: object, **_k: object) -> list[tuple]:
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]

    def fake_open(req: object, timeout: float = 20) -> object:
        raise urllib.error.HTTPError("https://example.com/", 302, "Found", hdrs=None, fp=None)

    with patch("agentpaths.toolsets_impl.http_get.socket.getaddrinfo", fake_gai):
        with patch("agentpaths.toolsets_impl.http_get._open_get", fake_open):
            r = http_mod.http_get("https://example.com/")
    check("redirect HTTP 3xx FAILED", r.get("state") == "FAILED" and r.get("error") == "HTTP 3xx")
    os.environ.pop("AGENTPATHS_HTTP_ALLOWED_HOSTS", None)


def test_registry_has_entries() -> None:
    check("registry expõe databricks.sql_readonly", "databricks.sql_readonly" in TOOLSET_REGISTRY)
    check("registry expõe http.get", "http.get" in TOOLSET_REGISTRY)


if __name__ == "__main__":
    test_registry_has_entries()
    test_load_declared_toolsets()
    test_allowlist_derived()
    test_unknown_toolset()
    test_web_without_databricks()
    test_http_allowlist()
    test_http_literal_ip_rejected()
    test_http_loopback_dns_rejected()
    test_http_redirect_failed()
    print(f"\n{ok} ok, {fail} falhas")
    sys.exit(1 if fail else 0)