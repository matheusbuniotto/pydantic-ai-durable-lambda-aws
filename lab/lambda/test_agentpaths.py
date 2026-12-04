"""Testes unitários do pacote agentpaths (sem AWS, sem tokens)."""
from __future__ import annotations

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from agentpaths.bundle import load_bundle, split_frontmatter
from agentpaths.permissions import ToolPolicy, make_prepare_tools
from agentpaths.taxi_report import build_taxi_report
from agentpaths.types import SqlPlanStep

ROOT = pathlib.Path(__file__).resolve().parent.parent / "bundle"


def test_split_frontmatter_demo() -> None:
    text = (ROOT / "demo-analyst/AGENTS.md").read_text()
    fm, body = split_frontmatter(text)
    assert fm["name"] == "demo-analyst"
    assert "demo-analyst" in body


def test_load_bundle_tools_allowlist() -> None:
    b = load_bundle(ROOT / "taxi-analyst")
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


if __name__ == "__main__":
    test_split_frontmatter_demo()
    test_load_bundle_tools_allowlist()
    test_taxi_report_structure()
    test_tool_policy()
    print("test_agentpaths: ok")