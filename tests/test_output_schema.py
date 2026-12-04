"""output.py opcional e serialização estruturada."""
from __future__ import annotations

import asyncio
import pathlib
import tempfile

import pytest
from pydantic import BaseModel

from agent.bundle import load_bundle
from agent.context import bind_session
from agent.output_schema import OutputSchemaError, load_output_model
from agent.runtime.runner import CachedAgent, build_agent, build_run_result, usage_limits_from_manifest


def test_demo_str_output(bundles_root: pathlib.Path) -> None:
    b = load_bundle(bundles_root / "demo-analyst")
    assert load_output_model(b) is None
    agent = build_agent(b, "test", None)
    bind_session(event={"prompt": "oi"}, agent_name="demo-analyst", execution_name="t1", tool_env={})

    async def run() -> dict:
        cached = CachedAgent(bundle=b, agent=agent, tool_env={}, output_schema_name=None)
        return await build_run_result(
            cached=cached,
            prompt="Que horas são?",
            execution="t1",
            usage_limits=usage_limits_from_manifest(b),
            timeout_s=None,
        )

    out = asyncio.run(run())
    assert "output_schema" not in out
    assert isinstance(out["output"], str)


def test_taxi_loads_taxi_report(bundles_root: pathlib.Path) -> None:
    b = load_bundle(bundles_root / "taxi-analyst")
    loaded = load_output_model(b)
    assert loaded is not None and loaded[1] == "TaxiReport"
    assert issubclass(loaded[0], BaseModel)


def test_invalid_output_py() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        (root / "AGENTS.md").write_text(
            "---\nname: bad-agent\ntoolsets: []\noutput: output.py:NotAModel\n---\nbody\n",
            encoding="utf-8",
        )
        (root / "runtimes").mkdir()
        (root / "runtimes" / "lambda.yaml").write_text(
            "region: us-east-2\nmodel_map:\n  test: test\n",
            encoding="utf-8",
        )
        (root / "output.py").write_text("NotAModel = 42\n", encoding="utf-8")
        b = load_bundle(root)
        with pytest.raises(OutputSchemaError, match="BaseModel"):
            load_output_model(b)