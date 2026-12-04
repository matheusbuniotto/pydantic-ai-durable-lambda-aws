#!/usr/bin/env python3
"""Lab 1 - roda UM turno do demo-analyst no Claude Managed Agents (Bedrock, preview) com o tool runner no box.

- Chama a API do CMA (https://bedrock.<region>.amazonaws.com/anthropic/v1) com SigV4 (botocore) e as credenciais do profile.
- Sobe o tool runner da AWS (bin/cma-tool-runner-linux-x86_64) dentro do bubblewrap: rootfs mínimo, sem HOME, sem ~/.aws,
  sem /workspace do box; só enxerga skills (somente leitura) e uma pasta de trabalho descartável.
- O runner recebe SÓ credenciais temporárias do CmaSelfHostedToolRunnerRole (apenas bedrock:CreateAnthropicSessionConnection).
- Tool custom (get_time) é executada aqui, por este script (agent.custom_tool_use -> user.custom_tool_result).
- Teto de tokens: lê session.usage e manda user.interrupt ao passar de --max-tokens (o CMA no Bedrock não tem `budget`).
- No fim apaga a sessão (finally). Nunca imprime credenciais nem o attachment_token.

Uso:
  python3 scripts/cma_lab.py --agent-id agent_... --dry-run         # mostra o plano e o comando do bwrap (sem rede)
  python3 scripts/cma_lab.py --agent-id agent_... --prompt "Que horas são?"    # GASTA tokens (Haiku) - precisa de 'sim'
"""
import argparse, json, os, pathlib, shutil, subprocess, sys, tempfile, time, urllib.error, urllib.request

LAB = pathlib.Path(__file__).resolve().parent.parent
HEADERS = {"anthropic-version": "2023-06-01", "anthropic-beta": "managed-agents-2026-04-01", "content-type": "application/json"}


def aws_json(*args):
    out = subprocess.run(["aws", *args], capture_output=True, text=True)
    if out.returncode:
        sys.exit(f"aws {' '.join(args[:3])} falhou: {out.stderr.strip()[:300]}")
    return json.loads(out.stdout)


def creds():
    c = aws_json("configure", "export-credentials", "--format", "process")
    return c["AccessKeyId"], c["SecretAccessKey"], c.get("SessionToken")


class Api:
    def __init__(self, region):
        from botocore.auth import SigV4Auth
        from botocore.awsrequest import AWSRequest
        from botocore.credentials import Credentials
        self.region, self.base = region, f"https://bedrock.{region}.amazonaws.com/anthropic/v1"
        self._S, self._R, self._C = SigV4Auth, AWSRequest, Credentials

    def call(self, method, path, body=None):
        ak, sk, tok = creds()  # renova a cada chamada (a sessão do SSO/role pode expirar)
        data = json.dumps(body).encode() if body is not None else None
        req = self._R(method=method, url=self.base + path, data=data, headers=dict(HEADERS))
        self._S(self._C(ak, sk, tok), "bedrock", self.region).add_auth(req)
        r = urllib.request.Request(req.url, data=data, method=method, headers=dict(req.headers))
        try:
            with urllib.request.urlopen(r, timeout=60) as resp:
                txt = resp.read().decode()
                return resp.status, (json.loads(txt) if txt.strip() else {})
        except urllib.error.HTTPError as e:
            txt = e.read().decode()
            try:
                return e.code, json.loads(txt)
            except Exception:
                return e.code, {"raw": txt[:500]}

    def ok(self, method, path, body=None):
        s, a = self.call(method, path, body)
        if not 200 <= s < 300:
            sys.exit(f"{method} {path} -> {s}: {json.dumps(a)[:600]}")
        return a


def load_tool(name):
    import sys

    sys.path.insert(0, str(LAB / "lambda"))
    if name == "get_time":
        from agentpaths.toolsets_impl.get_time import get_time

        return get_time
    import importlib.util

    p = LAB / "bundle/demo-analyst/tools/python" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return getattr(m, name)


def bwrap_cmd(workspace, runner_bin, skills_dir):
    return ["bwrap", "--unshare-pid", "--unshare-ipc", "--unshare-uts", "--die-with-parent", "--clearenv",
            "--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin", "--symlink", "usr/lib", "/lib",
            "--symlink", "usr/lib64", "/lib64", "--symlink", "usr/sbin", "/sbin",
            "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
            "--ro-bind", "/etc/resolv.conf", "/etc/resolv.conf", "--ro-bind", "/etc/ssl", "/etc/ssl",
            "--ro-bind", "/etc/hosts", "/etc/hosts", "--ro-bind", "/etc/nsswitch.conf", "/etc/nsswitch.conf",
            "--ro-bind", "/etc/passwd", "/etc/passwd", "--ro-bind", "/etc/group", "/etc/group",
            "--ro-bind", str(runner_bin), "/opt/cma/cma-tool-runner",
            "--ro-bind", str(skills_dir), "/opt/skills",
            "--bind", str(workspace), "/workspace", "--chdir", "/workspace",
            "--setenv", "HOME", "/workspace", "--setenv", "PATH", "/usr/bin:/bin", "--setenv", "RUST_LOG", "info"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--agent-id", required=True)
    ap.add_argument("--region", default="us-east-2")
    ap.add_argument("--prompt", default="Que horas são? Responda no formato do resumo executivo.")
    ap.add_argument("--runner-role-arn", default="arn:aws:iam::182313261298:role/CmaSelfHostedToolRunnerRole")
    ap.add_argument("--max-tokens", type=int, default=30000)
    ap.add_argument("--timeout", type=int, default=180)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    runner_bin = LAB / "cma-tool-runner/tool-runner/bin/cma-tool-runner-linux-x86_64"
    skills_dir = LAB / "bundle/demo-analyst/skills"
    ws = pathlib.Path(tempfile.mkdtemp(prefix="cma-ws-", dir=LAB / "build")) if (LAB / "build").exists() else pathlib.Path(tempfile.mkdtemp(prefix="cma-ws-"))
    cmd = bwrap_cmd(ws, runner_bin, skills_dir) + ["/opt/cma/cma-tool-runner", "self-hosted"]
    if a.dry_run:
        print("PLANO (dry-run, sem rede):\n 1. aws sts assume-role", a.runner_role_arn, "(1h, só connect)")
        print(" 2. POST /sessions {agent, environment_id=<project_arn>/anthropic-self-hosted}")
        print(" 3. POST /sessions/<id>/bedrock/attachment -> activation (stdin do runner)")
        print(" 4. bwrap:", " ".join(cmd))
        print(" 5. POST /sessions/<id>/events (user.message); poll events; responde agent.custom_tool_use")
        print(" 6. DELETE /sessions/<id> + encerra runner (sempre)")
        shutil.rmtree(ws, ignore_errors=True)
        return

    api = Api(a.region)
    agent = api.ok("GET", f"/agents/{a.agent_id}")
    project_arn = agent["resource_arn"].rsplit("/", 2)[0] if "resource_arn" in agent else agent["arn"].rsplit("/", 2)[0]
    env_id = f"{project_arn}/anthropic-self-hosted"
    rr = aws_json("sts", "assume-role", "--role-arn", a.runner_role_arn, "--role-session-name", "cma-runner",
                  "--duration-seconds", "3600", "--region", a.region)["Credentials"]
    runner_env = {"AWS_ACCESS_KEY_ID": rr["AccessKeyId"], "AWS_SECRET_ACCESS_KEY": rr["SecretAccessKey"],
                  "AWS_SESSION_TOKEN": rr["SessionToken"], "AWS_REGION": a.region}
    sid, proc = None, None
    try:
        sid = api.ok("POST", "/sessions", {"agent": a.agent_id, "environment_id": env_id})["id"]
        print("sessão:", sid)
        act = api.ok("POST", f"/sessions/{sid}/bedrock/attachment", {"workspace_directory": "/workspace"})
        full = cmd[:-2] + [x for k, v in runner_env.items() for x in ("--setenv", k, v)] + cmd[-2:]   # depois do --clearenv
        log = open(ws / "runner.log", "w")
        proc = subprocess.Popen(full, stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT, text=True)
        proc.stdin.write(json.dumps(act)); proc.stdin.close()   # o token só passa por aqui; nunca é impresso
        time.sleep(5)
        api.ok("POST", f"/sessions/{sid}/events", {"events": [{"type": "user.message", "content": [{"type": "text", "text": a.prompt}]}]})
        seen, t0, done = set(), time.time(), False
        while not done and time.time() - t0 < a.timeout:
            time.sleep(2)
            evs = api.ok("GET", f"/sessions/{sid}/events?order=asc&limit=1000").get("data", [])
            for e in evs:
                if e["id"] in seen:
                    continue
                seen.add(e["id"]); t = e.get("type", "")
                if t == "agent.message":
                    print("AGENTE:", "".join(c.get("text", "") for c in e.get("content", [])))
                elif t in ("agent.tool_use", "agent.custom_tool_use"):
                    print("tool:", e.get("name"), json.dumps(e.get("input", {}))[:120])
                if t == "agent.custom_tool_use":
                    try:
                        res, err = str(load_tool(e["name"])(**{("timezone_name" if k == "timezone" else k): v for k, v in e.get("input", {}).items()})), False
                    except Exception as ex:
                        res, err = f"erro: {ex}", True
                    api.ok("POST", f"/sessions/{sid}/events", {"events": [{"type": "user.custom_tool_result", "custom_tool_use_id": e["id"],
                           "content": [{"type": "text", "text": res}], "is_error": err}]})
                if t == "session.error":
                    print("ERRO:", json.dumps(e)[:400]); done = True
                if t == "session.status_idle" and e.get("stop_reason", {}).get("type") != "requires_action":
                    print("fim do turno:", e.get("stop_reason", {}).get("type")); done = True
            usage = api.ok("GET", f"/sessions/{sid}").get("usage", {})
            total = sum(v for v in usage.values() if isinstance(v, int)) if isinstance(usage, dict) else 0
            if total > a.max_tokens:
                print(f"TETO de tokens ({total} > {a.max_tokens}); interrompendo"); api.call("POST", f"/sessions/{sid}/events", {"events": [{"type": "user.interrupt"}]}); done = True
        print("usage:", json.dumps(api.ok("GET", f"/sessions/{sid}").get("usage")))
    finally:
        if sid:
            s, _ = api.call("DELETE", f"/sessions/{sid}"); print("sessão apagada:", s)
        if proc and proc.poll() is None:
            proc.terminate()
        shutil.rmtree(ws, ignore_errors=True)


if __name__ == "__main__":
    main()
