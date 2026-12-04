from __future__ import annotations

import json
from typing import Any, Callable

from pydantic import BaseModel
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from agentpaths.taxi_report import build_taxi_report
from agentpaths.types import RuntimeConfig


def scripted_sql_model(
    tool_name: str,
    runtime: RuntimeConfig,
    event_get: Callable[[str, Any], Any],
) -> FunctionModel:
    default_sql = str(runtime.test_mode.get("default_sql", "SELECT 1"))

    def fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        last = messages[-1]
        returned = [p for p in getattr(last, "parts", []) if isinstance(p, ToolReturnPart)]
        if returned:
            c = returned[0].content
            if isinstance(c, dict) and c.get("state") == "REJECTED":
                text = f"RESUMO: REJECTED — {c.get('error', 'consulta recusada')}\nEVIDÊNCIA: {c}\nPRÓXIMO PASSO: revisar o SQL"
            elif isinstance(c, dict) and c.get("state") == "SUCCEEDED":
                first = c["rows"][0] if c.get("rows") else None
                text = (
                    f"RESUMO: consulta concluída com {c['row_count']} linha(s).\n"
                    f"EVIDÊNCIA: colunas={c['columns']} primeira_linha={first}\n"
                    f"PRÓXIMO PASSO: nenhum"
                )
            else:
                text = (
                    f"RESUMO: a consulta não concluiu ({c.get('state') if isinstance(c, dict) else 'erro'}).\n"
                    f"EVIDÊNCIA: {c}\nPRÓXIMO PASSO: revisar o SQL"
                )
            return ModelResponse(parts=[TextPart(text)])
        args = {"sql": event_get("sql") or default_sql, "limit": int(event_get("limit") or 20)}
        return ModelResponse(parts=[ToolCallPart(tool_name=tool_name, args=args)])  # type: ignore[misc]

    return FunctionModel(fn, model_name="scripted-sql")  # type: ignore[misc]


def _taxi_structured_final(
    output_type: type[BaseModel],
    task: str,
    title: str,
    plan: list[Any],
    sql_results: list[Any],
    report_s3: str,
) -> str:
    md, data = build_taxi_report(task, title, plan, sql_results)
    summary_lines = [line.lstrip("- ").strip() for line in md.splitlines() if line.startswith("- ")]
    findings: list[dict[str, str]] = []
    for q in data.get("queries") or []:
        findings.append(
            {
                "title": str(q.get("title") or q.get("name") or "query"),
                "detail": f"state={q.get('state')} colunas={q.get('columns')}",
            }
        )
    summary = summary_lines[0] if summary_lines else f"Relatório {title} gravado."
    key = report_s3
    if key.startswith("s3://"):
        key = key.split("/", 3)[-1] if key.count("/") >= 3 else key.removeprefix("s3://")
    payload: dict[str, Any] = {
        "summary": summary,
        "findings": findings or [{"title": "overview", "detail": summary}],
        "report_s3_key": key,
    }
    return output_type.model_validate(payload).model_dump_json()


def scripted_taxi_report_model(
    runtime: RuntimeConfig,
    event_get: Callable[[str, Any], Any],
    output_type: type[BaseModel] | None = None,
) -> FunctionModel:
    tm = runtime.test_mode
    plan = runtime.test_plan
    title = str(tm.get("report_name", "Relatorio"))

    def fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        sql_results: list[Any] = []
        written = None
        for m in messages:
            for p in getattr(m, "parts", []):
                if isinstance(p, ToolReturnPart):
                    if p.tool_name == "run_sql_readonly":
                        sql_results.append(p.content)
                    elif p.tool_name == "write_report_s3":
                        written = p.content
        if written is not None:
            report_uri = written.get("report") if isinstance(written, dict) else str(written)
            if output_type is not None:
                text = _taxi_structured_final(
                    output_type,
                    str(event_get("task") or "análise geral"),
                    title,
                    plan,
                    sql_results,
                    str(report_uri),
                )
            else:
                text = f"Relatório gravado: {report_uri}"
            return ModelResponse(parts=[TextPart(text)])
        if len(sql_results) < len(plan):
            step = plan[len(sql_results)]
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        tool_name="run_sql_readonly",
                        args={"sql": step.sql.strip(), "limit": step.limit},
                    )
                ]
            )
        md, data = build_taxi_report(str(event_get("task") or "análise geral"), title, plan, sql_results)
        return ModelResponse(
            parts=[
                ToolCallPart(
                    tool_name="write_report_s3",
                    args={
                        "name": title,
                        "content_md": md,
                        "data_json": json.dumps(data, ensure_ascii=False),
                    },
                )
            ]
        )

    return FunctionModel(fn, model_name="scripted-report")  # type: ignore[call-arg]