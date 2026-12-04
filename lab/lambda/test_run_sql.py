"""Testes locais da tool run_sql_readonly: guard + chamadas HTTP contra um Databricks FALSO. Sem AWS, sem token real.
Uso: python lambda/test_run_sql.py"""
import importlib.util, os, pathlib, sys
sys.path.insert(0, os.path.dirname(__file__))
from fake_databricks import FakeDatabricks

p = pathlib.Path(__file__).resolve().parent.parent / "bundle/databricks-analyst/tools/python/run_sql_readonly.py"
spec = importlib.util.spec_from_file_location("rsr", p); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)

ok = fail = 0
def check(name, cond):
    global ok, fail
    ok += cond; fail += (not cond); print(("PASS " if cond else "FAIL ") + name)

# ---- guard
def rejects(sql, allowed=()):
    try: m.validate(sql, 10, allowed); return False
    except m.GuardError: return True
for bad in ["DROP TABLE a", "DELETE FROM a", "INSERT INTO a VALUES (1)", "UPDATE a SET x=1", "CREATE TABLE a (x int)",
            "SELECT 1; SELECT 2", "SELECT 1;", "SELECT 1; DROP TABLE a", "WITH x AS (SELECT 1) DELETE FROM a", "MERGE INTO a USING b ON 1=1",
            "SET spark.x=1", "USE catalog x", "COPY INTO a FROM 's3://x'", "SELECT * FROM read_files('s3://x')", "SELECT ai_query('m','x')",
            "/* x */ DROP TABLE a", "-- c\nDROP TABLE a", "SELECT 1 /* ; */ ; DROP TABLE a", "", "   ", "EXPLAIN SELECT 1", "GRANT ALL ON a TO b",
            "SELECT * FROM a INTO b", "OPTIMIZE a", "VACUUM a", "CALL p()"]:
    check(f"guard recusa: {bad[:40]!r}", rejects(bad))
for good, kind in [("select 1", "wrap"), ("WITH x AS (SELECT 1 AS a) SELECT * FROM x", "wrap"), ("SHOW TABLES IN samples.bakehouse", "raw"),
                   ("DESCRIBE samples.bakehouse.sales_transactions", "raw"), ("SELECT 'a;b' AS s, update_time FROM t", "wrap"),
                   ("SELECT replace(name,'a','b') FROM t", "wrap"), ("SELECT x FROM t ORDER BY x DESC", "wrap"), ("SELECT 1 -- DROP TABLE x", "wrap")]:
    try:
        out, lim = m.validate(good, 10); check(f"guard aceita: {good[:40]!r}", out.startswith("SELECT * FROM (") if kind == "wrap" else out == good)
    except m.GuardError as e:
        check(f"guard aceita: {good[:40]!r} ({e})", False)
check("LIMIT forçado e clamp ao teto", m.validate("select 1", 10_000)[1] == 200 and m.validate("select 1", 0)[1] == 100 and "LIMIT 7" in m.validate("select 1", 7)[0])
check("allowlist aceita tabela do schema", not rejects("SELECT * FROM samples.bakehouse.sales_transactions t JOIN `samples`.`bakehouse`.sales_customers c ON 1=1", ("samples.bakehouse",)))
check("allowlist aceita CTE", not rejects("WITH x AS (SELECT * FROM samples.bakehouse.a) SELECT * FROM x", ("samples.bakehouse",)))
check("allowlist recusa outro catálogo", rejects("SELECT * FROM main.default.t", ("samples.bakehouse",)))
check("allowlist recusa nome curto", rejects("SELECT * FROM t", ("samples.bakehouse",)))
check("allowlist recusa função de tabela", rejects("SELECT * FROM range(10)", ("samples.bakehouse",)))

# ---- HTTP (servidor falso)
os.environ.update(DATABRICKS_ALLOW_HTTP="1", DATABRICKS_WAREHOUSE_ID="wh123", DATABRICKS_TOKEN="pat-fake-secret", DATABRICKS_AUTH_MODE="pat")
f = FakeDatabricks(); os.environ["DATABRICKS_HOST"] = f.url
r = m.run_sql_readonly("SELECT current_date() AS hoje", 5)
b = f.statements[-1]
check("POST statements: wait_timeout/INLINE/JSON_ARRAY/CANCEL", b["wait_timeout"] == "30s" and b["disposition"] == "INLINE" and b["format"] == "JSON_ARRAY" and b["on_wait_timeout"] == "CANCEL")
check("statement embrulhado com LIMIT 5 e row_limit 5", "LIMIT 5" in b["statement"] and b["row_limit"] == 5 and b["warehouse_id"] == "wh123")
check("Authorization Bearer enviado", f.auth_headers[-1] == "Bearer pat-fake-secret")
check("resultado SUCCEEDED, cardNumber removida", r["state"] == "SUCCEEDED" and r["columns"] == ["hoje", "n"] and r["rows"][0] == ["2026-12-03", "1"] and r["redacted_columns"] == ["cardNumber"])
check("token não aparece no resultado", "pat-fake-secret" not in str(r) and "4111" not in str(r))
n = len(f.statements)
r = m.run_sql_readonly("DROP TABLE x"); check("REJECTED não chama o Databricks", r["state"] == "REJECTED" and len(f.statements) == n)
r = m.run_sql_readonly("SHOW TABLES IN samples.bakehouse", 50); check("SHOW vai sem wrapper", f.statements[-1]["statement"] == "SHOW TABLES IN samples.bakehouse")
os.environ["DATABRICKS_ALLOWED_SCHEMAS"] = "samples.bakehouse"
r = m.run_sql_readonly("SELECT * FROM main.x.y"); check("allowlist por env recusa", r["state"] == "REJECTED")
del os.environ["DATABRICKS_ALLOWED_SCHEMAS"]
for mode, expect in [("failed", "FAILED"), ("canceled", "CANCELED")]:
    f.mode = mode; r = m.run_sql_readonly("SELECT 1"); check(f"estado {mode} volta ao modelo", r["state"] == expect)
for mode in ("401", "500"):
    f.mode = mode
    try: m.run_sql_readonly("SELECT 1"); check(f"HTTP {mode} levanta (o step durável tenta de novo)", False)
    except RuntimeError as e: check(f"HTTP {mode} levanta sem eco de segredo", "pat-fake-secret" not in str(e))
# m2m
f.mode = "ok"; del os.environ["DATABRICKS_TOKEN"]; os.environ.update(DATABRICKS_AUTH_MODE="m2m", DATABRICKS_CLIENT_ID="cid", DATABRICKS_CLIENT_SECRET="csec")
r = m.run_sql_readonly("SELECT 1"); r = m.run_sql_readonly("SELECT 2")
check("m2m: troca token 1x e usa Bearer", f.token_calls == 1 and f.auth_headers[-1] == "Bearer m2m-fake-token" and r["state"] == "SUCCEEDED")
# SSM (stub): sem DATABRICKS_TOKEN, modo pat lê <prefix>/token
m._TOKEN_CACHE.clear(); os.environ.update(DATABRICKS_AUTH_MODE="pat", DATABRICKS_SSM_PREFIX="/agent-paths/databricks")
asked = []; m._ssm_get = lambda name: (asked.append(name), "pat-from-ssm")[1]
m.run_sql_readonly("SELECT 1"); m.run_sql_readonly("SELECT 1")
check("pat via SSM: pede só <prefix>/token, 1x por container", asked == ["/agent-paths/databricks/token"] and f.auth_headers[-1] == "Bearer pat-from-ssm")
f.close()
print(f"\n{ok} ok, {fail} falhas"); sys.exit(1 if fail else 0)
