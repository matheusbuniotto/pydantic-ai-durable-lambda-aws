"""Lab 2 - Lambda durable + Pydantic AI, carregando o bundle de agente (formato ant) do S3 ou de disco.

Variáveis de ambiente:
  Evento: {"agent": "demo-analyst" | "databricks-analyst" | "taxi-analyst", "prompt"|"task": "...", "sql": "...", "limit": 20}
          agent escolhe a pasta do agente (formato ant) em S3; sql/limit só valem em MODEL_KEY=test (modo sem tokens).
          taxi-analyst: {"agent":"taxi-analyst","task":"..."} -> relatório em s3://<bucket>/outputs/taxi-analyst/<execution_name>/report.md
  BUNDLE_BUCKET / AGENTS_PREFIX  -> baixa <AGENTS_PREFIX>/<agent>/ (padrão agents/) do S3 para /tmp/bundle/<agent> (1x por container)
  BUNDLE_ROOT                    -> sem S3: diretório com as pastas dos agentes (padrão ./bundle empacotado no zip)
  AGENTS_ALLOWED                 -> lista de agentes aceitos (padrão: demo-analyst,databricks-analyst,taxi-analyst)
  REPORT_BUCKET                  -> bucket de saída do write_report_s3 (padrão: BUNDLE_BUCKET)
  MODEL_KEY                      -> chave em runtimes/lambda-durable.yaml (padrão: test = TestModel, sem tokens)
  ANTHROPIC_SSM_PARAM            -> (opcional) nome do SSM SecureString com a API key da Anthropic (MODEL_KEY=haiku-direct)
"""
import importlib.util
import json
import os
import pathlib
import re
from typing import Any

import yaml
from pydantic_ai import Agent
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.models.test import TestModel
from pydantic_ai.workspaces import LocalWorkspaceBackend
from pydantic_ai_harness import Skills

try:  # só existem dentro do Lambda/venv do lab
    from aws_durable_execution_sdk_python import DurableContext, durable_execution
    from pydantic_ai_harness.aws_lambda import AWSLambdaDurability, durable_agent_handler
except ImportError:  # pragma: no cover
    raise

TMP_BUNDLE = pathlib.Path("/tmp/bundle")
AGENT_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
_AGENTS: dict[str, Agent] = {}
_BASE_ENV_KEYS = frozenset(os.environ)   # o que a Lambda definiu no ambiente tem prioridade sobre os defaults do agente
_TOOL_ENV: dict[str, dict[str, str]] = {}   # defaults de ambiente da tool, por agente (aplicados a cada execução)
_EVENT: dict[str, Any] = {}   # evento corrente (só o modo de teste lê); o replay re-executa com o MESMO evento
DEFAULT_PROMPT = "Que horas são? Responda no formato do resumo executivo."


def sync_agent_from_s3(bucket: str, root_prefix: str, agent: str) -> pathlib.Path:
    import boto3

    s3 = boto3.client("s3")
    prefix = f"{root_prefix.strip('/')}/{agent}/"
    dest_root = TMP_BUNDLE / agent
    n = 0
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            if obj["Key"].endswith("/") or "__pycache__" in obj["Key"]:
                continue
            dest = dest_root / obj["Key"][len(prefix):]
            dest.parent.mkdir(parents=True, exist_ok=True)
            s3.download_file(bucket, obj["Key"], str(dest))
            n += 1
    if n == 0:
        raise FileNotFoundError(f"agente sem arquivos em s3://{bucket}/{prefix}")
    return dest_root


def split_frontmatter(text: str) -> tuple[dict, str]:
    _, fm, body = text.split("---\n", 2)
    return yaml.safe_load(fm), body.lstrip("\n")


def load_tool_impl(bundle: pathlib.Path, name: str):
    spec = importlib.util.spec_from_file_location(f"tool_{name}", bundle / "tools/python" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return getattr(mod, name)


def _runtime_cfg(bundle: pathlib.Path) -> dict:
    for name in ("lambda.yaml", "lambda-durable.yaml"):
        p = bundle / "runtimes" / name
        if p.exists():
            return yaml.safe_load(p.read_text())
    raise FileNotFoundError("runtimes/lambda.yaml (ou lambda-durable.yaml) não encontrado")


def _scripted_model(tool_name: str, rt: dict) -> FunctionModel:
    """Modo sem tokens (1 SQL): chama `tool_name` UMA vez com o SQL do evento (ou o padrão do runtimes/lambda.yaml) e fecha com um resumo.
    Determinístico: o replay do durable devolve a mesma sequência."""
    default_sql = (rt.get("test_mode") or {}).get("default_sql", "SELECT 1")

    def fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        last = messages[-1]
        returned = [p for p in getattr(last, "parts", []) if isinstance(p, ToolReturnPart)]
        if returned:
            c = returned[0].content
            if isinstance(c, dict) and c.get("state") == "SUCCEEDED":
                first = c["rows"][0] if c.get("rows") else None
                text = (f"RESUMO: consulta concluída com {c['row_count']} linha(s).\n"
                        f"EVIDÊNCIA: colunas={c['columns']} primeira_linha={first}\n"
                        f"PRÓXIMO PASSO: nenhum")
            else:
                text = f"RESUMO: a consulta não concluiu ({c.get('state') if isinstance(c, dict) else 'erro'}).\nEVIDÊNCIA: {c}\nPRÓXIMO PASSO: revisar o SQL"
            return ModelResponse(parts=[TextPart(text)])
        args = {"sql": _EVENT.get("sql") or default_sql, "limit": int(_EVENT.get("limit") or 20)}
        return ModelResponse(parts=[ToolCallPart(tool_name, args)])

    return FunctionModel(fn, model_name="scripted-sql")


# ---------- modo sem tokens do taxi-analyst: plano fixo de SQLs -> report.md -> write_report_s3 ----------

def _num(x: Any) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def _md_table(columns: list[str], rows: list[list[Any]]) -> str:
    head = "| " + " | ".join(columns) + " |\n|" + "|".join("---" for _ in columns) + "|\n"
    return head + "\n".join("| " + " | ".join("" if v is None else str(v) for v in r) + " |" for r in rows)


def build_taxi_report(task: str, title: str, plan: list[dict], results: list[Any]) -> tuple[str, dict]:
    """Relatório Markdown determinístico a partir dos resultados das consultas do plano (sem LLM)."""
    ok = [r if isinstance(r, dict) and r.get("state") == "SUCCEEDED" else None for r in results]
    findings: list[str] = []
    if ok[0]:
        rows = ok[0]["rows"]
        total = sum(_num(r[1]) for r in rows)
        top = sorted(rows, key=lambda r: -_num(r[1]))[:3]
        low = min(rows, key=lambda r: _num(r[1]))
        pricey = max(rows, key=lambda r: _num(r[2]))
        share = sum(_num(r[1]) for r in top) / total * 100 if total else 0
        total_fmt = f"{int(total):,}".replace(",", ".")
        findings.append(f"- Volume: {total_fmt} corridas na base; as 3 horas mais cheias ({', '.join(str(r[0]) + 'h' for r in top)}) concentram {share:.0f}% do total; a hora mais vazia é {low[0]}h ({low[1]} corridas).")
        findings.append(f"- Tarifa média por hora: pico de US$ {pricey[2]} às {pricey[0]}h.")
    if len(ok) > 1 and ok[1]:
        rows = ok[1]["rows"]
        findings.append(f"- Distância: a tarifa média vai de US$ {rows[0][3]} ({rows[0][0][3:]}) a US$ {rows[-1][3]} ({rows[-1][0][3:]}); a faixa mais comum é {max(rows, key=lambda r: _num(r[1]))[0][3:]}.")
    if len(ok) > 2 and ok[2]:
        rows = ok[2]["rows"]
        findings.append(f"- Zonas: o CEP de embarque mais movimentado é {rows[0][0]} ({rows[0][1]} corridas, tarifa média US$ {rows[0][2]}); top 3: {', '.join(str(r[0]) for r in rows[:3])}.")
    if not findings:
        findings.append("- Nenhuma consulta concluiu; veja a seção de consultas.")
    parts = [f"# {title}", "", f"**Task:** {task}", "", "## Resumo", *findings, "", "## Resultados"]
    for p, r in zip(plan, ok):
        parts += ["", f"### {p['title']}", "", _md_table(r["columns"], r["rows"]) if r else "_a consulta não concluiu_"]
    parts += ["", "## Limitações",
              "- Base pequena (amostra `samples.nyctaxi.trips`, ~22 mil corridas, 01/01/2016 a 29/02/2016): não extrapolar para NYC inteira.",
              "- A tabela não tem gorjeta, forma de pagamento, passageiros nem valor total; zonas são CEPs, não bairros.",
              "- Relatório gerado em modo de teste (plano fixo, sem LLM).", "", "## Consultas usadas"]
    for p in plan:
        parts += ["", f"```sql\n{p['sql'].strip()}\n```"]
    data = {"task": task, "generated_by": "scripted-model", "queries": [
        {"name": p["name"], "title": p["title"], "sql": p["sql"].strip(),
         "columns": (r or {}).get("columns"), "rows": (r or {}).get("rows"), "state": (results[i] or {}).get("state") if isinstance(results[i], dict) else "ERROR"}
        for i, (p, r) in enumerate(zip(plan, ok))]}
    return "\n".join(parts) + "\n", data


def _scripted_report_model(rt: dict) -> FunctionModel:
    """Modo sem tokens do taxi-analyst: roda o plano fixo (SQLs agregados), monta o relatório e chama write_report_s3.
    Cada chamada é um step durável; o modelo só decide pelo que já está no histórico, então o replay é determinístico."""
    tm = rt.get("test_mode") or {}
    plan = list(tm["plan"])
    title = tm.get("report_name", "Relatorio")

    def fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        sql_results, written = [], None
        for m in messages:
            for p in getattr(m, "parts", []):
                if isinstance(p, ToolReturnPart):
                    if p.tool_name == "run_sql_readonly":
                        sql_results.append(p.content)
                    elif p.tool_name == "write_report_s3":
                        written = p.content
        if written is not None:
            text = f"Relatório gravado: {written.get('report') if isinstance(written, dict) else written}"
            return ModelResponse(parts=[TextPart(text)])
        if len(sql_results) < len(plan):
            step = plan[len(sql_results)]
            return ModelResponse(parts=[ToolCallPart("run_sql_readonly", {"sql": step["sql"].strip(), "limit": int(step.get("limit", 20))})])
        md, data = build_taxi_report(str(_EVENT.get("task") or "análise geral"), title, plan, sql_results)
        return ModelResponse(parts=[ToolCallPart("write_report_s3", {"name": title, "content_md": md, "data_json": json.dumps(data, ensure_ascii=False)})])

    return FunctionModel(fn, model_name="scripted-report")


def build_agent(bundle: pathlib.Path, model_key: str) -> Agent:
    fm, body = split_frontmatter((bundle / "AGENTS.md").read_text())
    rt = _runtime_cfg(bundle)
    _TOOL_ENV[fm["name"]] = {k: str(v) for k, v in (rt.get("tool_env_defaults") or {}).items() if k not in _BASE_ENV_KEYS}
    model = rt["model_map"][model_key]
    tools = list(fm.get("tools", []))
    if model == "test":
        # sem tokens. Tool de SQL: modelo roteirizado com o SQL do evento. Demais: TestModel (args dummy), limitado às tools do bundle
        if "write_report_s3" in tools and (rt.get("test_mode") or {}).get("plan"):
            model = _scripted_report_model(rt)
        elif "run_sql_readonly" in tools:
            model = _scripted_model("run_sql_readonly", rt)
        else:
            model = TestModel(call_tools=tools)
    settings: dict[str, Any] = {"max_retries": 0}  # o retry fica com o step durável (evita retries empilhados)
    agent = Agent(
        model,
        name=fm["name"],  # obrigatório p/ AWSLambdaDurability (entra no nome de cada step)
        instructions=body,
        capabilities=[
            Skills("skills", workspace=LocalWorkspaceBackend(bundle), read_files=True),
            AWSLambdaDurability(),
        ],
        model_settings=settings,
    )
    # o schema da tool vem da assinatura/docstring Python (Pydantic gera); tools/<n>.json é o mesmo contrato para o CMA
    for tool_name in tools:
        agent.tool_plain(load_tool_impl(bundle, tool_name), name=tool_name)
    return agent


def _agent_dir(agent: str) -> pathlib.Path:
    bucket = os.environ.get("BUNDLE_BUCKET")
    if bucket:
        return sync_agent_from_s3(bucket, os.environ.get("AGENTS_PREFIX", "agents"), agent)
    return pathlib.Path(os.environ.get("BUNDLE_ROOT", pathlib.Path(__file__).parent / "bundle")) / agent


def get_agent(name: str) -> Agent:
    allowed = {a.strip() for a in os.environ.get("AGENTS_ALLOWED", "demo-analyst,databricks-analyst,taxi-analyst").split(",") if a.strip()}
    if not AGENT_NAME_RE.match(name) or name not in allowed:
        raise ValueError(f"agente não permitido: {name!r} (permitidos: {sorted(allowed)})")
    if name not in _AGENTS:
        _AGENTS[name] = build_agent(_agent_dir(name), os.environ.get("MODEL_KEY", "test"))
    return _AGENTS[name]


def _load_anthropic_key_from_ssm() -> None:
    """Lab 2B-direto: a chave da Anthropic fica em SSM SecureString (Parameter Store standard = sem custo). Nunca é logada."""
    name = os.environ.get("ANTHROPIC_SSM_PARAM")
    if name and "ANTHROPIC_API_KEY" not in os.environ:
        import boto3

        os.environ["ANTHROPIC_API_KEY"] = boto3.client("ssm").get_parameter(Name=name, WithDecryption=True)["Parameter"]["Value"]


_load_anthropic_key_from_ssm()


def _execution_name(context: DurableContext) -> str:
    """Nome da execução durável (vem do ARN: .../durable-execution/<nome>/<uuid>); fixo no replay."""
    try:
        arn = context.state.durable_execution_arn
        return arn.split("/durable-execution/", 1)[1].split("/")[0]
    except Exception:  # emulador/formatos inesperados
        return "local"


@durable_execution
@durable_agent_handler
async def handler(event: dict[str, Any], context: DurableContext) -> dict[str, Any]:
    name = str(event.get("agent", "demo-analyst"))
    _EVENT.clear()
    _EVENT.update({k: event[k] for k in ("sql", "limit", "task") if k in event})
    agent = get_agent(name)
    os.environ.update(_TOOL_ENV.get(name, {}))                    # config da tool por agente (host/warehouse/credencial vêm da Lambda)
    os.environ["AGENTPATHS_AGENT"] = name                         # contexto para write_report_s3: o modelo não escolhe a chave
    os.environ["AGENTPATHS_EXECUTION_NAME"] = _execution_name(context)
    defaults = {"demo-analyst": DEFAULT_PROMPT, "databricks-analyst": "Qual é a data de hoje no Databricks? Use a tool.",
                "taxi-analyst": "Faça uma análise geral das corridas: volume por hora, tarifa por distância e principais zonas."}
    prompt = str(event.get("task") or event.get("prompt") or defaults.get(name, DEFAULT_PROMPT))
    result = await agent.run(prompt)
    return {"agent": name, "execution": os.environ["AGENTPATHS_EXECUTION_NAME"], "output": result.output, "usage": str(result.usage)}
