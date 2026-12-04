"""OPCIONAL (manual): roda o taxi-analyst local contra o Databricks REAL (3 SELECTs agregados, liga o warehouse Free) com S3 mockado (moto).
Precisa de DATABRICKS_TOKEN (PAT) e DATABRICKS_WAREHOUSE_ID no ambiente. Uso: python lambda/test_taxi_real.py"""
import json, os, pathlib, sys
sys.path.insert(0, os.path.dirname(__file__))
HERE = pathlib.Path(__file__).resolve().parent
os.environ.update(PYDANTIC_AI_NO_BANNER="1", AWS_ACCESS_KEY_ID="testing", AWS_SECRET_ACCESS_KEY="testing", AWS_SESSION_TOKEN="testing",
                  AWS_DEFAULT_REGION="us-east-2", BUNDLE_ROOT=str(HERE.parent / "bundle"), REPORT_BUCKET="agent-paths-182313261298-use2",
                  DATABRICKS_HOST=os.environ.get("DATABRICKS_HOST", "https://dbc-562d9321-2592.cloud.databricks.com"), DATABRICKS_AUTH_MODE="pat")
os.environ.pop("BUNDLE_BUCKET", None)
assert os.environ.get("DATABRICKS_TOKEN") and os.environ.get("DATABRICKS_WAREHOUSE_ID"), "defina DATABRICKS_TOKEN e DATABRICKS_WAREHOUSE_ID"
import boto3
from moto import mock_aws
from aws_durable_execution_sdk_python_testing import DurableFunctionTestRunner
with mock_aws():
    s3 = boto3.client("s3"); s3.create_bucket(Bucket="agent-paths-182313261298-use2", CreateBucketConfiguration={"LocationConstraint": "us-east-2"})
    import handler
    with DurableFunctionTestRunner(handler=handler.handler) as runner:
        res = runner.run(input={"agent": "taxi-analyst", "task": "Qual o padrão de demanda e de tarifa por hora do dia e por distância?"}, execution_timeout=120)
    print("status:", res.status); out = json.loads(res.result); print("saída:", out["output"])
    key = f"outputs/taxi-analyst/{out['execution']}/report.md"
    body = s3.get_object(Bucket="agent-paths-182313261298-use2", Key=key)["Body"].read().decode()
    (HERE.parent / "checks/exemplo-report-real.md").write_text(body); print("ok ->", "checks/exemplo-report-real.md")
