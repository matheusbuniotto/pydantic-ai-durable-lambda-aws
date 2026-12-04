from __future__ import annotations

import json
from typing import Any

from agentpaths.types import TestSqlPlanStep


def _num(x: Any) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def md_table(columns: list[str], rows: list[list[Any]]) -> str:
    head = "| " + " | ".join(columns) + " |\n|" + "|".join("---" for _ in columns) + "|\n"
    return head + "\n".join("| " + " | ".join("" if v is None else str(v) for v in r) + " |" for r in rows)


def build_taxi_report(
    task: str,
    title: str,
    plan: list[TestSqlPlanStep],
    results: list[Any],
) -> tuple[str, dict[str, Any]]:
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
        findings.append(
            f"- Volume: {total_fmt} corridas na base; as 3 horas mais cheias "
            f"({', '.join(str(r[0]) + 'h' for r in top)}) concentram {share:.0f}% do total; "
            f"a hora mais vazia é {low[0]}h ({low[1]} corridas)."
        )
        findings.append(f"- Tarifa média por hora: pico de US$ {pricey[2]} às {pricey[0]}h.")
    if len(ok) > 1 and ok[1]:
        rows = ok[1]["rows"]
        findings.append(
            f"- Distância: a tarifa média vai de US$ {rows[0][3]} ({rows[0][0][3:]}) a "
            f"US$ {rows[-1][3]} ({rows[-1][0][3:]}); a faixa mais comum é "
            f"{max(rows, key=lambda r: _num(r[1]))[0][3:]}."
        )
    if len(ok) > 2 and ok[2]:
        rows = ok[2]["rows"]
        findings.append(
            f"- Zonas: o CEP de embarque mais movimentado é {rows[0][0]} ({rows[0][1]} corridas, "
            f"tarifa média US$ {rows[0][2]}); top 3: {', '.join(str(r[0]) for r in rows[:3])}."
        )
    if not findings:
        findings.append("- Nenhuma consulta concluiu; veja a seção de consultas.")
    parts = [f"# {title}", "", f"**Task:** {task}", "", "## Resumo", *findings, "", "## Resultados"]
    for step, r in zip(plan, ok):
        parts += ["", f"### {step.title}", "", md_table(r["columns"], r["rows"]) if r else "_a consulta não concluiu_"]
    parts += [
        "",
        "## Limitações",
        "- Base pequena (amostra `samples.nyctaxi.trips`, ~22 mil corridas, 01/01/2016 a 29/02/2016): não extrapolar para NYC inteira.",
        "- A tabela não tem gorjeta, forma de pagamento, passageiros nem valor total; zonas são CEPs, não bairros.",
        "- Relatório gerado em modo de teste (plano fixo, sem LLM).",
        "",
        "## Consultas usadas",
    ]
    for step in plan:
        parts += ["", f"```sql\n{step.sql.strip()}\n```"]
    data: dict[str, Any] = {
        "task": task,
        "generated_by": "scripted-model",
        "queries": [
            {
                "name": step.name,
                "title": step.title,
                "sql": step.sql.strip(),
                "columns": (r or {}).get("columns"),
                "rows": (r or {}).get("rows"),
                "state": (results[i] or {}).get("state") if isinstance(results[i], dict) else "ERROR",
            }
            for i, (step, r) in enumerate(zip(plan, ok))
        ],
    }
    return "\n".join(parts) + "\n", data