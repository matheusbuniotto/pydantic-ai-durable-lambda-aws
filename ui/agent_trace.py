#!/usr/bin/env python3
"""agent_trace - visualizador LOCAL e SOMENTE LEITURA das execuções do agente na Lambda durable.

Lê (AWS CLI, só chamadas de leitura): lambda list-versions / list-durable-executions-by-function / get-durable-execution /
get-durable-execution-history --include-execution-data, e logs filter-log-events. Não cria, altera nem apaga nada, e não
liga X-Ray, OTel nem nada novo na AWS.

Uso (precisa do login AWS válido; no box: unset das AWS_* antigas e HOME=/home/box):
  python viewer/agent_trace.py list [--versions auto|1,2] [--limit 50]
  python viewer/agent_trace.py show dbx-001            # timeline colorida no terminal
  python viewer/agent_trace.py html [dbx-001 ...]      # HTML estático em viewer/out/ (um por execução + index.html)
Opções globais: --function agentpaths-durable --region us-east-2 --no-logs

O que o histórico durable expõe (verificado): entrada e saída da execução; para cada step o início/fim (duração), o
resultado (payload do checkpoint, que inclui a resposta do modelo, os args da tool pedida, os tokens e o retorno da tool) e
as tentativas (retry). O que NÃO expõe: o INPUT de cada step (os args da tool vêm da resposta do modelo anterior), o
prompt/histórico completo enviado ao modelo, nem o tempo interno dentro do step além de início/fim.

Redação: dapi*, Bearer/Authorization, sk-*, chaves AKIA/ASIA, campos token/secret/password/api_key e os valores das
variáveis de ambiente de credencial conhecidas (DATABRICKS_TOKEN etc.) são trocados por «redigido» antes de qualquer saída.
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import pathlib
import re
import subprocess
import sys
from typing import Any

HERE = pathlib.Path(__file__).resolve().parent
OUT = HERE / "out"
REDACTED = "«redigido»"

# ---------------------------------------------------------------- redação
_SECRET_ENV = ("DATABRICKS_TOKEN", "DATABRICKS_CLIENT_SECRET", "ANTHROPIC_API_KEY", "OPENROUTER_API_KEY", "OPENAI_API_KEY",
               "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN")
_PATTERNS = [
    re.compile(r"dapi[A-Za-z0-9\-_]{8,}"),
    re.compile(r"(?i)(bearer|basic)\s+[A-Za-z0-9\-_\.=+/]{8,}"),
    re.compile(r"(?i)(authorization['\"]?\s*[:=]\s*['\"]?)[^'\",\s}]{6,}"),
    re.compile(r"sk-(?:ant-|or-|proj-)?[A-Za-z0-9\-_]{16,}"),
    re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    re.compile(r"xox[baprs]-[A-Za-z0-9\-]{10,}"),
    re.compile(r"(?i)((?:token|secret|password|api[_-]?key|client_secret)['\"]?\s*[:=]\s*['\"]?)[^'\",\s}]{6,}"),
]
_KEY_RE = re.compile(r"(?i)(token|secret|password|passwd|api[_-]?key|authorization|credential)")
_ENV_VALUES = [v for k in _SECRET_ENV if (v := os.environ.get(k)) and len(v) >= 8]


def redact(x: Any) -> Any:
    if isinstance(x, str):
        for v in _ENV_VALUES:
            x = x.replace(v, REDACTED)
        for p in _PATTERNS:
            x = p.sub(lambda m: (m.group(1) + REDACTED) if p.groups else REDACTED, x)
        return x
    if isinstance(x, dict):
        return {k: (REDACTED if isinstance(v, str) and _KEY_RE.search(str(k)) and v else redact(v)) for k, v in x.items()}
    if isinstance(x, list):
        return [redact(v) for v in x]
    return x


# ---------------------------------------------------------------- AWS (CLI, só leitura)
class Aws:
    def __init__(self, region: str, function: str):
        self.region, self.function = region, function

    def run(self, *args: str) -> Any:
        assert args[0] in {"lambda", "logs"} and not any(a.startswith(("create", "update", "delete", "put", "publish", "invoke")) for a in args[1:2]), "só leitura"
        r = subprocess.run(["aws", *args, "--region", self.region, "--output", "json"], capture_output=True, text=True)
        if r.returncode:
            msg = redact(r.stderr.strip())[:400]
            raise SystemExit(f"aws {' '.join(args[:2])} falhou: {msg}\n(login expirado? faça `aws login` e rode de novo; não uso credenciais fora do profile)")
        return json.loads(r.stdout or "null")

    def versions(self) -> list[str]:
        v = self.run("lambda", "list-versions-by-function", "--function-name", self.function, "--query", "Versions[].Version")
        return [x for x in v if x.isdigit()]

    def executions(self, versions: list[str]) -> list[dict]:
        out = []
        for q in versions:
            out += self.run("lambda", "list-durable-executions-by-function", "--function-name", self.function, "--qualifier", q,
                            "--query", "DurableExecutions") or []
        return sorted(out, key=lambda e: e["StartTimestamp"], reverse=True)

    def detail(self, arn: str) -> dict:
        return self.run("lambda", "get-durable-execution", "--durable-execution-arn", arn)

    def history(self, arn: str) -> list[dict]:
        return self.run("lambda", "get-durable-execution-history", "--durable-execution-arn", arn, "--include-execution-data")["Events"]

    def logs(self, request_ids: list[str], start: dt.datetime, end: dt.datetime) -> list[dict]:
        if not request_ids:
            return []
        s = int((start - dt.timedelta(seconds=30)).timestamp() * 1000)
        e = int((end + dt.timedelta(seconds=30)).timestamp() * 1000)
        pattern = " ".join(f'?"{r}"' for r in request_ids)
        try:
            ev = self.run("logs", "filter-log-events", "--log-group-name", f"/aws/lambda/{self.function}", "--start-time", str(s),
                          "--end-time", str(e), "--filter-pattern", pattern, "--query", "events[].[timestamp,message]")
        except SystemExit as ex:  # logs são opcionais
            return [{"ts": s, "level": "WARN", "message": str(ex).splitlines()[0]}]
        out = []
        for ts, msg in ev or []:
            try:
                j = json.loads(msg)
            except ValueError:
                j = {"message": msg.strip()}
            out.append({"ts": ts, "raw": j})
        return out


# ---------------------------------------------------------------- decodificação do payload do Pydantic AI ({"t": tipo, "v": valor})
def decode(x: Any) -> Any:
    if isinstance(x, dict) and set(x) == {"t", "v"}:
        t, v = x["t"], x["v"]
        if t == "m":
            return {k: decode(val) for k, val in v.items()}
        if t == "l":
            return [decode(i) for i in v]
        return v
    if isinstance(x, dict):
        return {k: decode(v) for k, v in x.items()}
    if isinstance(x, list):
        return [decode(i) for i in x]
    return x


def payload(d: dict | None) -> Any:
    if not d or "Payload" not in d:
        return None
    try:
        return decode(json.loads(d["Payload"]))
    except (ValueError, TypeError):
        return d["Payload"]


def normalize_json_text(s: Any) -> Any:
    """InputPayload/Result chegam como texto JSON (com \\uXXXX); devolve texto legível."""
    if isinstance(s, str):
        try:
            return json.dumps(json.loads(s), ensure_ascii=False)
        except ValueError:
            return s
    return s


def parse_ts(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(s)


def iso_secs(s: str | None) -> float | None:
    m = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:([\d.]+)S)?", s or "")
    return (int(m[1] or 0) * 3600 + int(m[2] or 0) * 60 + float(m[3] or 0)) if m else None


# ---------------------------------------------------------------- modelo de dados da timeline
def build_trace(aws: Aws, ex: dict, with_logs: bool = True) -> dict:
    arn = ex["DurableExecutionArn"]
    detail = aws.detail(arn)
    events = aws.history(arn)
    t0 = parse_ts(detail["StartTimestamp"])
    t_end = parse_ts(detail["EndTimestamp"]) if detail.get("EndTimestamp") else parse_ts(events[-1]["EventTimestamp"])
    steps, open_steps, pending_tool_calls, invocations, other = [], {}, [], [], []
    for e in events:
        et, ts = e["EventType"], parse_ts(e["EventTimestamp"])
        rel = (ts - t0).total_seconds()
        if et == "StepStarted":
            open_steps[e["Id"]] = {"id": e["Id"], "name": e["Name"], "start": rel, "attempts": 1}
        elif et in ("StepSucceeded", "StepFailed"):
            st = open_steps.get(e["Id"]) or {"id": e["Id"], "name": e["Name"], "start": rel, "attempts": 1}
            det = e.get("StepSucceededDetails") or e.get("StepFailedDetails") or {}
            st.update(end=rel, status="SUCCEEDED" if et == "StepSucceeded" else "FAILED",
                      attempts=(det.get("RetryDetails") or {}).get("CurrentAttempt", st["attempts"]))
            if et == "StepSucceeded":
                st["result"] = payload(det.get("Result"))
            else:
                st["error"] = det.get("Error")
            steps.append(st)
            open_steps.pop(e["Id"], None)
        elif et == "InvocationCompleted":
            d = e["InvocationCompletedDetails"]
            invocations.append({"request_id": d.get("RequestId"), "start": (parse_ts(d["StartTimestamp"]) - t0).total_seconds(),
                                "end": (parse_ts(d["EndTimestamp"]) - t0).total_seconds()})
        elif et not in ("ExecutionStarted", "ExecutionSucceeded", "ExecutionFailed", "ExecutionTimedOut", "ExecutionStopped"):
            other.append({"type": et, "name": e.get("Name"), "at": rel})
    for st in open_steps.values():                      # steps iniciados e ainda sem fim
        st.update(end=None, status="RUNNING")
        steps.append(st)
    steps.sort(key=lambda s: (s["start"], s["id"]))
    for st in steps:                                    # classifica e extrai o que importa
        name = st["name"]
        res = st.get("result")
        if name.endswith("model.request"):
            st["kind"] = "model"
            parts = (res or {}).get("parts", []) if isinstance(res, dict) else []
            usage = (res or {}).get("usage") or {}
            st["model"] = (res or {}).get("model_name")
            st["tokens_in"], st["tokens_out"] = usage.get("input_tokens"), usage.get("output_tokens")
            st["texts"] = [p.get("content") for p in parts if p.get("part_kind") == "text"]
            st["tool_calls"] = [{"tool": p.get("tool_name"), "args": p.get("args")} for p in parts if p.get("part_kind") == "tool-call"]
            st["model_secs"] = iso_secs((res or {}).get("duration"))
            pending_tool_calls += list(st["tool_calls"])
        elif "call_tool:" in name:
            st["kind"] = "tool"
            st["tool"] = name.split("call_tool:", 1)[1]
            idx = next((i for i, c in enumerate(pending_tool_calls) if c["tool"] == st["tool"]), None)
            st["args"] = pending_tool_calls.pop(idx)["args"] if idx is not None else None   # o input do step não vem na API: casa com o pedido do modelo
            st["tool_result"] = res.get("result") if isinstance(res, dict) and "result" in res else res
        else:
            st["kind"] = "other"
    logs = []
    if with_logs:
        rids = [i["request_id"] for i in invocations if i["request_id"]]
        logs = aws.logs(rids, t0, t_end)
    report = {}
    for l in logs:
        r = (l.get("raw") or {})
        if r.get("type") == "platform.report":
            rec = r["record"]
            report[rec["requestId"]] = {**rec.get("metrics", {}), "status": rec.get("status")}
    for inv in invocations:
        inv["report"] = report.get(inv["request_id"])
    total = (t_end - t0).total_seconds()
    toks = (sum(s.get("tokens_in") or 0 for s in steps if s["kind"] == "model"), sum(s.get("tokens_out") or 0 for s in steps if s["kind"] == "model"))
    billed = sum(((i.get("report") or {}).get("billedDurationMs") or 0) for i in invocations)
    trace = {
        "name": detail["DurableExecutionName"], "arn": arn, "version": detail.get("Version"), "status": detail["Status"],
        "start": detail["StartTimestamp"], "end": detail.get("EndTimestamp"), "total_secs": total,
        "input": normalize_json_text(detail.get("InputPayload")), "result": normalize_json_text(detail.get("Result")), "error": detail.get("Error"),
        "trace_header": (detail.get("TraceHeader") or {}).get("XAmznTraceId"),
        "steps": steps, "invocations": invocations, "other": other,
        "tokens": {"in": toks[0], "out": toks[1]}, "billed_ms": billed,
        "logs": [{"ts": l["ts"], "raw": l.get("raw"), "level": l.get("level"), "message": l.get("message")} for l in logs],
    }
    return redact(trace)


# ---------------------------------------------------------------- resumo legível
def short(x: Any, n: int = 220) -> str:
    s = x if isinstance(x, str) else json.dumps(x, ensure_ascii=False, default=str)
    s = re.sub(r"\s+", " ", s)
    return s if len(s) <= n else s[: n - 1] + "…"


def summarize_tool_result(tool: str, r: Any) -> str:
    if isinstance(r, dict):
        if r.get("state") in {"SUCCEEDED", "REJECTED", "FAILED", "CANCELED"} and "columns" in r:
            first = r["rows"][0] if r.get("rows") else None
            return f"{r['state']} · {r.get('row_count')} linha(s) · colunas={r['columns']} · 1ª linha={short(first, 90)}"
        if r.get("state") in {"REJECTED", "FAILED", "CANCELED"}:
            return f"{r['state']} · {short(r.get('error'), 160)}"
        if r.get("state") == "WRITTEN":
            return f"gravado · {r.get('report')} ({r.get('report_bytes')} B)" + (f" + {r['data']}" if r.get("data") else "")
    return short(r)


def summarize_model(st: dict) -> str:
    bits = []
    for c in st.get("tool_calls") or []:
        bits.append(f"pede tool {c['tool']}({short(c['args'], 140)})")
    for t in st.get("texts") or []:
        bits.append(f"texto: {short(t, 160)}")
    return " · ".join(bits) or "(sem conteúdo)"


# ---------------------------------------------------------------- terminal
C = {"r": "\033[31m", "g": "\033[32m", "y": "\033[33m", "b": "\033[34m", "m": "\033[35m", "c": "\033[36m", "d": "\033[2m", "B": "\033[1m", "0": "\033[0m"}


def col(s: str, k: str) -> str:
    return f"{C[k]}{s}{C['0']}" if sys.stdout.isatty() or os.environ.get("FORCE_COLOR") else s


def status_col(s: str) -> str:
    return col(s, {"SUCCEEDED": "g", "FAILED": "r", "RUNNING": "y", "TIMED_OUT": "r", "STOPPED": "y"}.get(s, "y"))


def local_time(iso: str) -> str:
    return parse_ts(iso).astimezone(dt.timezone(dt.timedelta(hours=-3))).strftime("%d/%m %H:%M:%S")


def cmd_list(aws: Aws, a) -> None:
    vs = aws.versions() if a.versions == "auto" else a.versions.split(",")
    exs = aws.executions(vs)[: a.limit]
    print(col(f"{aws.function} · versões {','.join(vs)} · {len(exs)} execução(ões) · horários em America/Sao_Paulo", "d"))
    print(col(f"{'EXECUÇÃO':<18}{'VER':<5}{'STATUS':<12}{'INÍCIO':<16}{'DURAÇÃO':>9}", "B"))
    for e in exs:
        d = (parse_ts(e["EndTimestamp"]) - parse_ts(e["StartTimestamp"])).total_seconds() if e.get("EndTimestamp") else None
        ver = e["FunctionArn"].rsplit(":", 1)[-1]
        print(f"{e['DurableExecutionName']:<18}{ver:<5}{status_col(e['Status']):<{12 + (len(status_col(e['Status'])) - len(e['Status']))}}{local_time(e['StartTimestamp']):<16}{(f'{d:.1f}s' if d is not None else '-'):>9}")


def find_exec(aws: Aws, name: str, versions: str) -> dict:
    vs = aws.versions() if versions == "auto" else versions.split(",")
    for e in aws.executions(vs):
        if e["DurableExecutionName"] == name or e["DurableExecutionArn"] == name:
            return e
    raise SystemExit(f"execução {name!r} não encontrada nas versões {vs}")


def cmd_show(aws: Aws, a) -> None:
    t = build_trace(aws, find_exec(aws, a.execution, a.versions), with_logs=not a.no_logs)
    print(col(f"{t['name']}", "B"), status_col(t["status"]), col(f"v{t['version']} · {local_time(t['start'])} · {t['total_secs']:.1f}s · tokens {t['tokens']['in']}→{t['tokens']['out']} · faturado {t['billed_ms']} ms", "d"))
    print(col("entrada ", "c") + short(t["input"], 200))
    for s in t["steps"]:
        dur = (s["end"] - s["start"]) if s.get("end") is not None else None
        head = f"{s['start']:6.2f}s  {(f'{dur:.2f}s' if dur is not None else '  -  '):>7}  "
        if s["kind"] == "model":
            print(head + col("MODEL ", "m") + col(f"{s.get('model')} ", "d") + col(f"tok {s.get('tokens_in')}→{s.get('tokens_out')} ", "d") + summarize_model(s))
        elif s["kind"] == "tool":
            print(head + col("TOOL  ", "b") + col(s["tool"], "B") + f" args={short(s.get('args'), 160)}")
            print(" " * 18 + col("→ ", "g") + summarize_tool_result(s["tool"], s.get("tool_result")))
        else:
            print(head + col("STEP  ", "y") + s["name"])
        if s["status"] != "SUCCEEDED":
            print(" " * 18 + col(f"{s['status']} {short(s.get('error'))}", "r"))
        if s.get("attempts", 1) > 1:
            print(" " * 18 + col(f"tentativas: {s['attempts']}", "y"))
    for i in t["invocations"]:
        r = i.get("report") or {}
        print(col(f"invocação {i['request_id']} {i['start']:.1f}s→{i['end']:.1f}s", "d") + (col(f" · duração {r.get('durationMs')} ms · faturado {r.get('billedDurationMs')} ms · init {r.get('initDurationMs')} ms · mem {r.get('maxMemoryUsedMB')}/{r.get('memorySizeMB')} MB", "d") if r else ""))
    print(col("saída   ", "c") + short(t["result"], 300))
    if t.get("error"):
        print(col("erro    ", "r") + short(t["error"], 300))
    if not a.no_logs:
        app = [l for l in t["logs"] if not str((l.get("raw") or {}).get("type", "")).startswith("platform.") or l.get("level")]
        for l in app[:20]:
            raw = l.get("raw") or {}
            print(col(f"log {raw.get('level') or l.get('level') or ''} ", "d") + short(raw.get("message") or l.get("message") or raw, 200))


# ---------------------------------------------------------------- HTML
CSS = """
:root{--bg:#0f1115;--card:#171a21;--line:#262b36;--tx:#e6e8ee;--mut:#8b93a7;--ok:#3fb950;--bad:#f85149;--run:#d29922;--model:#a371f7;--tool:#58a6ff;--oth:#d29922}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--tx);font:14px/1.45 -apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif}
.wrap{max-width:1100px;margin:0 auto;padding:24px}h1{font-size:20px;margin:0 0 4px}.mut{color:var(--mut)}.mono{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12.5px}
.badge{display:inline-block;padding:2px 9px;border-radius:99px;font-size:12px;font-weight:600;color:#0b0d12}.b-SUCCEEDED{background:var(--ok)}.b-FAILED,.b-TIMED_OUT{background:var(--bad)}.b-RUNNING,.b-STOPPED{background:var(--run)}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin:16px 0}.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 12px}.card .k{color:var(--mut);font-size:11px;text-transform:uppercase;letter-spacing:.05em}.card .v{font-size:18px;font-weight:600}
.box{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 14px;margin:12px 0}.box h2{font-size:13px;margin:0 0 8px;color:var(--mut);text-transform:uppercase;letter-spacing:.05em}
pre{margin:6px 0 0;white-space:pre-wrap;word-break:break-word;background:#0c0e13;border:1px solid var(--line);border-radius:8px;padding:8px 10px;max-height:340px;overflow:auto}
.step{border-left:3px solid var(--line);margin:10px 0;padding:6px 0 6px 12px}.step.model{border-color:var(--model)}.step.tool{border-color:var(--tool)}.step.other{border-color:var(--oth)}.step.FAILED{border-color:var(--bad)}
.hd{display:flex;gap:10px;align-items:baseline;flex-wrap:wrap}.tag{font-size:11px;font-weight:700;padding:1px 7px;border-radius:5px;color:#0b0d12}.t-model{background:var(--model)}.t-tool{background:var(--tool)}.t-other{background:var(--oth)}
.track{position:relative;height:8px;background:#0c0e13;border-radius:4px;margin:6px 0 4px;border:1px solid var(--line)}.bar{position:absolute;top:0;bottom:0;border-radius:4px;min-width:3px}.bar.model{background:var(--model)}.bar.tool{background:var(--tool)}.bar.other{background:var(--oth)}
details{margin-top:4px}summary{cursor:pointer;color:var(--mut);font-size:12px}table{border-collapse:collapse;width:100%}td,th{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left}th{color:var(--mut);font-size:12px}a{color:var(--tool);text-decoration:none}a:hover{text-decoration:underline}
.legend span{margin-right:12px;font-size:12px}.dot{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:4px}.res{color:#7ee787}.err{color:var(--bad)}
"""


def e(x: Any) -> str:
    return html.escape(str(x))


def jpre(x: Any, limit: int = 20000) -> str:
    s = x if isinstance(x, str) else json.dumps(x, ensure_ascii=False, indent=2, default=str)
    s = s if len(s) <= limit else s[:limit] + "\n… (cortado)"
    return f"<pre class='mono'>{e(s)}</pre>"


def render_html(t: dict) -> str:
    total = max(t["total_secs"], 0.001)
    cards = [("Status", f"<span class='badge b-{e(t['status'])}'>{e(t['status'])}</span>"), ("Versão", f"v{e(t['version'])}"),
             ("Início", e(local_time(t["start"]))), ("Duração", f"{t['total_secs']:.1f}s"),
             ("Steps", str(len(t["steps"]))), ("Tool calls", str(sum(1 for s in t["steps"] if s["kind"] == "tool"))),
             ("Tokens in→out", f"{t['tokens']['in']}→{t['tokens']['out']}"), ("Faturado Lambda", f"{t['billed_ms']} ms")]
    parts = [f"<div class='wrap'><p><a href='index.html'>← todas as execuções</a></p><h1>{e(t['name'])}</h1>",
             f"<div class='mut mono'>{e(t['arn'])}</div>",
             "<div class='cards'>" + "".join(f"<div class='card'><div class='k'>{k}</div><div class='v'>{v}</div></div>" for k, v in cards) + "</div>",
             "<div class='box'><h2>Entrada</h2>" + jpre(t["input"]) + "</div>",
             "<div class='legend box'><h2>Timeline (barras proporcionais ao tempo da execução)</h2><span><i class='dot' style='background:var(--model)'></i>model.request</span><span><i class='dot' style='background:var(--tool)'></i>call_tool</span><span><i class='dot' style='background:var(--oth)'></i>outro step</span>"]
    for i, s in enumerate(t["steps"], 1):
        left = s["start"] / total * 100
        width = ((s["end"] if s.get("end") is not None else total) - s["start"]) / total * 100
        dur = (s["end"] - s["start"]) if s.get("end") is not None else None
        kind = s["kind"]
        body = ""
        if kind == "model":
            title = f"model.request <span class='mut'>{e(s.get('model') or '')} · tokens {e(s.get('tokens_in'))}→{e(s.get('tokens_out'))}</span>"
            body = f"<div>{e(summarize_model(s))}</div>"
            body += "<details><summary>resposta completa do modelo</summary>" + jpre({"tool_calls": s.get("tool_calls"), "texts": s.get("texts")}) + "</details>"
        elif kind == "tool":
            title = f"call_tool:<b>{e(s['tool'])}</b>"
            body = f"<div><span class='mut'>args</span> <span class='mono'>{e(short(s.get('args'), 400))}</span></div>"
            body += f"<div class='res'>→ {e(summarize_tool_result(s['tool'], s.get('tool_result')))}</div>"
            body += "<details><summary>args completos</summary>" + jpre(s.get("args")) + "</details>"
            body += "<details><summary>resultado completo (checkpoint)</summary>" + jpre(s.get("tool_result")) + "</details>"
        else:
            title = e(s["name"])
        if s["status"] != "SUCCEEDED":
            body += f"<div class='err'>{e(s['status'])} {e(short(s.get('error'), 400))}</div>"
        if s.get("attempts", 1) > 1:
            body += f"<div class='err'>tentativas: {e(s['attempts'])}</div>"
        parts.append(f"<div class='step {kind} {e(s['status'])}'><div class='hd'><span class='tag t-{kind}'>{i}</span><b>{title}</b>"
                     f"<span class='mut mono'>+{s['start']:.2f}s · {(f'{dur:.2f}s' if dur is not None else '—')}</span></div>"
                     f"<div class='track'><div class='bar {kind}' style='left:{left:.2f}%;width:{max(width,0.4):.2f}%'></div></div>{body}</div>")
    parts.append("</div>")
    parts.append("<div class='box'><h2>Saída</h2>" + jpre(t["result"]) + (("<h2 class='err'>Erro</h2>" + jpre(t["error"])) if t.get("error") else "") + "</div>")
    if t["invocations"]:
        rows = "".join(f"<tr><td class='mono'>{e(i['request_id'])}</td><td>{i['start']:.1f}s → {i['end']:.1f}s</td>" +
                       (f"<td>{e((i.get('report') or {}).get('durationMs'))} ms</td><td>{e((i.get('report') or {}).get('billedDurationMs'))} ms</td><td>{e((i.get('report') or {}).get('initDurationMs', '—'))} ms</td><td>{e((i.get('report') or {}).get('maxMemoryUsedMB'))}/{e((i.get('report') or {}).get('memorySizeMB'))} MB</td>" if i.get("report") else "<td colspan=4 class='mut'>sem platform.report</td>") + "</tr>"
                       for i in t["invocations"])
        parts.append("<div class='box'><h2>Invocações Lambda (replays do durable)</h2><table><tr><th>requestId</th><th>janela</th><th>duração</th><th>faturado</th><th>init (cold start)</th><th>memória</th></tr>" + rows + "</table></div>")
    app = [l for l in t["logs"] if not str((l.get("raw") or {}).get("type", "")).startswith("platform.")]
    if t["logs"]:
        lines = []
        for l in sorted(t["logs"], key=lambda l: l["ts"]):
            raw = l.get("raw") or {}
            ts = dt.datetime.fromtimestamp(l["ts"] / 1000, dt.timezone(dt.timedelta(hours=-3))).strftime("%H:%M:%S.%f")[:-3]
            if str(raw.get("type", "")).startswith("platform."):
                rec = raw.get("record", {})
                lines.append(f"{ts}  [{raw['type']}] " + (short(rec.get("metrics"), 200) if raw["type"] == "platform.report" else ""))
            else:
                lines.append(f"{ts}  [{raw.get('level') or l.get('level') or 'LOG'}] {raw.get('logger', '')} {raw.get('message') or l.get('message') or ''}".rstrip())
        parts.append(f"<div class='box'><h2>Logs do CloudWatch desta execução ({len(app)} da aplicação, {len(t['logs']) - len(app)} da plataforma)</h2>" + jpre("\n".join(lines)) + "</div>")
    parts.append(f"<div class='mut mono' style='margin-top:18px'>trace: {e(t.get('trace_header') or '—')} · gerado por agent_trace.py (somente leitura, segredos redigidos)</div></div>")
    return f"<!doctype html><html lang='pt-BR'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>{e(t['name'])} · agent trace</title><style>{CSS}</style></head><body>{''.join(parts)}</body></html>"


def render_index(traces: list[dict]) -> str:
    rows = "".join(
        f"<tr><td><a href='{e(t['name'])}.html'>{e(t['name'])}</a></td><td>v{e(t['version'])}</td><td><span class='badge b-{e(t['status'])}'>{e(t['status'])}</span></td>"
        f"<td>{e(local_time(t['start']))}</td><td>{t['total_secs']:.1f}s</td><td>{sum(1 for s in t['steps'] if s['kind']=='tool')}</td><td>{t['tokens']['in']}→{t['tokens']['out']}</td>"
        f"<td class='mono'>{e(short(t['input'], 90))}</td></tr>" for t in traces)
    return (f"<!doctype html><html lang='pt-BR'><head><meta charset='utf-8'><title>agent traces</title><style>{CSS}</style></head><body><div class='wrap'>"
            f"<h1>Execuções do agente</h1><div class='mut'>Lambda durable · gerado {e(dt.datetime.now().astimezone().strftime('%d/%m/%Y %H:%M'))} · horários em America/Sao_Paulo</div>"
            f"<div class='box'><table><tr><th>execução</th><th>versão</th><th>status</th><th>início</th><th>duração</th><th>tools</th><th>tokens</th><th>entrada</th></tr>{rows}</table></div></div></body></html>")


def cmd_html(aws: Aws, a) -> None:
    OUT.mkdir(exist_ok=True)
    vs = aws.versions() if a.versions == "auto" else a.versions.split(",")
    exs = aws.executions(vs)
    if a.execution:
        exs = [x for x in exs if x["DurableExecutionName"] in a.execution]
    traces = []
    for ex in exs:
        t = build_trace(aws, ex, with_logs=not a.no_logs)
        (OUT / f"{t['name']}.html").write_text(render_html(t), encoding="utf-8")
        traces.append(t)
        print(f"ok  {OUT / (t['name'] + '.html')}")
    if traces:
        known = {p.stem for p in OUT.glob("*.html")} - {"index"}
        if not a.execution:
            (OUT / "index.html").write_text(render_index(traces), encoding="utf-8")
        else:   # index com TODAS as execuções, mesmo se só uma foi regerada
            allt = [build_trace(aws, x, with_logs=False) for x in aws.executions(vs) if x["DurableExecutionName"] in known]
            (OUT / "index.html").write_text(render_index(allt), encoding="utf-8")
        print(f"ok  {OUT / 'index.html'}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--function", default="agentpaths-durable")
    ap.add_argument("--region", default="us-east-2")
    ap.add_argument("--versions", default="auto", help="auto (todas as versões numéricas) ou 1,2")
    ap.add_argument("--no-logs", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("list"); p.add_argument("--limit", type=int, default=50)
    p = sub.add_parser("show"); p.add_argument("execution")
    p = sub.add_parser("html"); p.add_argument("execution", nargs="*")
    a = ap.parse_args()
    aws = Aws(a.region, a.function)
    {"list": cmd_list, "show": cmd_show, "html": cmd_html}[a.cmd](aws, a)


if __name__ == "__main__":
    main()
