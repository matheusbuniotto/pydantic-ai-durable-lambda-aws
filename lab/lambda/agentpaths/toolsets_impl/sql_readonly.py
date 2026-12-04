"""Tool `run_sql_readonly(sql, limit)` - consulta SOMENTE LEITURA no Databricks SQL (Statement Execution API).

Schema para o CMA em ../run_sql_readonly.json. No caminho 2 (Lambda durable) a função vira um step durável
(checkpoint do resultado; no replay o Databricks não é chamado de novo).

Config por variáveis de ambiente (nada de segredo no código, no prompt ou no resultado):
  DATABRICKS_HOST               https://dbc-xxxx.cloud.databricks.com   (não é segredo)
  DATABRICKS_WAREHOUSE_ID       id do SQL warehouse                     (não é segredo)
  DATABRICKS_AUTH_MODE          pat (padrão) | m2m   - explícito, sem fallback silencioso
  DATABRICKS_SSM_PREFIX         ex. /agent-paths/databricks  -> SecureString <prefix>/token (pat)
                                ou <prefix>/client_id + <prefix>/client_secret (m2m)
  DATABRICKS_TOKEN              SÓ para teste local (no Lambda use o SSM)
  DATABRICKS_ALLOWED_SCHEMAS    opcional, "catalogo.schema,outro.schema": FROM/JOIN só nesses
  DATABRICKS_DENIED_COLUMNS     colunas removidas do resultado (padrão: cardNumber)
  DATABRICKS_MAX_LIMIT          teto de linhas (padrão 200)
  DATABRICKS_WAIT_TIMEOUT_S     espera síncrona, 5 a 50 (padrão 30); passou disso o statement é CANCELADO
  DATABRICKS_ALLOW_HTTP=1       só para teste local com servidor falso
"""
from __future__ import annotations

import base64
import json
import os
import re
import time
from typing import Any

import urllib.error
import urllib.parse
import urllib.request

ALLOWED_START = {"SELECT", "WITH", "SHOW", "DESCRIBE", "DESC"}
FORBIDDEN = {
    "INSERT", "UPDATE", "DELETE", "MERGE", "DROP", "CREATE", "ALTER", "TRUNCATE", "GRANT", "REVOKE",
    "DENY", "COPY", "OPTIMIZE", "VACUUM", "CALL", "SET", "USE", "REFRESH", "REPAIR", "LOAD", "EXPORT", "INTO",
    "MSCK", "ANALYZE", "COMMENT", "UNSET", "RESET", "CACHE", "UNCACHE", "CLEAR", "EXECUTE", "DECLARE", "BEGIN",
    "ATTACH", "DETACH", "UNDROP", "RESTORE",
}
FORBIDDEN_FUNCS = {"AI_QUERY", "HTTP_REQUEST", "READ_FILES", "REMOTE_QUERY", "READ_KAFKA", "READ_KINESIS", "SLEEP",
                   "RAISE_ERROR", "CURRENT_USER", "SESSION_USER", "IS_MEMBER", "IS_ACCOUNT_GROUP_MEMBER", "SECRET"}
_TOKEN_CACHE: dict[str, Any] = {}


class GuardError(ValueError):
    pass


def _blank_literals(sql: str) -> str:
    """Apaga comentários e o conteúdo de strings/identificadores entre aspas, mantendo o resto. ';' dentro de string é permitido."""
    out, i, n = [], 0, len(sql)
    while i < n:
        c = sql[i]
        if sql.startswith("--", i):
            j = sql.find("\n", i)
            i = n if j < 0 else j
        elif sql.startswith("/*", i):
            j = sql.find("*/", i + 2)
            if j < 0:
                raise GuardError("comentário /* sem fechamento")
            i, _ = j + 2, out.append(" ")
        elif c in ("'", '"', "`"):
            j = i + 1
            while j < n:
                if sql[j] == "\\" and c != "`":
                    j += 2
                    continue
                if sql[j] == c:
                    if j + 1 < n and sql[j + 1] == c:   # '' escapado
                        j += 2
                        continue
                    break
                j += 1
            else:
                raise GuardError("aspas sem fechamento")
            out.append(c + c)                              # marcador vazio no lugar do conteúdo
            i = j + 1
        else:
            out.append(c)
            i += 1
    return "".join(out)


def _quoted_idents(sql: str) -> list[str]:
    return re.findall(r"`([^`]+)`", sql)


def validate(sql: str, limit: int, allowed_schemas: tuple[str, ...] = ()) -> tuple[str, int]:
    """Valida e devolve (sql_final, limit_efetivo). Levanta GuardError com mensagem curta e segura para o modelo."""
    if not isinstance(sql, str) or not sql.strip():
        raise GuardError("sql vazio")
    if len(sql) > 20_000:
        raise GuardError("sql grande demais (máx. 20000 caracteres)")
    max_limit = int(os.environ.get("DATABRICKS_MAX_LIMIT", "200"))
    limit = max(1, min(int(limit or 100), max_limit))
    clean = _blank_literals(sql)
    if ";" in clean:
        raise GuardError("';' não é permitido: envie UM statement, sem ponto e vírgula")
    words = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", clean)
    if not words:
        raise GuardError("sql sem palavras-chave")
    first = words[0].upper()
    if first not in ALLOWED_START:
        raise GuardError(f"só SELECT, WITH, SHOW, DESCRIBE são permitidos (veio {first})")
    upper = [w.upper() for w in words]
    bad = sorted({w for w in upper if w in FORBIDDEN})
    if bad:
        raise GuardError(f"palavra proibida em consulta read-only: {', '.join(bad)}")
    badf = sorted({w for w in upper if w in FORBIDDEN_FUNCS})
    if badf:
        raise GuardError(f"função proibida: {', '.join(badf)}")
    if first == "WITH" and "SELECT" not in upper:
        raise GuardError("WITH precisa terminar em SELECT")
    if allowed_schemas and first in {"SELECT", "WITH"}:
        _check_tables(sql, allowed_schemas)
    if first in {"SELECT", "WITH"}:
        body = re.sub(r"\s+", " ", sql).strip()
        return f"SELECT * FROM ({body}\n) AS _q LIMIT {limit}", limit
    return sql.strip(), limit        # SHOW/DESCRIBE: o limite vai no row_limit da API


def _check_tables(sql: str, allowed: tuple[str, ...]) -> None:
    """Melhor esforço: todo FROM/JOIN precisa apontar para catalogo.schema.tabela dentro da lista (ou ser CTE/subquery).
    A barreira real é a permissão da credencial no Databricks; isto só evita erro e acesso fora do escopo do lab."""
    flat = re.sub(r"--[^\n]*", " ", sql)
    flat = re.sub(r"/\*.*?\*/", " ", flat, flags=re.S)
    ctes = {m.lower() for m in re.findall(r"(?:\bWITH\b|,)\s*([A-Za-z_][A-Za-z0-9_]*)\s+AS\s*\(", flat, flags=re.I)}
    allowed_l = tuple(a.lower().rstrip(".") + "." for a in allowed)
    for m in re.finditer(r"\b(?:FROM|JOIN)\s+(\(|[`\w.\-]+)(\s*\()?", flat, flags=re.I):
        ref = m.group(1)
        if ref == "(":
            continue                                   # subquery
        name = ref.replace("`", "").lower()
        if m.group(2):
            raise GuardError(f"função de tabela não permitida em FROM: {name}()")
        if name in ctes:
            continue
        if not name.startswith(allowed_l):
            raise GuardError(f"tabela fora do escopo permitido ({', '.join(allowed)}): {name}")


# ---------- credenciais (SSM SecureString; nunca no resultado) ----------

def _ssm_get(name: str) -> str:
    import boto3

    return boto3.client("ssm").get_parameter(Name=name, WithDecryption=True)["Parameter"]["Value"]


def _host() -> str:
    host = os.environ.get("DATABRICKS_HOST", "").rstrip("/")
    if not host:
        raise RuntimeError("DATABRICKS_HOST não configurado")
    if not host.startswith("https://") and os.environ.get("DATABRICKS_ALLOW_HTTP") != "1":
        raise RuntimeError("DATABRICKS_HOST precisa ser https://")
    return host


def _bearer(host: str) -> str:
    mode = os.environ.get("DATABRICKS_AUTH_MODE", "pat")
    prefix = os.environ.get("DATABRICKS_SSM_PREFIX", "").rstrip("/")
    if mode == "pat":
        tok = os.environ.get("DATABRICKS_TOKEN") or _TOKEN_CACHE.get("pat")
        if not tok:
            if not prefix:
                raise RuntimeError("defina DATABRICKS_SSM_PREFIX (ou DATABRICKS_TOKEN só em teste local)")
            tok = _TOKEN_CACHE["pat"] = _ssm_get(f"{prefix}/token")
        return tok
    if mode == "m2m":
        cached = _TOKEN_CACHE.get("m2m")
        if cached and cached[1] > time.time() + 60:
            return cached[0]
        cid = os.environ.get("DATABRICKS_CLIENT_ID") or _ssm_get(f"{prefix}/client_id")
        sec = os.environ.get("DATABRICKS_CLIENT_SECRET") or _ssm_get(f"{prefix}/client_secret")
        basic = base64.b64encode(f"{cid}:{sec}".encode()).decode()
        code, text = _post(f"{host}/oidc/v1/token", {"Authorization": f"Basic {basic}"},
                           form={"grant_type": "client_credentials", "scope": "all-apis"}, timeout=30)
        if code != 200:
            raise RuntimeError(f"Databricks OAuth recusou o client (HTTP {code})")
        j = json.loads(text)
        _TOKEN_CACHE["m2m"] = (j["access_token"], time.time() + int(j.get("expires_in", 3600)))
        return j["access_token"]
    raise RuntimeError("DATABRICKS_AUTH_MODE deve ser pat ou m2m")


def _post(url: str, headers: dict[str, str], *, json_body: Any = None, form: dict[str, str] | None = None,
          timeout: float = 60) -> tuple[int, str]:
    """POST com a stdlib (sem dependências no zip). Devolve (status, corpo); HTTP 4xx/5xx NÃO levanta."""
    if json_body is not None:
        data, ctype = json.dumps(json_body).encode(), "application/json"
    else:
        data, ctype = urllib.parse.urlencode(form or {}).encode(), "application/x-www-form-urlencoded"
    req = urllib.request.Request(url, data=data, method="POST", headers={"Content-Type": ctype, **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def _short(text: Any, n: int = 500) -> str:
    return str(text)[:n]


# ---------- a tool ----------

def run_sql_readonly(sql: str, limit: int = 100) -> dict[str, Any]:
    """Executa UMA consulta somente leitura (SELECT, WITH, SHOW ou DESCRIBE) no Databricks SQL e devolve linhas.

    Args:
        sql: um único statement, sem ';'. DDL, DML e múltiplos statements são recusados.
        limit: máximo de linhas devolvidas (o servidor força o LIMIT; teto padrão 200).
    """
    allowed = tuple(s.strip() for s in os.environ.get("DATABRICKS_ALLOWED_SCHEMAS", "").split(",") if s.strip())
    try:
        final_sql, eff_limit = validate(sql, limit, allowed)
    except GuardError as e:
        return {"state": "REJECTED", "error": str(e)}
    host = _host()
    wh = os.environ.get("DATABRICKS_WAREHOUSE_ID")
    if not wh:
        raise RuntimeError("DATABRICKS_WAREHOUSE_ID não configurado")
    wait = max(5, min(int(os.environ.get("DATABRICKS_WAIT_TIMEOUT_S", "30")), 50))
    body = {"warehouse_id": wh, "statement": final_sql, "wait_timeout": f"{wait}s", "on_wait_timeout": "CANCEL",
            "disposition": "INLINE", "format": "JSON_ARRAY", "row_limit": eff_limit, "byte_limit": 65_536}
    token = _bearer(host)
    code, text = _post(f"{host}/api/2.0/sql/statements", {"Authorization": f"Bearer {token}"}, json_body=body, timeout=wait + 15)
    if code in (401, 403):
        raise RuntimeError(f"Databricks recusou a credencial (HTTP {code})")   # sem corpo: nada de eco de segredo
    if code >= 500 or code == 429:
        raise RuntimeError(f"Databricks indisponível (HTTP {code})")           # o step durável tenta de novo
    if code >= 400:
        return {"state": "FAILED", "error": _short(text)}
    j = json.loads(text)
    st = (j.get("status") or {}).get("state")
    if st != "SUCCEEDED":
        err = (j.get("status") or {}).get("error") or {}
        return {"state": st, "error": _short(err.get("message") or "statement não concluiu (timeout cancelado?)")}
    cols = [c["name"] for c in j.get("manifest", {}).get("schema", {}).get("columns", [])]
    rows = (j.get("result") or {}).get("data_array") or []
    denied = {c.strip().lower() for c in os.environ.get("DATABRICKS_DENIED_COLUMNS", "cardNumber").split(",") if c.strip()}
    keep = [i for i, c in enumerate(cols) if c.lower() not in denied]
    out_rows, size = [], 0
    for row in rows[:eff_limit]:
        cut = [row[i] for i in keep]
        size += len(json.dumps(cut, default=str))
        if size > 16_000:
            break
        out_rows.append(cut)
    return {"state": "SUCCEEDED", "columns": [cols[i] for i in keep], "rows": out_rows, "row_count": len(out_rows),
            "truncated": bool(j.get("manifest", {}).get("truncated")) or len(out_rows) < len(rows),
            "redacted_columns": sorted(set(cols) - {cols[i] for i in keep})}
