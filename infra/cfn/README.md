# CloudFormation (legado)

Templates mantidos durante a migração para Terraform (`infra/dev/*`).

| Stack | Template | Conteúdo |
|-------|----------|----------|
| `agent-paths-shared` | `shared-bucket.yaml` | Bucket S3 `agent-paths-182313261298-use2` |
| `agent-paths-lab2` | `lab2-durable-base.yaml` | Role `agentpaths-durable-role`, log group |

A função Lambda durable `agentpaths-durable` foi criada pela **CLI** (`docs/LAB-PLAN.md` §2.2) — não há template CFN para ela.

**Não apague estes arquivos nem os stacks até `terraform import` + `plan` estiverem limpos.** Ver `infra/README.md`.