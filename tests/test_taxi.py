"""Integração taxi-analyst: S3 (moto), Databricks falso, handler durável."""
from __future__ import annotations

import json
import os
import pathlib
import re

import boto3
import pytest
from aws_durable_execution_sdk_python_testing import DurableFunctionTestRunner
from moto import mock_aws

from agent.execution import execution_name
from agent.handlers import lambda_handler as handler_mod
from agent.toolsets import sql_readonly as rsr
from agent.toolsets import write_report_s3 as w
from tests.support.fake_databricks import FakeDatabricks

BUCKET = "agent-paths-182313261298-use2"


@pytest.fixture
def taxi_s3_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_SESSION_TOKEN", "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-2")
    monkeypatch.setenv("REPORT_BUCKET", BUCKET)
    monkeypatch.delenv("BUNDLE_BUCKET", raising=False)
    monkeypatch.setenv("DATABRICKS_ALLOW_HTTP", "1")
    monkeypatch.setenv("DATABRICKS_WAREHOUSE_ID", "wh123")
    monkeypatch.setenv("DATABRICKS_TOKEN", "pat-fake-secret")
    monkeypatch.setenv("DATABRICKS_AUTH_MODE", "pat")


def test_sql_schemas_exist(bundles_root: pathlib.Path) -> None:
    assert (bundles_root / "taxi-analyst/tools/run_sql_readonly.json").is_file()
    assert (bundles_root / "databricks-analyst/tools/run_sql_readonly.json").is_file()


@mock_aws
def test_write_report_s3_tool(taxi_s3_env, bundles_root: pathlib.Path) -> None:
    s3 = boto3.client("s3")
    s3.create_bucket(Bucket=BUCKET, CreateBucketConfiguration={"LocationConstraint": "us-east-2"})
    os.environ.update(AGENTPATHS_AGENT="taxi-analyst", AGENTPATHS_EXECUTION_NAME="exec-001")
    r = w.write_report_s3("Meu Relatório: teste!", "# oi\n", json.dumps({"a": 1}))
    assert r["report"] == f"s3://{BUCKET}/outputs/taxi-analyst/exec-001/report.md"
    assert r["data"].endswith("/exec-001/data.json") and r["state"] == "WRITTEN"
    h = s3.head_object(Bucket=BUCKET, Key="outputs/taxi-analyst/exec-001/report.md")
    assert h["ServerSideEncryption"] == "AES256"
    assert h["Metadata"]["report-name"] == "Meu Relat_rio_ teste_"
    tags = {
        t["Key"]: t["Value"]
        for t in s3.get_object_tagging(Bucket=BUCKET, Key="outputs/taxi-analyst/exec-001/report.md")["TagSet"]
    }
    assert tags == {"owner": "matheus", "lab": "agent-paths", "project": "agent-paths"}
    acl = s3.get_object_acl(Bucket=BUCKET, Key="outputs/taxi-analyst/exec-001/report.md")
    assert not [
        g
        for g in acl["Grants"]
        if "AllUsers" in str(g["Grantee"].get("URI", "")) or "AuthenticatedUsers" in str(g["Grantee"].get("URI", ""))
    ]
    w.write_report_s3("outro título", "# oi\n", json.dumps({"a": 1}))
    keys = sorted(o["Key"] for o in s3.list_objects_v2(Bucket=BUCKET)["Contents"])
    assert keys == ["outputs/taxi-analyst/exec-001/data.json", "outputs/taxi-analyst/exec-001/report.md"]
    os.environ["AGENTPATHS_EXECUTION_NAME"] = "../../agents/x; rm -rf /"
    r = w.write_report_s3("t", "# x")
    assert re.fullmatch(r"s3://[^/]+/outputs/taxi-analyst/[A-Za-z0-9._-]+/report.md", r["report"])
    assert ".." not in r["report"]
    os.environ["AGENTPATHS_EXECUTION_NAME"] = "exec-002"
    assert w.write_report_s3("t", "# x", "{nao e json")["state"] == "REJECTED"
    assert not s3.list_objects_v2(Bucket=BUCKET, Prefix="outputs/taxi-analyst/exec-002/").get("Contents", [])
    assert w.write_report_s3("t", "   ")["state"] == "REJECTED"
    assert w.write_report_s3("t", "x" * 200_001)["state"] == "REJECTED"
    del os.environ["AGENTPATHS_AGENT"]
    with pytest.raises(RuntimeError):
        w.write_report_s3("t", "# x")


@mock_aws
def test_taxi_handler_end_to_end(taxi_s3_env, clear_agent_registry, bundles_root: pathlib.Path) -> None:
    s3 = boto3.client("s3")
    s3.create_bucket(Bucket=BUCKET, CreateBucketConfiguration={"LocationConstraint": "us-east-2"})

    def respond(body: dict):
        q = body["statement"]
        if "hour(tpep_pickup_datetime)" in q:
            return ["hora", "corridas", "tarifa_media"], [
                [h, 400 + (h * 37) % 600, round(10 + (h % 7) * 0.9, 2)] for h in range(24)
            ]
        if "CASE WHEN trip_distance" in q:
            return ["faixa", "corridas", "dist_media_mi", "tarifa_media", "tarifa_mediana"], [
                ["1) <1 mi", 6000, 0.6, 5.9, 5.5],
                ["2) 1-3 mi", 9000, 1.8, 9.4, 8.5],
                ["3) 3-6 mi", 4500, 4.2, 16.3, 15.5],
                ["4) 6-10 mi", 1700, 7.9, 25.8, 25.0],
                ["5) 10+ mi", 700, 14.2, 41.1, 38.5],
            ]
        return ["pickup_zip", "corridas", "tarifa_media", "dist_media_mi"], [
            [10000 + i, 900 - i * 70, 12.5 + i * 0.3, 2.5 + i * 0.1] for i in range(10)
        ]

    fake = FakeDatabricks(responder=respond)
    os.environ["DATABRICKS_HOST"] = fake.url
    with DurableFunctionTestRunner(handler=handler_mod.handler) as runner:
        res = runner.run(
            input={"agent": "taxi-analyst", "task": "Qual o padrão de demanda e tarifa por hora e distância?"},
            execution_timeout=60,
        )
    ops = [str(getattr(o, "name", "")).replace("taxi-analyst__", "") for o in res.operations]
    assert str(res.status).endswith("SUCCEEDED")
    assert sum("call_tool:run_sql_readonly" in o for o in ops) == 3
    assert sum("call_tool:write_report_s3" in o for o in ops) == 1
    assert len(fake.statements) == 3 and all("LIMIT" in b["statement"] for b in fake.statements)
    out = json.loads(res.result) if isinstance(res.result, str) else res.result
    assert out.get("output_schema") == "TaxiReport" and isinstance(out["output"], dict)
    assert "report_s3_key" in out["output"]
    ex = out["execution"]
    body = s3.get_object(Bucket=BUCKET, Key=f"outputs/taxi-analyst/{ex}/report.md")["Body"].read().decode()
    data = json.loads(s3.get_object(Bucket=BUCKET, Key=f"outputs/taxi-analyst/{ex}/data.json")["Body"].read())
    assert "## Resumo" in body and "## Consultas usadas" in body and "## Limitações" in body
    assert [q["name"] for q in data["queries"]] == [
        "corridas_por_hora",
        "tarifa_por_faixa_distancia",
        "top_zonas_pickup",
    ]
    assert "pat-fake-secret" not in body and "pat-fake-secret" not in json.dumps(data)
    fake.close()


@mock_aws
def test_sql_allowlist_per_agent(taxi_s3_env, clear_agent_registry) -> None:
    boto3.client("s3").create_bucket(
        Bucket=BUCKET, CreateBucketConfiguration={"LocationConstraint": "us-east-2"}
    )

    def respond(body: dict):
        return ["n"], [[1]]

    fake = FakeDatabricks(responder=respond)
    os.environ["DATABRICKS_HOST"] = fake.url
    os.environ["DATABRICKS_ALLOWED_SCHEMAS"] = "samples.nyctaxi"
    n = len(fake.statements)
    assert rsr.run_sql_readonly("SELECT * FROM samples.bakehouse.sales_customers")["state"] == "REJECTED"
    assert len(fake.statements) == n
    assert rsr.run_sql_readonly("SELECT count(*) FROM samples.nyctaxi.trips")["state"] == "SUCCEEDED"
    with DurableFunctionTestRunner(handler=handler_mod.handler) as runner:
        res2 = runner.run(
            input={"agent": "databricks-analyst", "sql": "SELECT * FROM samples.bakehouse.sales_customers"},
            execution_timeout=60,
        )
    assert "REJECTED" not in str(res2.result)
    fake.close()


def test_execution_name_from_arn() -> None:
    class _S:
        durable_execution_arn = (
            "arn:aws:lambda:us-east-2:182313261298:function:agentpaths-durable:2"
            "/durable-execution/taxi-001/0ad68e2c-0a74-3318-93d9-d027a4580ff5"
        )

    class _C:
        state = _S()

    assert execution_name(_C()) == "taxi-001"
    assert execution_name(object()) == "local"