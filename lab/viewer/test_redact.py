"""Teste local da redação (sem AWS). Uso: python viewer/test_redact.py"""
import os, sys, pathlib
os.environ["DATABRICKS_TOKEN"] = "dapiFAKE0123456789abcdef0123456789"
sys.path.insert(0, str(pathlib.Path(__file__).parent))
import agent_trace as a
cases = {
 "dapi": "token dapi0123456789abcdef0123456789abcd ok",
 "bearer": "Authorization: Bearer abc.def-ghi_1234567890",
 "env": "o valor foi dapiFAKE0123456789abcdef0123456789 aqui",
 "sk": "key sk-ant-api03-ABCDEFGHIJKLMNOPQRSTUV",
 "openrouter": "sk-or-v1-0123456789abcdef0123456789abcdef",
 "akia": "AKIAABCDEFGHIJKLMNOP",
 "kv": "client_secret=supersecretvalue123 e password: 'hunter2hunter2'",
}
bad = 0
for k, v in cases.items():
    out = a.redact(v); leaked = any(x in out for x in ("0123456789abcdef", "abc.def", "ABCDEFGHIJ", "supersecret", "hunter2", "FAKE0123"))
    bad += leaked; print(("FAIL" if leaked else "PASS"), k, "->", out)
d = a.redact({"token": "x1y2z3w4v5", "nested": {"api_key": "abcdef123456", "ok": "texto normal"}, "lista": ["Bearer zzzzzzzzzzzz"]})
leak = "x1y2z3" in str(d) or "abcdef123456" in str(d) or "zzzzzzzz" in str(d) or d["nested"]["ok"] != "texto normal"
bad += leak; print(("FAIL" if leak else "PASS"), "dict/chaves sensíveis", d)
print("ok" if not bad else f"{bad} falha(s)"); sys.exit(bool(bad))
