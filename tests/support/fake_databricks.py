"""Servidor HTTP falso do Databricks (só para teste local): Statement Execution API + /oidc/v1/token. Registra o que recebeu."""
import base64, json, threading
from http.server import BaseHTTPRequestHandler, HTTPServer


class FakeDatabricks:
    def __init__(self, mode="ok", responder=None):
        self.responder = responder   # opcional: fn(body) -> (colunas, linhas)
        self.mode, self.statements, self.auth_headers, self.token_calls = mode, [], [], 0
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):  # silêncio
                pass

            def _send(self, code, obj):
                b = json.dumps(obj).encode()
                self.send_response(code); self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(b))); self.end_headers(); self.wfile.write(b)

            def do_POST(self):
                n = int(self.headers.get("content-length", 0)); raw = self.rfile.read(n).decode()
                if self.path == "/oidc/v1/token":
                    outer.token_calls += 1
                    assert self.headers["authorization"].startswith("Basic ")
                    return self._send(200, {"access_token": "m2m-fake-token", "expires_in": 3600, "token_type": "Bearer"})
                assert self.path == "/api/2.0/sql/statements", self.path
                body = json.loads(raw); outer.statements.append(body); outer.auth_headers.append(self.headers.get("authorization"))
                if outer.mode == "401": return self._send(401, {"message": "invalid token"})
                if outer.mode == "500": return self._send(503, {"message": "down"})
                if outer.mode == "failed":
                    return self._send(200, {"status": {"state": "FAILED", "error": {"message": "[TABLE_OR_VIEW_NOT_FOUND] x"}}})
                if outer.mode == "canceled":
                    return self._send(200, {"status": {"state": "CANCELED"}})
                if outer.responder:
                    cols, rows = outer.responder(body)
                    return self._send(200, {"statement_id": "01f0-fake", "status": {"state": "SUCCEEDED"},
                        "manifest": {"truncated": False, "schema": {"columns": [{"name": c} for c in cols]}},
                        "result": {"data_array": [[None if v is None else str(v) for v in r] for r in rows]}})
                self._send(200, {"statement_id": "01f0-fake", "status": {"state": "SUCCEEDED"},
                    "manifest": {"truncated": False, "schema": {"columns": [{"name": "hoje"}, {"name": "cardNumber"}, {"name": "n"}]}},
                    "result": {"data_array": [["2026-12-03", "4111111111111111", "1"], ["2026-12-02", "4222222222222222", "2"]]}})

        self.srv = HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_port}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()
