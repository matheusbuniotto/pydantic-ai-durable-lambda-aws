# lab/ - artefatos do plano /workspace/aws-agent-paths/LAB-PLAN.md

Nada aqui foi aplicado na AWS. Tudo que muda a conta está listado, com custo e destroy, no LAB-PLAN.md.

| Caminho | O que é |
|---|---|
| `bundle/demo-analyst/` | Agente de exemplo no formato ant (AGENTS.md, skills/, tools/, runtimes/, memory/), com a tool `get_time`. |
| `render.py` | AGENTS.md → `build/cma/agents/demo-analyst.md` (formato `ant apply` para o CMA no Bedrock). |
| `cfn/shared-bucket.yaml` | Bucket S3 do bundle (SSE-S3, lifecycle 7 dias). |
| `cfn/lab1-cma-iam.yaml` | Lab 1: só IAM (session role + role "só conecta" do tool runner). |
| `cfn/lab2-durable-base.yaml` | Lab 2: role least-privilege + log group. A função é criada pela CLI. |
| `lambda/handler.py` | Lab 2: handler durável (Pydantic AI + AWSLambdaDurability + loader do bundle). |
| `lambda/test_local.py` | Teste local com o emulador oficial (sem AWS, sem tokens). Já passou. |
| `scripts/build_zip.sh` | Gera `build/agent.zip` (python3.13 arm64, ~14 MB). Já gerado. |
| `scripts/cma_lab.py` | Lab 1: roda um turno do CMA com o tool runner dentro do bubblewrap. `--dry-run` não usa rede. |
| `scripts/sweep.sh` | Varredura de órfãos (só leitura). |
| `bin/ant` | CLI `ant` 2.16.0 (suporta `--bedrock-region`). |
| `cma-tool-runner/` | Bundle oficial da AWS (tool runner, cma-env.py, templates). |
| `.venv/` | Python 3.13 com pydantic-ai-harness 0.78.0, SDK durable 3.1.0, anthropic SDK, emulador de teste. |
| `bundle/databricks-analyst/` | Segundo agente (formato ant): tool `run_sql_readonly` (Databricks SQL, somente leitura), skill `sql-analitico`. Ver LAB-PLAN.md §10. |
| `lambda/test_run_sql.py`, `lambda/fake_databricks.py` | Testes do guard e da chamada HTTP contra um Databricks falso (sem rede externa). |
| `bin/databricks` | Databricks CLI 1.30.0 (login do box expirado; só leitura se o Matheus refizer o login). |
| `bundle/taxi-analyst/` | Terceiro agente: especialista em corridas de táxi NYC, tools `run_sql_readonly` + `write_report_s3` (relatório em `outputs/` no S3). LAB-PLAN.md §11. |
| `bundle/web-researcher/` | Exemplo sem Databricks: `http.get` + `s3.write_report` (toolsets no frontmatter; implementação no registry `lambda/agentpaths/`). |
| `lambda/agentpaths/registry/` | Registry de toolsets/capabilities empacotados na Lambda (`databricks.sql_readonly`, `s3.write_report`, `time.now`, `http.get`). Ver `lambda/agentpaths/README.md`. |
| `lambda/test_taxi.py`, `lambda/test_taxi_real.py` | Testes do taxi-analyst (moto + Databricks falso; o `_real` usa o Databricks real, manual). |
| `checks/` | Saídas de leitura (`nyctaxi-schema.json`) e relatórios de exemplo. |
