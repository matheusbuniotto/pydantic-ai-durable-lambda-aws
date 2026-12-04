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

### Plano

1. **Build** `layer.zip` + `agent.zip`.
2. **`terraform init -backend=false`** em cada root; copie `imports.tf.example` → `imports.tf` e descomente.
3. **`terraform plan -generate-config-out=generated.tf`** (opcional) ou plan manual após imports.
4. Revise o plan: esperado **create** da `aws_lambda_layer_version` e **update** da função para anexar a layer; não deve haver `destroy` do bucket/função se os IDs baterem.
5. **`terraform apply`** só após aprovação humana.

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
terraform import 'module.agent_runner.aws_lambda_alias.live' agentpaths-durable:live
```

Recursos filhos do S3 (encryption, lifecycle, public access block) podem exigir imports adicionais ou um único apply que alinha drift — revise o plan.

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