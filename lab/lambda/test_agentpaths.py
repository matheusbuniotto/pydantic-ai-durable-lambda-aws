"""Testes unitários do pacote agentpaths (sem AWS, sem tokens)."""
from __future__ import annotations

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from agentpaths.bundle import load_bundle, split_frontmatter
from agentpaths.memory_seed import load_memory_seed
from agentpaths.permissions import ToolPolicy, make_prepare_tools
from agentpaths.taxi_report import build_taxi_report
from agentpaths.types import TestSqlPlanStep

ROOT = pathlib.Path(__file__).resolve().parent.parent / "bundle"


def test_split_frontmatter_demo():
    text = (ROOT / "demo-analyst/AGENTS.md").read_text()
    fm, body = split_frontmatter(text)
    assert fm["name"] == "demo-analyst"
    assert "demo-analyst" in body


def test_load_bundle_tools_allowlist():
    b = load_bundle(ROOT / "taxi-analyst")
    assert "run_sql_readonly" in b.manifest.tools
    assert "write_report_s3" in b.manifest.tools
    assert len(b.runtime.test_plan) == 3


def test_memory_seed_from_demo():
    b = load_bundle(ROOT / "demo-analyst")
    seed = load_memory_seed(b.root, b.manifest.memory_file)
    assert "<memory_bundle>" in seed


def test_taxi_report_structure():
    plan = [
        TestSqlPlanStep("a", "T", "SELECT 1", 1),
    ]
    results = [{"state": "SUCCEEDED", "columns": ["hora", "corridas", "tarifa_media"], "rows": [[0, 10, 5.0]]}]
    md, data = build_taxi_report("task", "Title", plan, results)
    assert md.startswith("# Title")
    assert data["queries"][0]["name"] == "a"


def test_tool_policy():
    policy = ToolPolicy(allowed=frozenset({"get_time"}), require_approval=frozenset({"get_time"}))
    assert make_prepare_tools(policy) is not None
    assert "get_time" in policy.allowed


if __name__ == "__main__":
    test_split_frontmatter_demo()
    test_load_bundle_tools_allowlist()
    test_memory_seed_from_demo()
    test_taxi_report_structure()
    test_tool_policy()
    print("test_agentpaths: ok")