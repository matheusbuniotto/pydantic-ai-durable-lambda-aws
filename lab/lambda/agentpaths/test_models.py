from __future__ import annotations

import json
from typing import Any, Callable

from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from agentpaths.taxi_report import build_taxi_report
from agentpaths.types import RuntimeConfig


def scripted_sql_model(tool_name: str, runtime: RuntimeConfig, event_get: Callable[[str, Any], Any]) -> FunctionModel:
    """Modo sem tokens (1 SQL): chama a tool UMA vez com SQL do evento e fecha com resumo determinístico."""
    default_sql = str(runtime.test_mode.get("default_sql", "SELECT 1"))

    def fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        last = messages[-1]
        returned = [p for p in getattr(last, "parts", []) if isinstance(p, ToolReturnPart)]
        if returned:
            c = returned[0].content
            if isinstance(c, dict) and c.get("state") == "SUCCEEDED":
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
        return ModelResponse(parts=[ToolCallPart(tool_name, args)])

    return FunctionModel(fn, model_name="scripted-sql")


def scripted_taxi_report_model(runtime: RuntimeConfig, event_get: Callable[[str, Any], Any]) -> FunctionModel:
    """Modo sem tokens do taxi-analyst: plano fixo de SQLs -> report.md -> write_report_s3."""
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
            text = f"Relatório gravado: {written.get('report') if isinstance(written, dict) else written}"
            return ModelResponse(parts=[TextPart(text)])
        if len(sql_results) < len(plan):
            step = plan[len(sql_results)]
            return ModelResponse(
                parts=[ToolCallPart("run_sql_readonly", {"sql": step.sql.strip(), "limit": step.limit})]
            )
        md, data = build_taxi_report(str(event_get("task") or "análise geral"), title, plan, sql_results)
        return ModelResponse(
            parts=[
                ToolCallPart(
                    "write_report_s3",
                    {"name": title, "content_md": md, "data_json": json.dumps(data, ensure_ascii=False)},
                )
            ]
        )

    return FunctionModel(fn, model_name="scripted-report")