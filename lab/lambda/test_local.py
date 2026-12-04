"""Teste local do handler durável com o emulador oficial (aws-durable-execution-sdk-python-testing).
Nenhuma chamada AWS, nenhum token (TestModel/FunctionModel), Databricks FALSO em 127.0.0.1.
Uso: python lambda/test_local.py"""
import os, sys
sys.path.insert(0, os.path.dirname(__file__))
os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")
HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["BUNDLE_ROOT"] = os.path.join(HERE, "..", "bundle")
from fake_databricks import FakeDatabricks
fake = FakeDatabricks()
os.environ.update(DATABRICKS_HOST=fake.url, DATABRICKS_ALLOW_HTTP="1", DATABRICKS_WAREHOUSE_ID="wh123",
                  DATABRICKS_TOKEN="pat-fake-secret", DATABRICKS_SSM_PREFIX="/agent-paths/databricks")
from aws_durable_execution_sdk_python_testing import DurableFunctionTestRunner
import handler

handler._REGISTRY._cache.clear()
bad = 0
def run(label, event, expect_in=None, expect_status="SUCCEEDED"):
    global bad
    with DurableFunctionTestRunner(handler=handler.handler) as runner:
        res = runner.run(input=event, execution_timeout=60)
    ok = str(res.status).endswith(expect_status) and (expect_in is None or expect_in in str(res.result))
    bad += not ok
    print(("PASS" if ok else "FAIL"), label, "|", res.status)
    print("   out:", str(res.result)[:330])
    print("   ops:", [str(getattr(o, "name", None)).replace("databricks-analyst__", "").replace("demo-analyst__", "") for o in res.operations])

run("demo-analyst (TestModel + get_time)", {"agent": "demo-analyst", "prompt": "Que horas são?"}, "get_time")
n = len(fake.statements)
run("databricks-analyst, SQL do evento", {"agent": "databricks-analyst", "sql": "SELECT current_date() AS hoje", "limit": 5}, "RESUMO")
print("   databricks falso recebeu:", len(fake.statements) - n, "statement(s); último contém LIMIT 5:", "LIMIT 5" in fake.statements[-1]["statement"])
bad += not (len(fake.statements) - n == 1 and "LIMIT 5" in fake.statements[-1]["statement"])
run("databricks-analyst, SQL padrão", {"agent": "databricks-analyst"}, "RESUMO")
n = len(fake.statements)
run("databricks-analyst, DROP é recusado pelo guard", {"agent": "databricks-analyst", "sql": "DROP TABLE x"}, "REJECTED")
bad += not (len(fake.statements) == n)
print("   DROP não chegou ao Databricks:", len(fake.statements) == n)
run("agente fora da lista", {"agent": "../../etc"}, None, "FAILED")
fake.close()
print("\nRESULTADO:", "tudo ok" if not bad else f"{bad} falha(s)"); sys.exit(1 if bad else 0)
