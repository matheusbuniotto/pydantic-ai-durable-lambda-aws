"""Registry de toolsets/capabilities."""
from __future__ import annotations

import asyncio
import os
import pathlib
import tempfile
from unittest.mock import patch

import pytest
import socket
import urllib.error

from agent.bundle import load_bundle
from agent.permissions import ToolPolicy, evaluate_tool_call
from agent.registry.mount import BundleMountError, mount_bundle
from agent.registry.toolsets import TOOLSET_REGISTRY
from agent.toolsets import http_get as http_mod
from pydantic_ai_harness.guardrails import ToolCallInfo


def test_registry_has_entries() -> None:
    assert "databricks.sql_readonly" in TOOLSET_REGISTRY
    assert "http.get" in TOOLSET_REGISTRY


def test_load_declared_toolsets(bundles_root: pathlib.Path) -> None:
    b = load_bundle(bundles_root / "taxi-analyst")
    assert b.tool_names == frozenset({"run_sql_readonly", "write_report_s3"})
    assert "databricks.sql_readonly" in b.mounts.declared_toolsets


def test_allowlist_derived(bundles_root: pathlib.Path) -> None:
    b = load_bundle(bundles_root / "demo-analyst")
    policy = ToolPolicy(bundle_tools=b.tool_names)
    assert policy.bundle_tools == frozenset({"get_time"})
    block = asyncio.run(
        evaluate_tool_call(policy, ToolCallInfo(name="run_sql_readonly", args={}, tool_call_id="1"))
    )
    assert block.action == "block"


def test_unknown_toolset(bundles_root: pathlib.Path) -> None:
    demo = bundles_root / "demo-analyst"
    patched = (demo / "AGENTS.md").read_text().replace("time.now", "no.such.toolset", 1)
    with tempfile.TemporaryDirectory() as td:
        d = pathlib.Path(td)
        (d / "AGENTS.md").write_text(patched)
        (d / "runtimes").mkdir()
        (d / "runtimes" / "lambda-durable.yaml").write_text((demo / "runtimes/lambda-durable.yaml").read_text())
        (d / "tools").mkdir()
        (d / "tools" / "get_time.json").write_text((demo / "tools" / "get_time.json").read_text())
        with pytest.raises(BundleMountError, match="desconhecido"):
            mount_bundle(load_bundle(d))


def test_web_without_databricks(bundles_root: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ("DATABRICKS_HOST", "DATABRICKS_TOKEN", "DATABRICKS_WAREHOUSE_ID"):
        monkeypatch.delenv(key, raising=False)
    b = load_bundle(bundles_root / "web-researcher")
    assert "http_get" in b.tool_names
    assert "run_sql_readonly" not in b.tool_names


def test_http_allowlist(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENTPATHS_HTTP_ALLOWED_HOSTS", "example.com")
    r = http_mod.http_get("https://evil.com/")
    assert r.get("state") == "REJECTED"


def test_http_literal_ip_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENTPATHS_HTTP_ALLOWED_HOSTS", "127.0.0.1")
    r = http_mod.http_get("http://127.0.0.1/")
    assert r.get("state") == "REJECTED"


def test_http_loopback_dns_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENTPATHS_HTTP_ALLOWED_HOSTS", "example.com")

    def fake_gai(*_a: object, **_k: object) -> list[tuple]:
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))]

    with patch("agent.toolsets.http_get.socket.getaddrinfo", fake_gai):
        r = http_mod.http_get("https://example.com/page")
    assert r.get("state") == "REJECTED"


def test_http_redirect_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENTPATHS_HTTP_ALLOWED_HOSTS", "example.com")

    def fake_gai(*_a: object, **_k: object) -> list[tuple]:
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]

    def fake_open(req: object, timeout: float = 20) -> object:
        raise urllib.error.HTTPError("https://example.com/", 302, "Found", hdrs=None, fp=None)

    with patch("agent.toolsets.http_get.socket.getaddrinfo", fake_gai):
        with patch("agent.toolsets.http_get._open_get", fake_open):
            r = http_mod.http_get("https://example.com/")
    assert r.get("state") == "FAILED" and r.get("error") == "HTTP 3xx"