"""Testes locais do taxi-analyst: write_report_s3 com S3 MOCKADO (moto) e Databricks FALSO. Sem AWS, sem token.
Uso: python lambda/test_taxi.py"""
import json, os, pathlib, re, sys
sys.path.insert(0, os.path.dirname(__file__))
os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")
HERE = pathlib.Path(__file__).resolve().parent
os.environ.update(AWS_ACCESS_KEY_ID="testing", AWS_SECRET_ACCESS_KEY="testing", AWS_SESSION_TOKEN="testing", AWS_DEFAULT_REGION="us-east-2")
os.environ["BUNDLE_ROOT"] = str(HERE.parent / "bundle")
BUCKET = "agent-paths-182313261298-use2"
os.environ.update(BUNDLE_BUCKET="", DATABRICKS_ALLOW_HTTP="1", DATABRICKS_WAREHOUSE_ID="wh123", DATABRICKS_TOKEN="pat-fake-secret", DATABRICKS_AUTH_MODE="pat")
del os.environ["BUNDLE_BUCKET"]          # o handler lê o bundle do disco; o bucket de saída vem de REPORT_BUCKET
os.environ["REPORT_BUCKET"] = BUCKET

import boto3, importlib.util
from moto import mock_aws
from fake_databricks import FakeDatabricks

ok = fail = 0
def check(name, cond):
    global ok, fail
    ok += bool(cond); fail += (not cond); print(("PASS " if cond else "FAIL ") + name)

def load(path, name):
    s = importlib.util.spec_from_file_location(name, path); m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m

B = HERE.parent / "bundle"
check("schemas de SQL existem nos bundles taxi e databricks",
      (B / "taxi-analyst/tools/run_sql_readonly.json").is_file() and (B / "databricks-analyst/tools/run_sql_readonly.json").is_file())
import importlib

w = importlib.import_module("agentpaths.toolsets_impl.write_report_s3")
rsr = importlib.import_module("agentpaths.toolsets_impl.sql_readonly")

with mock_aws():
    s3 = boto3.client("s3"); s3.create_bucket(Bucket=BUCKET, CreateBucketConfiguration={"LocationConstraint": "us-east-2"})
    os.environ.update(AGENTPATHS_AGENT="taxi-analyst", AGENTPATHS_EXECUTION_NAME="exec-001")
    r = w.write_report_s3("Meu Relatório: teste!", "# oi\n", json.dumps({"a": 1}))
    check("grava report.md e data.json na chave fixa", r["report"] == f"s3://{BUCKET}/outputs/taxi-analyst/exec-001/report.md" and r["data"].endswith("/exec-001/data.json") and r["state"] == "WRITTEN")
    h = s3.head_object(Bucket=BUCKET, Key="outputs/taxi-analyst/exec-001/report.md")
    check("SSE-S3 (AES256)", h["ServerSideEncryption"] == "AES256")
    check("título sanitizado vai em metadata", h["Metadata"]["report-name"] == "Meu Relat_rio_ teste_")
    tags = {t["Key"]: t["Value"] for t in s3.get_object_tagging(Bucket=BUCKET, Key="outputs/taxi-analyst/exec-001/report.md")["TagSet"]}
    check("tags owner/lab/project", tags == {"owner": "matheus", "lab": "agent-paths", "project": "agent-paths"})
    acl = s3.get_object_acl(Bucket=BUCKET, Key="outputs/taxi-analyst/exec-001/report.md")
    check("sem ACL pública", not [g for g in acl["Grants"] if "AllUsers" in str(g["Grantee"].get("URI", "")) or "AuthenticatedUsers" in str(g["Grantee"].get("URI", ""))])
    r2 = w.write_report_s3("outro título", "# oi\n", json.dumps({"a": 1}))
    keys = sorted(o["Key"] for o in s3.list_objects_v2(Bucket=BUCKET)["Contents"])
    check("replay/repetição é idempotente (mesma chave, 2 objetos no total)", keys == ["outputs/taxi-analyst/exec-001/data.json", "outputs/taxi-analyst/exec-001/report.md"])
    os.environ["AGENTPATHS_EXECUTION_NAME"] = "../../agents/x; rm -rf /"
    r = w.write_report_s3("t", "# x")
    check("execution_name malicioso sanitizado, sempre sob outputs/<agente>/", re.fullmatch(r"s3://[^/]+/outputs/taxi-analyst/[A-Za-z0-9._-]+/report.md", r["report"]) and ".." not in r["report"])
    os.environ["AGENTPATHS_EXECUTION_NAME"] = "exec-002"
    check("data_json inválido é recusado e nada é gravado", w.write_report_s3("t", "# x", "{nao e json")["state"] == "REJECTED" and not [o for o in s3.list_objects_v2(Bucket=BUCKET, Prefix="outputs/taxi-analyst/exec-002/").get("Contents", [])])
    check("conteúdo vazio recusado", w.write_report_s3("t", "   ")["state"] == "REJECTED")
    check("md grande demais recusado", w.write_report_s3("t", "x" * 200_001)["state"] == "REJECTED")
    del os.environ["AGENTPATHS_AGENT"]
    try: w.write_report_s3("t", "# x"); check("sem contexto do handler levanta erro", False)
    except RuntimeError: check("sem contexto do handler levanta erro", True)

    # ---- handler completo (emulador durável) + Databricks falso com dados sintéticos
    def respond(body):
        q = body["statement"]
        if "hour(tpep_pickup_datetime)" in q:
            return ["hora", "corridas", "tarifa_media"], [[h, 400 + (h * 37) % 600, round(10 + (h % 7) * 0.9, 2)] for h in range(24)]
        if "CASE WHEN trip_distance" in q:
            return ["faixa", "corridas", "dist_media_mi", "tarifa_media", "tarifa_mediana"], [["1) <1 mi", 6000, 0.6, 5.9, 5.5], ["2) 1-3 mi", 9000, 1.8, 9.4, 8.5], ["3) 3-6 mi", 4500, 4.2, 16.3, 15.5], ["4) 6-10 mi", 1700, 7.9, 25.8, 25.0], ["5) 10+ mi", 700, 14.2, 41.1, 38.5]]
        return ["pickup_zip", "corridas", "tarifa_media", "dist_media_mi"], [[10000 + i, 900 - i * 70, 12.5 + i * 0.3, 2.5 + i * 0.1] for i in range(10)]
    fake = FakeDatabricks(responder=respond); os.environ["DATABRICKS_HOST"] = fake.url
    from aws_durable_execution_sdk_python_testing import DurableFunctionTestRunner
    import handler

    handler._REGISTRY._cache.clear()
    with DurableFunctionTestRunner(handler=handler.handler) as runner:
        res = runner.run(input={"agent": "taxi-analyst", "task": "Qual o padrão de demanda e tarifa por hora e distância?"}, execution_timeout=60)
    ops = [str(getattr(o, "name", "")).replace("taxi-analyst__", "") for o in res.operations]
    check("execução SUCCEEDED", str(res.status).endswith("SUCCEEDED"))
    check("passos: 3 SQLs + write_report_s3 (7 steps com os 4 pedidos do modelo)", sum("call_tool:run_sql_readonly" in o for o in ops) == 3 and sum("call_tool:write_report_s3" in o for o in ops) == 1)
    check("3 statements chegaram ao Databricks falso, todos embrulhados com LIMIT", len(fake.statements) == 3 and all("LIMIT" in b["statement"] for b in fake.statements))
    out = json.loads(res.result) if isinstance(res.result, str) else res.result
    print("   saída:", out.get("output_schema"), out["output"], "| execução:", out["execution"])
    check("saída estruturada TaxiReport", out.get("output_schema") == "TaxiReport" and isinstance(out["output"], dict))
    check("report_s3_key na saída estruturada", "report_s3_key" in out["output"])
    ex = out["execution"]
    key = f"outputs/taxi-analyst/{ex}/report.md"
    body = s3.get_object(Bucket=BUCKET, Key=key)["Body"].read().decode()
    data = json.loads(s3.get_object(Bucket=BUCKET, Key=f"outputs/taxi-analyst/{ex}/data.json")["Body"].read())
    check("report.md gravado sob outputs/taxi-analyst/<execução>/", "## Resumo" in body and "## Consultas usadas" in body and "## Limitações" in body)
    check("data.json com as 3 consultas", [q["name"] for q in data["queries"]] == ["corridas_por_hora", "tarifa_por_faixa_distancia", "top_zonas_pickup"])
    check("token não vazou para o relatório", "pat-fake-secret" not in body and "pat-fake-secret" not in json.dumps(data))
    pathlib.Path(HERE.parent / "checks").mkdir(exist_ok=True)
    (HERE.parent / "checks/exemplo-report-fake.md").write_text(body)
    # guard: allowlist de schema do taxi (outro schema é recusado antes da rede)
    t = rsr
    os.environ["DATABRICKS_ALLOWED_SCHEMAS"] = "samples.nyctaxi"
    n = len(fake.statements)
    check("allowlist samples.nyctaxi recusa samples.bakehouse", t.run_sql_readonly("SELECT * FROM samples.bakehouse.sales_customers")["state"] == "REJECTED" and len(fake.statements) == n)
    check("allowlist aceita samples.nyctaxi.trips", t.run_sql_readonly("SELECT count(*) FROM samples.nyctaxi.trips")["state"] == "SUCCEEDED")
    # agentes coexistem no mesmo container: a config da tool é por agente
    with DurableFunctionTestRunner(handler=handler.handler) as runner:
        res2 = runner.run(input={"agent": "databricks-analyst", "sql": "SELECT * FROM samples.bakehouse.sales_customers"}, execution_timeout=60)
    check("databricks-analyst no mesmo processo mantém a allowlist bakehouse (não herda a do taxi)", "REJECTED" not in str(res2.result))
    fake.close()
# nome da execução a partir do ARN no formato REAL do Lambda durable (observado em list-durable-executions-by-function)
class _S: durable_execution_arn = "arn:aws:lambda:us-east-2:182313261298:function:agentpaths-durable:2/durable-execution/taxi-001/0ad68e2c-0a74-3318-93d9-d027a4580ff5"
class _C: state = _S()
check("nome da execução extraído do ARN real", handler.execution_name(_C()) == "taxi-001")
check("fallback seguro quando o ARN é inesperado", handler.execution_name(object()) == "local")
print(f"\n{ok} ok, {fail} falhas"); sys.exit(1 if fail else 0)
