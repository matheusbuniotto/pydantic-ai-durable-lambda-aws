"""Testes de output.py opcional e serialização estruturada."""
from __future__ import annotations

import asyncio
import json
import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from pydantic import BaseModel
from pydantic_ai.models.test import TestModel

from agentpaths.bundle import load_bundle
from agentpaths.context import bind_session
from agentpaths.output_schema import OutputSchemaError, load_output_model
from agentpaths.runner import build_agent, build_run_result, usage_limits_from_manifest

ROOT = pathlib.Path(__file__).resolve().parent.parent / "bundle"

ok = fail = 0


def check(name: str, cond: bool) -> None:
    global ok, fail
    ok += bool(cond)
    fail += int(not cond)
    print(("PASS " if cond else "FAIL ") + name)


def test_demo_str_output() -> None:
    b = load_bundle(ROOT / "demo-analyst")
    check("demo-analyst sem output.py", load_output_model(b) is None)
    agent = build_agent(b, "test", None)
    bind_session(event={"prompt": "oi"}, agent_name="demo-analyst", execution_name="t1", tool_env={})

    async def run() -> None:
        cached = type("C", (), {"bundle": b, "agent": agent, "tool_env": {}, "output_schema_name": None})()
        out = await build_run_result(
            cached=cached,  # type: ignore[arg-type]
            prompt="Que horas são?",
            execution="t1",
            usage_limits=usage_limits_from_manifest(b),
            timeout_s=None,
        )
        check("sem schema: output_schema ausente", "output_schema" not in out)
        check("sem schema: output é str ou serializável", isinstance(out["output"], str))

    asyncio.run(run())


def test_taxi_loads_taxi_report() -> None:
    b = load_bundle(ROOT / "taxi-analyst")
    loaded = load_output_model(b)
    check("taxi-analyst carrega TaxiReport", loaded is not None and loaded[1] == "TaxiReport")
    if loaded:
        check("TaxiReport é BaseModel", issubclass(loaded[0], BaseModel))


def test_invalid_output_py() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        (root / "AGENTS.md").write_text(
            "---\nname: bad-agent\ntoolsets: []\noutput: output.py:NotAModel\n---\nbody\n",
            encoding="utf-8",
        )
        (root / "runtimes").mkdir()
        (root / "runtimes" / "lambda.yaml").write_text(
            "region: us-east-2\nmodel_map:\n  test: test\n", encoding="utf-8"
        )
        (root / "output.py").write_text("NotAModel = 42\n", encoding="utf-8")
        b = load_bundle(root)
        try:
            load_output_model(b)
            check("output.py inválido levanta erro", False)
        except OutputSchemaError as e:
            check("output.py inválido levanta erro claro", "BaseModel" in str(e))


if __name__ == "__main__":
    test_demo_str_output()
    test_taxi_loads_taxi_report()
    test_invalid_output_py()
    print(f"\n{ok} ok, {fail} falhas")
    sys.exit(1 if fail else 0)