"""Testes run_sql_readonly (guard + HTTP contra Databricks falso)."""
from __future__ import annotations

import os

from agent.toolsets import sql_readonly as m
from tests.support.fake_databricks import FakeDatabricks


def test_run_sql_guard_and_fake_databricks() -> None:
    def rejects(sql, allowed=()):
        try:
            m.validate(sql, 10, allowed)
            return False
        except m.GuardError:
            return True

    for bad in [
        "DROP TABLE a",
        "DELETE FROM a",
        "INSERT INTO a VALUES (1)",
        "UPDATE a SET x=1",
        "CREATE TABLE a (x int)",
        "SELECT 1; SELECT 2",
        "SELECT 1;",
        "SELECT 1; DROP TABLE a",
        "WITH x AS (SELECT 1) DELETE FROM a",
        "MERGE INTO a USING b ON 1=1",
        "SET spark.x=1",
        "USE catalog x",
        "COPY INTO a FROM 's3://x'",
        "SELECT * FROM read_files('s3://x')",
        "SELECT ai_query('m','x')",
        "/* x */ DROP TABLE a",
        "-- c\nDROP TABLE a",
        "SELECT 1 /* ; */ ; DROP TABLE a",
        "",
        "   ",
        "EXPLAIN SELECT 1",
        "GRANT ALL ON a TO b",
        "SELECT * FROM a INTO b",
        "OPTIMIZE a",
        "VACUUM a",
        "CALL p()",
    ]:
        assert rejects(bad), f"guard recusa: {bad[:40]!r}"
    for good, kind in [
        ("select 1", "wrap"),
        ("WITH x AS (SELECT 1 AS a) SELECT * FROM x", "wrap"),
        ("SHOW TABLES IN samples.bakehouse", "raw"),
        ("DESCRIBE samples.bakehouse.sales_transactions", "raw"),
        ("SELECT 'a;b' AS s, update_time FROM t", "wrap"),
        ("SELECT replace(name,'a','b') FROM t", "wrap"),
        ("SELECT x FROM t ORDER BY x DESC", "wrap"),
        ("SELECT 1 -- DROP TABLE x", "wrap"),
    ]:
        try:
            out, lim = m.validate(good, 10)
            assert (
                out.startswith("SELECT * FROM (") if kind == "wrap" else out == good
            ), f"guard aceita: {good[:40]!r}"
        except m.GuardError as e:
            raise AssertionError(f"guard aceita: {good[:40]!r} ({e})") from e
    assert m.validate("select 1", 10_000)[1] == 200
    assert m.validate("select 1", 0)[1] == 100
    assert "LIMIT 7" in m.validate("select 1", 7)[0]
    assert not rejects(
        "SELECT * FROM samples.bakehouse.sales_transactions t JOIN `samples`.`bakehouse`.sales_customers c ON 1=1",
        ("samples.bakehouse",),
    )
    assert not rejects("WITH x AS (SELECT * FROM samples.bakehouse.a) SELECT * FROM x", ("samples.bakehouse",))
    assert rejects("SELECT * FROM main.default.t", ("samples.bakehouse",))
    assert rejects("SELECT * FROM t", ("samples.bakehouse",))
    assert rejects("SELECT * FROM range(10)", ("samples.bakehouse",))

    os.environ.update(
        DATABRICKS_ALLOW_HTTP="1",
        DATABRICKS_WAREHOUSE_ID="wh123",
        DATABRICKS_TOKEN="pat-fake-secret",
        DATABRICKS_AUTH_MODE="pat",
    )
    f = FakeDatabricks()
    os.environ["DATABRICKS_HOST"] = f.url
    r = m.run_sql_readonly("SELECT current_date() AS hoje", 5)
    b = f.statements[-1]
    assert b["wait_timeout"] == "30s" and b["disposition"] == "INLINE"
    assert b["format"] == "JSON_ARRAY" and b["on_wait_timeout"] == "CANCEL"
    assert "LIMIT 5" in b["statement"] and b["row_limit"] == 5 and b["warehouse_id"] == "wh123"
    assert f.auth_headers[-1] == "Bearer pat-fake-secret"
    assert r["state"] == "SUCCEEDED"
    assert r["columns"] == ["hoje", "n"] and r["rows"][0] == ["2026-12-03", "1"]
    assert r["redacted_columns"] == ["cardNumber"]
    assert "pat-fake-secret" not in str(r) and "4111" not in str(r)
    n = len(f.statements)
    r = m.run_sql_readonly("DROP TABLE x")
    assert r["state"] == "REJECTED" and len(f.statements) == n, "REJECTED não chama o Databricks"
    r = m.run_sql_readonly("SHOW TABLES IN samples.bakehouse", 50)
    assert f.statements[-1]["statement"] == "SHOW TABLES IN samples.bakehouse", "SHOW vai sem wrapper"
    os.environ["DATABRICKS_ALLOWED_SCHEMAS"] = "samples.bakehouse"
    r = m.run_sql_readonly("SELECT * FROM main.x.y")
    assert r["state"] == "REJECTED", "allowlist por env recusa"
    del os.environ["DATABRICKS_ALLOWED_SCHEMAS"]
    for mode, expect in [("failed", "FAILED"), ("canceled", "CANCELED")]:
        f.mode = mode
        r = m.run_sql_readonly("SELECT 1")
        assert r["state"] == expect, f"estado {mode} volta ao modelo"
    for mode in ("401", "500"):
        f.mode = mode
        try:
            m.run_sql_readonly("SELECT 1")
            raise AssertionError(f"HTTP {mode} levanta (o step durável tenta de novo)")
        except RuntimeError as e:
            assert "pat-fake-secret" not in str(e), f"HTTP {mode} levanta sem eco de segredo"
    f.mode = "ok"
    del os.environ["DATABRICKS_TOKEN"]
    os.environ.update(DATABRICKS_AUTH_MODE="m2m", DATABRICKS_CLIENT_ID="cid", DATABRICKS_CLIENT_SECRET="csec")
    m.run_sql_readonly("SELECT 1")
    r = m.run_sql_readonly("SELECT 2")
    assert f.token_calls == 1
    assert f.auth_headers[-1] == "Bearer m2m-fake-token" and r["state"] == "SUCCEEDED"
    m._TOKEN_CACHE.clear()
    os.environ.update(DATABRICKS_AUTH_MODE="pat", DATABRICKS_SSM_PREFIX="/agent-paths/databricks")
    asked: list[str] = []

    def fake_ssm(name: str) -> str:
        asked.append(name)
        return "pat-from-ssm"

    m._ssm_get = fake_ssm
    m.run_sql_readonly("SELECT 1")
    m.run_sql_readonly("SELECT 1")
    assert asked == ["/agent-paths/databricks/token"]
    assert f.auth_headers[-1] == "Bearer pat-from-ssm"
    f.close()