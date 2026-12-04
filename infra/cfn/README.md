# CloudFormation (legado)

Templates mantidos durante a migração para Terraform (`infra/dev/*`).

| Stack | Template | Conteúdo |
|-------|----------|----------|
| `agent-paths-shared` | `shared-bucket.yaml` | Bucket S3 `agent-paths-182313261298-use2` |
| `agent-paths-lab2` | `lab2-durable-base.yaml` | Role `agentpaths-durable-role`, log group |

A função Lambda durable `agentpaths-durable` foi criada pela **CLI** (`docs/LAB-PLAN.md` §2.2) — não há template CFN para ela.

Os recursos principais usam **`DeletionPolicy: Retain`** para que, após `terraform import`, um `delete-stack` **não** apague bucket, role nem log group.

**Não apague os stacks até** concluir a ordem em `infra/README.md` (deploy Retain → import → apply → delete-stack). Só então os templates CFN podem ser arquivados.