# agentpaths — runner genérico (Lambda durable)

Pacote empacotado no zip da Lambda: carrega bundles **ant** do disco/`BUNDLE_ROOT` ou S3, monta tools/capabilities a partir de um **registry** (código confiável) e executa via Pydantic AI Harness.

## Montagem (`AGENTS.md`)

```yaml
toolsets:
  - use: databricks.sql_readonly
    with: { allowed_schemas: samples.nyctaxi, max_rows: 50 }
  - use: s3.write_report
    with: { prefix: outputs/ }
capabilities: [skills, memory_readonly, wrap_up_at_limits]
```

- **Allowlist de tools** = união dos nomes expostos pelos toolsets montados + capacidades read-only do harness (`read_memory`, `read_skill_file`, …).
- **Pastas `tools/` no bundle** = apenas JSON/docs para o formato ant/CMA; a Lambda **não** importa `tools/python/*.py` do S3.
- **Exceção:** `output.py` opcional na raiz do agente (saída estruturada Pydantic), importado com validação `BaseModel`.

## Registry de toolsets (exemplos)

| `use` | Tool(s) | Segredos (lazy) |
|-------|---------|-----------------|
| `time.now` | `get_time` | — |
| `databricks.sql_readonly` | `run_sql_readonly` | `DATABRICKS_HOST`, `DATABRICKS_WAREHOUSE_ID`, SSM via `DATABRICKS_SSM_PREFIX` |
| `s3.write_report` | `write_report_s3` | `REPORT_BUCKET` (ou `BUNDLE_BUCKET`) na execução |
| `http.get` | `http_get` | allowlist `allowed_hosts` no frontmatter |

Toolset desconhecido ou `with:` inválido → `BundleMountError` no `load_bundle()`.

## Adicionar um toolset novo

1. Implemente a tool em `agentpaths/toolsets_impl/`.
2. Crie `config_model` (Pydantic) + entrada em `registry/toolsets.py` (`TOOLSET_REGISTRY`).
3. Adicione `tools/<nome>.json` no bundle de exemplo.
4. **CloudFormation** (`lab/cfn/lab2-durable-base.yaml`): IAM da role da Lambda (ex. `ssm:GetParameter` para prefixos novos, `s3:PutObject` se aplicável).
5. **SSM / env** na função: documente em `SecretRequirement` da factory; carregamento continua lazy na primeira chamada da tool.

## Segurança

- Bucket `agents/` privado; só nomes em `AGENTS_ALLOWED` + `AGENT_NAME_RE`.
- `output.py` é código do bundle — mesma postura de confiança.
- Tools vêm só do registry empacotado.

## `tools_require_approval`

Não implementado neste lab (durabilidade + guardrails). Ver comentário no handler quando o harness expuser `HandleDeferredToolCalls`.