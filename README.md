# pydantic-ai-durable-lambda-aws

Lab pessoal: agentes formato `ant` em S3 + Lambda durable (Pydantic AI Harness). Ver `DESIGN.md`, `LAB-PLAN.md` e `lab/README.md`.

## Testes locais (sem AWS)

```bash
cd lab/lambda
export PYTHONPATH=.
python3 test_run_sql.py
python3 test_local.py
python3 test_taxi.py
python3 test_agentpaths.py
python3 test_runner_fixes.py
python3 test_output_schema.py
python3 test_registry.py
python3 ../viewer/test_redact.py

Typecheck: `cd lab/lambda && PYTHONPATH=. mypy agentpaths handler.py`
```
