"""Testes do loader de bundle e utilitários (ex test_agentpaths)."""
from __future__ import annotations

import pathlib

from agent.bundle import load_bundle, split_frontmatter
from agent.permissions import ToolPolicy, make_prepare_tools
from agent.taxi_report import build_taxi_report
from agent.types import SqlPlanStep


def test_split_frontmatter_demo(bundles_root: pathlib.Path) -> None:
    text = (bundles_root / "demo-analyst/AGENTS.md").read_text()
    fm, body = split_frontmatter(text)
    assert fm["name"] == "demo-analyst"
    assert "demo-analyst" in body


def test_load_bundle_tools_allowlist(bundles_root: pathlib.Path) -> None:
    b = load_bundle(bundles_root / "taxi-analyst")
    assert "run_sql_readonly" in b.tool_names
    assert len(b.runtime.test_plan) == 3
    assert b.manifest.raw.get("output") == "output.py:TaxiReport"


def test_taxi_report_structure() -> None:
    plan = [SqlPlanStep("a", "T", "SELECT 1", 1)]
    results = [{"state": "SUCCEEDED", "columns": ["hora", "corridas", "tarifa_media"], "rows": [[0, 10, 5.0]]}]
    md, data = build_taxi_report("task", "Title", plan, results)
    assert md.startswith("# Title")
    assert data["queries"][0]["name"] == "a"


def test_tool_policy() -> None:
    policy = ToolPolicy(bundle_tools=frozenset({"get_time"}), max_sql_calls=3)
    assert make_prepare_tools(policy) is not None
    assert policy.max_sql_calls == 3