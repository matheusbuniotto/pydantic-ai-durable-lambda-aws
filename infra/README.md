# Infraestrutura (Terraform modular + artefatos Lambda)

Layout modular para **us-east-2** (SCP), **Free Tier**: sem NAT, VPC, endpoints, KMS CMK, CloudFront ou API Gateway.

## Árvore

```text
infra/
├── README.md                 # este arquivo
├── build/                    # gitignored: layer.zip, agent.zip (gerados pelos scripts)
├── cfn/                      # CloudFormation legado (manter até migração)
├── modules/
│   ├── storage/              # S3 bucket (SSE-S3, public block, lifecycle outputs/)
│   ├── agent-runner/         # IAM, log group, layer, Lambda durable, alias live
│   └── web/                  # placeholder (Function URL futura)
├── dev/                      # roots Terraform por serviço
│   ├── storage/
│   ├── agent-runner/
│   └── web/                  # só placeholder, sem recursos AWS
└── scripts/
    ├── build_layer.sh        # deps → infra/build/layer.zip (python/...)
    ├── build_zip.sh          # código → infra/build/agent.zip
    └── build_all.sh          # ambos + checagem 250 MiB descompactado
```

## Build dos zips (layer + função)

```bash
cd infra/scripts
./build_all.sh
```

| Artefato | Conteúdo |
|----------|----------|
| `layer.zip` | `pydantic-ai-harness[aws-lambda]`, `pydantic-ai-slim[...]`, `aws-durable-execution-sdk-python`, PyYAML (arm64 / python3.13 / manylinux_2_28) |
| `agent.zip` | `agent/` + `bundles/*` (fallback sem S3) |

**Runtime boto3** fica na Lambda; não vai no layer.

**Testes locais:** `pytest` na raiz usa dependências do ambiente / `pyproject.toml` — não precisa dos zips. Os scripts são para deploy.

**Handler:** `agent.handlers.lambda_handler.handler`

**Limite Lambda:** soma **descompactada** layer + function ≤ **250 MiB** (`build_all.sh` valida).

## Terraform

Versões: **Terraform ≥ 1.9**, **hashicorp/aws ≥ 6.25.0** (bloco `durable_config` na `aws_lambda_function`; [doc AWS](https://docs.aws.amazon.com/lambda/latest/dg/durable-getting-started-iac.html)).

### Estado remoto (S3 + lockfile)

Cada root em `infra/dev/*/backend.tf` usa backend S3 com `use_lockfile = true` (sem DynamoDB). Substitua `REPLACE_TF_STATE_BUCKET` e inicialize:

```bash
cd infra/dev/storage
terraform init \
  -backend-config="bucket=SEU_BUCKET_DE_STATE" \
  -backend-config="key=agent-paths/dev/storage/terraform.tfstate"
```

### Estado local (sem S3)

```bash
terraform init -backend=false
terraform validate
```

`terraform plan` / `apply` continuam locais; não commitar `terraform.tfstate` (já no `.gitignore` global se aplicável).

### Provider

`default_tags`: `owner=matheus`, `lab=agent-paths`, `project=agent-paths`.

### Roots

| Root | Módulo | Recursos |
|------|--------|----------|
| `infra/dev/storage` | `modules/storage` | Bucket `agent-paths-182313261298-use2` |
| `infra/dev/agent-runner` | `modules/agent-runner` | Role, logs, layer, Lambda `agentpaths-durable` (512 MB, 120 s, durable 900 s / retenção 1 d), alias `live` |
| `infra/dev/web` | — | Nenhum (placeholder) |

Variáveis SSM (`anthropic_ssm_param`, etc.) são **só nomes de parâmetro** na IAM e, quando preenchidas, em env — **nunca valores** no Terraform.

Execute `build_all.sh` antes de `terraform plan` no root `agent-runner` (zip paths e `source_code_hash`).

**Databricks (não commitar):** copie `infra/dev/agent-runner/dev.auto.tfvars.example` → `dev.auto.tfvars` (gitignored) com host e `warehouse_id` reais, ou use `TF_VAR_databricks_host` e `TF_VAR_databricks_warehouse_id`.

### Comandos de validação (sem AWS)

```bash
for d in infra/dev/storage infra/dev/agent-runner infra/dev/web; do
  (cd "$d" && terraform fmt -check -recursive && terraform init -backend=false && terraform validate)
done
```

## Migrar recursos existentes (sem destroy)

Recursos atuais:

1. CFN **`agent-paths-shared`** → bucket (módulo `storage`)
2. CFN **`agent-paths-lab2`** → role + log group (módulo `agent-runner`)
3. CLI **`agentpaths-durable`** → função + alias `live`

### Ordem obrigatória (CFN + Terraform em paralelo hoje)

Os stacks **`agent-paths-shared`** e **`agent-paths-lab2`** ainda gerenciam bucket, role e log group. Sem **Retain**, `delete-stack` apagaria o lab. Faça nesta ordem:

1. **(a) Atualizar stacks CFN** com os templates deste repo (recursos com `DeletionPolicy: Retain` e `UpdateReplacePolicy: Retain` em bucket, role e log group).  
   `aws cloudformation deploy …` nos dois stacks — sem mudar nomes físicos dos recursos.
2. **(b) Build** `layer.zip` + `agent.zip`; **`terraform init`**; copie `imports.tf.example` → `imports.tf` e descomente; **`terraform import`** (ou blocos `import`) para bucket + sub-recursos S3, role, policy inline, log group, função, alias.
3. **(c) `terraform plan`** em cada root — revise até **não** haver `destroy` em recursos importados; aceite **create** da layer e **update** para anexá-la à função se for o caso.
4. **(d) `terraform apply`** (apenas após aprovação humana) para adotar gestão completa.
5. **(e) `aws cloudformation delete-stack`** em `agent-paths-shared` e `agent-paths-lab2` — com Retain, bucket/role/log **permanecem** e passam a ser só Terraform.
6. Só então os templates em `infra/cfn/` são descartáveis (opcionalmente arquivados).

Antes do passo (a), **não** aplique Terraform que recrie bucket/role nem delete stacks CFN.

Exemplos de import estão em:

- `infra/dev/storage/imports.tf.example`
- `infra/dev/agent-runner/imports.tf.example`

Import IDs úteis:

```bash
# bucket
terraform import 'module.storage.aws_s3_bucket.bundle' agent-paths-182313261298-use2

# role / logs / lambda / alias (no root agent-runner)
terraform import 'module.agent_runner.aws_iam_role.lambda' agentpaths-durable-role
terraform import 'module.agent_runner.aws_cloudwatch_log_group.lambda' /aws/lambda/agentpaths-durable
terraform import 'module.agent_runner.aws_lambda_function.agent' agentpaths-durable
terraform import 'module.agent_runner.aws_lambda_alias.live' agentpaths-durable/live
```

Importe também os sub-recursos S3 (ids = nome do bucket) — ver `infra/dev/storage/imports.tf.example`:

```bash
terraform import 'module.storage.aws_s3_bucket_public_access_block.bundle' agent-paths-182313261298-use2
terraform import 'module.storage.aws_s3_bucket_server_side_encryption_configuration.bundle' agent-paths-182313261298-use2
terraform import 'module.storage.aws_s3_bucket_lifecycle_configuration.bundle' agent-paths-182313261298-use2
```

### Lacunas do provider

| Recurso | Suporte |
|---------|---------|
| `durable_config` (`execution_timeout`, `retention_period`) | **aws ≥ 6.25** ✅ |
| `logging_config` na função | **aws provider** ✅ |
| `durable_config.kms_key_arn` (CMK) | Não usado neste lab (Free Tier / sem CMK) |

**Durable só na criação:** função já durable importada mantém config; alinhe variáveis do módulo ao valor real antes do apply.

CloudFormation **`AWS::Lambda::Function` com `DurableConfig`** existe na doc AWS, mas este repo nunca usou CFN para a função — apenas Terraform/CLI.

## CloudFormation legado

Ver `infra/cfn/README.md`. Não remover stacks/templates até a migração Terraform estar estável.