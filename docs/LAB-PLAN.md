# LAB-PLAN: os dois caminhos em paralelo, mesmo agente

Atualizado em 03/12/2026 (America/Sao_Paulo). Conta **182313261298**, região **us-east-2** (única liberada pelo SCP). Contexto e fontes: `DESIGN.md` (§6.0 tem as checagens reais).

**Nada abaixo foi executado.** Tudo o que cria, altera ou apaga algo na conta precisa de um "sim" do Matheus, por passo (ou por grupo, se ele disser). Tudo está pronto em `lab/`.

## 0. Estado de hoje (resumo das checagens de leitura)

| | Lab 1: CMA no Bedrock | Lab 2: Lambda durable + Pydantic AI |
|---|---|---|
| Pode rodar hoje? | **Não.** CMA responde 403 "not available for this account, contact AWS Sales". Cotas de inferência do Bedrock = 0 | **Sim, o 2A (TestModel, sem token).** Já passou no emulador oficial local |
| Gastar token | Bloqueado (mesmo motivo) | 2B-Bedrock bloqueado (cota 0). **2B-direto** (API Anthropic, chave em SSM) funciona sem depender da AWS |
| Risco de SCP | IAM/CFN provavelmente ok | Cria role/log group/função: provável ok; `create-function --durable-config` só se prova criando |

Outros fatos: Budget `lab-5usd` **já existe** (alertas em 50% e 100%); a conta está no Free plan com **US$ 139,57 de crédito até 04/05/2027**; 0 recursos com tag `owner=matheus`; concorrência Lambda da conta = 10.

## 1. O agente de exemplo (o mesmo nos dois labs)

`lab/bundle/demo-analyst/` no formato `ant`:

```
AGENTS.md                      # frontmatter neutro + prompt (pt-BR)
skills/resumo-executivo/SKILL.md
tools/get_time.json            # schema da tool custom
tools/python/get_time.py       # implementação (Lambda/Pydantic AI)
runtimes/cma-bedrock.yaml      # mapa para o CMA
runtimes/lambda-durable.yaml   # mapa para Lambda durable (test | haiku | haiku-direct)
memory/seed.md, memory_stores/notas.yaml   # exemplo, não aplicado nos labs
```

- Lab 1 usa `lab/render.py` → `build/cma/agents/demo-analyst.md` (formato `ant apply`; `--dry-run` já validado).
- Lab 2 carrega o bundle do S3 no cold start (`handler.py`, `Skills` + `LocalWorkspaceBackend`) e roda o `get_time` como tool do Pydantic AI.

**Tags em tudo que aceita tag:** `owner=matheus lab=agent-paths project=agent-paths`.

## 2. Preparação local (sem AWS, já feita, repetível)

```bash
cd /workspace/aws-agent-paths/lab && . .venv/bin/activate
python3 render.py bundle/demo-analyst build/cma --role-arn arn:aws:iam::182313261298:role/ClaudeManagedAgentsSessionRole
./scripts/build_all.sh                                     # layer.zip (~19 MB) + agent.zip (~52 KB), python3.13 arm64
BUNDLE_LOCAL=bundle/demo-analyst python lambda/test_local.py   # emulador durable, 3 steps, status SUCCEEDED
python3 scripts/cma_lab.py --agent-id agent_x --dry-run        # plano do Lab 1 e comando do bwrap, sem rede
```

Todos os comandos abaixo assumem:

```bash
cd /workspace/aws-agent-paths/lab
export AWS_PAGER="" AWS_DEFAULT_REGION=us-east-2
TAGS="owner=matheus lab=agent-paths project=agent-paths"
B=agent-paths-182313261298-use2
```

---

## 3. Passos compartilhados (os dois labs usam o bucket)

### S1. Bucket do bundle (CloudFormation) **[precisa de "sim"]**

```bash
aws cloudformation deploy --region us-east-2 --stack-name agent-paths-shared \
  --template-file cfn/shared-bucket.yaml --tags $TAGS
```

- **Cria:** 1 bucket S3 (`agent-paths-182313261298-use2`), SSE-S3, acesso público bloqueado, expira objetos em 7 dias.
- **Custo:** ~US$ 0,00 (alguns KB; S3 padrão ~US$ 0,023/GB-mês, [S3 pricing](https://aws.amazon.com/s3/pricing/)). CloudFormation não cobra por recursos AWS nativos ([CFN pricing](https://aws.amazon.com/cloudformation/pricing/)).
- **Destroy:** `aws s3 rm s3://$B --recursive && aws cloudformation delete-stack --stack-name agent-paths-shared --region us-east-2`

### S2. Subir o bundle **[precisa de "sim"]**

```bash
aws s3 sync bundle/demo-analyst s3://$B/agents/demo-analyst/ --region us-east-2
```

- **Cria:** ~10 objetos pequenos. **Custo:** ~US$ 0,00 (<US$ 0,0001). **Destroy:** coberto pelo `s3 rm` do S1.

---

## 4. Lab 2: Lambda durable + Pydantic AI (pode começar hoje)

### 2.1. Role + log group (CloudFormation) **[precisa de "sim"]**

```bash
aws cloudformation deploy --region us-east-2 --stack-name agent-paths-lab2 \
  --template-file cfn/lab2-durable-base.yaml --capabilities CAPABILITY_NAMED_IAM --tags $TAGS
ROLE=$(aws cloudformation describe-stacks --region us-east-2 --stack-name agent-paths-lab2 --query 'Stacks[0].Outputs[?OutputKey==`RoleArn`].OutputValue' --output text)
```

- **Cria:** role `agentpaths-durable-role` (checkpoint só nesta função, logs só neste log group, `s3:GetObject` só em `agents/*` do bucket; **sem Bedrock e sem SSM** por padrão) + log group `/aws/lambda/agentpaths-durable` com retenção de 1 dia.
- **Custo:** US$ 0 (IAM e log group vazio não cobram; [CloudWatch pricing](https://aws.amazon.com/cloudwatch/pricing/)).
- **Destroy:** `aws cloudformation delete-stack --region us-east-2 --stack-name agent-paths-lab2`

### 2.2. Função durable **[precisa de "sim"]**

```bash
aws lambda create-function --region us-east-2 --function-name agentpaths-durable \
  --runtime python3.13 --architectures arm64 --handler agent.handlers.lambda_handler.handler --role "$ROLE" \
  --zip-file fileb://infra/build/agent.zip --memory-size 512 --timeout 60 --publish \
  --durable-config '{"ExecutionTimeout":900,"RetentionPeriodInDays":1}' \
  --environment 'Variables={MODEL_KEY=test,BUNDLE_BUCKET='$B',BUNDLE_PREFIX=agents/demo-analyst,PYDANTIC_AI_NO_BANNER=1}' \
  --logging-config LogGroup=/aws/lambda/agentpaths-durable \
  --tags owner=matheus,lab=agent-paths,project=agent-paths
aws lambda create-alias --region us-east-2 --function-name agentpaths-durable --name live --function-version 1
```

- **Cria:** 1 função (durable só vale na criação), versão 1 e alias `live` (durable exige ARN qualificado).
- **Custo:** US$ 0 parado. Por invocação: ver 2.3.
- **Pode falhar por SCP/região.** Se vier AccessDenied explícito, paro (máx. 2 tentativas) e reporto.
- **Destroy:** `aws lambda delete-function --region us-east-2 --function-name agentpaths-durable` (apaga versões e alias).

### 2.3. Rodar o 2A (TestModel, sem token) **[precisa de "sim"]**

```bash
aws lambda invoke --region us-east-2 --function-name agentpaths-durable:live \
  --durable-execution-name teste-2a-001 --cli-binary-format raw-in-base64-out \
  --payload '{"prompt":"Que horas são?"}' /tmp/out-2a.json && cat /tmp/out-2a.json
aws lambda list-durable-executions-by-function --region us-east-2 --function-name agentpaths-durable --qualifier live
aws lambda get-durable-execution-history --region us-east-2 --durable-execution-arn <ARN_DA_LISTA>   # só leitura: mostra os steps
```

- **Esperado:** `status SUCCEEDED`, steps `model.request`, `call_tool:get_time`, `model.request` (igual ao emulador). Reexecutar com o mesmo `--durable-execution-name` é idempotente (não duplica).
- **Custo por execução (~1 s, 512 MB, arm, ~10 operações durable):** compute ≈ 0,5 GB-s × US$ 0,0000133334 ≈ US$ 0,000007 (dentro do free tier de 400.000 GB-s); operações ≈ 10 × US$ 8/M = US$ 0,00008 ([Lambda pricing](https://aws.amazon.com/lambda/pricing/)); logs de KB (free 5 GB). **Total: < US$ 0,001 por execução.**
- **Teste de durabilidade extra (opcional, mesmo custo):** repetir com outro nome e olhar o histórico para ver o checkpoint de cada step.

### 2.4. Lab 2B-direto: Haiku 5.5 pela API da Anthropic (opcional, gasta token fora da AWS)

Precisa de uma API key da Anthropic, **passada pelo Matheus só pelo campo de segredo mascarado** (nunca no chat).

```bash
# a) guardar a chave (SecureString, sem custo). $ANTHROPIC_API_KEY vem do campo mascarado.
aws ssm put-parameter --region us-east-2 --name /agent-paths/anthropic-api-key --type SecureString \
  --value "$ANTHROPIC_API_KEY" --tags Key=owner,Value=matheus Key=lab,Value=agent-paths Key=project,Value=agent-paths
# b) liberar a leitura só desse parâmetro na role
aws cloudformation deploy --region us-east-2 --stack-name agent-paths-lab2 \
  --template-file cfn/lab2-durable-base.yaml --capabilities CAPABILITY_NAMED_IAM --tags $TAGS \
  --parameter-overrides AnthropicSsmParam=/agent-paths/anthropic-api-key
# c) trocar o modelo da função
aws lambda update-function-configuration --region us-east-2 --function-name agentpaths-durable \
  --environment 'Variables={MODEL_KEY=haiku-direct,ANTHROPIC_SSM_PARAM=/agent-paths/anthropic-api-key,BUNDLE_BUCKET='$B',BUNDLE_PREFIX=agents/demo-analyst,PYDANTIC_AI_NO_BANNER=1}'
aws lambda publish-version --region us-east-2 --function-name agentpaths-durable   # anota o número N
aws lambda update-alias --region us-east-2 --function-name agentpaths-durable --name live --function-version N
# d) 1 execução (~2k tokens in, ~300 out)
aws lambda invoke --region us-east-2 --function-name agentpaths-durable:live --durable-execution-name teste-2b-001 \
  --cli-binary-format raw-in-base64-out --payload '{"prompt":"Que horas são? Responda no formato do resumo executivo."}' /tmp/out-2b.json
```

- **Custo:** ≈ US$ 0,0006 por execução com Haiku 5.5 a US$ 0,10/US$ 0,50 por MTok ([pricing Anthropic](https://platform.claude.com/docs/en/about-claude/pricing)), mais os < US$ 0,001 da AWS. Fora da AWS, na conta Anthropic. **Seus dados saem para a Anthropic, só use o bundle de exemplo.**
- **Custo parado:** SSM standard = US$ 0 ([SSM pricing](https://aws.amazon.com/systems-manager/pricing/)).
- **Destroy:** `aws ssm delete-parameter --region us-east-2 --name /agent-paths/anthropic-api-key` (e revogar a key no console da Anthropic se não for mais usar).

### 2.5. Lab 2B-Bedrock (opcional, **bloqueado hoje**)

Destrava só quando o Bedrock tiver cota > 0 (ver §6). Então: `aws cloudformation deploy ... --parameter-overrides AllowBedrock=true`, `MODEL_KEY=haiku` e o mesmo fluxo da 2.4(c, d).

- **Gate sem custo** (precisa de "sim" por ser invoke, mas só gasta se funcionar, 1 token): `aws bedrock-runtime converse --region us-east-2 --model-id us.anthropic.claude-haiku-5-5 --messages '[{"role":"user","content":[{"text":"oi"}]}]' --inference-config maxTokens=5`. Com cota 0 devolve `ThrottlingException` (sem cobrança). Se funcionar, custo ≈ US$ 0,000005.
- **Risco aberto:** o perfil `us.*` roteia para us-east-1/us-west-2, negados pelo SCP; talvez só funcione o `global.*` ou com exceção `InferenceProfileArn`.
- **Custo estimado:** ≈ US$ 0,0006 por execução (preço de lista Anthropic; o do Bedrock pode diferir, [Bedrock pricing](https://aws.amazon.com/bedrock/pricing/)).

---

## 5. Lab 1: Claude Managed Agents (preview) no Bedrock, tool runner no box

**Gate 0 (só leitura, sem "sim"):** o Lab 1 só começa quando isto devolver 200 (hoje: 403):

```bash
python3 - <<'PY'
import sys; sys.path.insert(0,"scripts"); import cma_lab
print(cma_lab.Api("us-east-2").call("GET","/agents?limit=1")[0])
PY
```

Sem rodar o Lab 1 não dá para gastar: criar a IAM do passo 1.1 sem o CMA liberado não tem utilidade, então **recomendo não executar os passos 1.x antes do gate passar**.

### 1.1. IAM do CMA (CloudFormation) **[precisa de "sim"]**

```bash
aws cloudformation deploy --region us-east-2 --stack-name agent-paths-lab1 \
  --template-file cfn/lab1-cma-iam.yaml --capabilities CAPABILITY_NAMED_IAM --tags $TAGS
```

- **Cria:** `ClaudeManagedAgentsSessionRole` (tag `ManagedAgentsExecutionRole=enabled`, assumida só por `bedrock.amazonaws.com` da sua conta) e `CmaSelfHostedToolRunnerRole` (só `bedrock:CreateAnthropicSessionConnection`; assumida só por você, para o runner no box). **Custo:** US$ 0.
- **Destroy:** `aws cloudformation delete-stack --region us-east-2 --stack-name agent-paths-lab1`

### 1.2. Criar o agente (`ant apply`) **[precisa de "sim"]**

```bash
cd build/cma && ../../bin/ant --bedrock-region us-east-2 apply agents/demo-analyst.md --dry-run   # já validado
../../bin/ant --bedrock-region us-east-2 apply agents/demo-analyst.md --yes
```

- **Cria:** 1 agente CMA no projeto `default` e `claude-lock.json` local. **Custo:** US$ 0 (a doc diz que o CMA em preview não tem cobrança adicional; só tokens, [CMA · Charges](https://docs.aws.amazon.com/bedrock/latest/userguide/claude-managed-agents-bedrock.html)). O create não é idempotente: listar antes de repetir (`../../bin/ant --bedrock-region us-east-2 beta:agents list`).
- **Destroy:** `../../bin/ant --bedrock-region us-east-2 beta:agents archive --agent-id <ID>` (arquiva; é o "delete" do CMA).

### 1.3. Uma sessão, uma pergunta (**gasta tokens**) **[precisa de "sim"]**

```bash
python3 scripts/cma_lab.py --agent-id <ID> --max-tokens 30000 \
  --prompt "Que horas são? Responda no formato do resumo executivo."
```

- **O que faz:** cria sessão, anexa o tool runner (rodando no box dentro do bubblewrap, sem HOME, sem `~/.aws`, só com credenciais temporárias do role "só conecta"), responde a tool `get_time`, corta com `user.interrupt` se passar do teto de tokens, e **apaga a sessão no final** (mesmo com erro).
- **Custo:** tokens do Haiku 5.5 (≈ US$ 0,005 por sessão curta, com contexto de ~10k a 40k tokens) + sessão: o runner self-hosted não usa AgentCore Runtime, então **sem cobrança de vCPU/memória**; a doc do CMA diz que o preview não tem cobrança adicional ([CMA · Charges](https://docs.aws.amazon.com/bedrock/latest/userguide/claude-managed-agents-bedrock.html)), mas pode mudar no GA. Teto prático: US$ 0,05.
- **Destroy:** a sessão já é apagada pelo script; checar com o sweep (§7).

### 1.4. Alternativa se o CMA do Bedrock continuar bloqueado

O mesmo `AGENTS.md` renderizado também roda no **Claude Managed Agents da própria Anthropic** (`ant apply` sem `--bedrock-region`, com `ANTHROPIC_API_KEY`). Prova o formato e o comportamento do agente, mas **não** testa a infra AWS (IAM, sessão, Bedrock). Custo fora da AWS. Só se o Matheus quiser.

---

## 6. Como destravar tokens/CMA (nada disso é comando meu)

1. **AWS Sales/Support:** abrir caso pedindo (a) acesso ao Claude Managed Agents e (b) aumento das cotas de inferência do Bedrock em us-east-2 (hoje 0; default AWS para Haiku 5.5 = 10.000.000 TPM). O pedido de cota também pode ser feito por CLI (`service-quotas request-service-quota-increase`, L-47520EB7 ou a cota global L-F26CA8D1), e isso **é mutante (sem custo), precisa de "sim"**; a doc diz que para modelos Anthropic pode exigir o Sales. A conta não tem Premium Support, então a API de Support não permite abrir caso pela CLI; abrir pelo console.
2. **Hipótese não verificada:** o Free plan restringe serviços que possam consumir todo o crédito, o que pode explicar o bloqueio. Upgrade para Paid plan elimina isso, mas **muda a conta para cobrança real: é decisão do Matheus e viola a regra "zero gasto novo" até ele decidir**.
3. **Conta standalone nova** (US$ 100 a 200 de crédito, sem SCP) pode ter o mesmo bloqueio **[NÃO VERIFICADO]**.

---

## 7. Varredura de órfãos (rodar ao final de cada lab; só leitura)

```bash
cd /workspace/aws-agent-paths/lab && ./scripts/sweep.sh
```

Cobre: recursos com tag `lab=agent-paths` (tagging), stacks `agent-paths*`, funções `agentpaths*`, log groups `/aws/lambda/agentpaths*`, buckets `agent-paths-*`, roles `agentpaths-*`/`ClaudeManagedAgentsSessionRole`/`CmaSelfHostedToolRunnerRole`, ECR e AgentCore Runtime (devem ficar vazios), agentes e sessões do CMA, processos `cma-tool-runner` locais e o custo do mês. Última execução (03/12/2026): tudo vazio, custo ~US$ 0.

Itens que o sweep **não** vê (conferir à mão no fim): parâmetro SSM `/agent-paths/anthropic-api-key` (`aws ssm describe-parameters --region us-east-2`), versões/aliases da Lambda (somem com o delete-function), `claude-lock.json` local.

**Ordem de destroy (resumo):** Lab 1: sessões (o script já apaga) → `ant ... archive` → `delete-stack agent-paths-lab1`. Lab 2: `delete-function` → `delete-parameter` (se criou) → `delete-stack agent-paths-lab2`. Compartilhado: `s3 rm --recursive` → `delete-stack agent-paths-shared`. Depois `sweep.sh`.

## 8. Orçamento

- **Budget `lab-5usd` já existe** (US$ 5/mês, e-mail em 50% e 100%). Não precisa de passo de criação. (Budgets avisa com atraso de horas, então não é um corte; o teto real vem do `--max-tokens` do Lab 1 e do tamanho de prompt dos testes.)
- Observação: o aviso do Budget só vê gasto AWS. O gasto do 2B-direto (Anthropic) fica fora dele: ≈ US$ 0,0006 por execução.

## 9. Comandos mutantes que precisam de "sim", em ordem

| # | Lab | Comando | Cria | Custo estimado |
|---|---|---|---|---|
| 1 | Compartilhado | S1 `cloudformation deploy agent-paths-shared` | bucket S3 | ~US$ 0,00 |
| 2 | Compartilhado | S2 `s3 sync bundle` | ~10 objetos | ~US$ 0,00 |
| 3 | Lab 2 | 2.1 `cloudformation deploy agent-paths-lab2` | role + log group | US$ 0 |
| 4 | Lab 2 | 2.2 `lambda create-function ...` + `create-alias` | função durable, versão 1, alias live | US$ 0 parado |
| 5 | Lab 2 | 2.3 `lambda invoke ... teste-2a-001` | 1 execução durable (TestModel) | < US$ 0,001 |
| 6 | Lab 2 (opcional) | 2.4 a-d (SSM + redeploy + env + alias + invoke) | parâmetro SSM, versão 2 | ≈ US$ 0,001 (+ US$ 0,0006 Anthropic) |
| 7 | Lab 1 (**bloqueado**) | 1.1 `cloudformation deploy agent-paths-lab1` | 2 roles IAM | US$ 0 |
| 8 | Lab 1 (**bloqueado**) | 1.2 `ant apply ... --yes` | 1 agente CMA | US$ 0 |
| 9 | Lab 1 (**bloqueado**) | 1.3 `cma_lab.py` | 1 sessão (apagada no fim) | ≈ US$ 0,005 (teto US$ 0,05) |
| 10 | Opcional (**bloqueado**) | 2.5 gate `bedrock-runtime converse` / pedido de cota | nada / pedido de cota | ≈ US$ 0 |

**Total estimado: executável hoje (itens 1 a 5) < US$ 0,01. Tudo com todos os opcionais ≤ US$ 0,06.** Dentro do Budget de US$ 5 e dos US$ 139,57 de crédito (se o crédito cobre Bedrock/Marketplace: não verificado).

Regra de parada: máx. 2 tentativas por erro; AccessDenied explícito de SCP = paro e reporto, sem contornar.

---

## 10. Extensão: agente `databricks-analyst` + tool `run_sql_readonly` (Lab 2C)

Pedido do Matheus em 03/12/2026: uma tool para chamar o Databricks dele e um segundo agente como pasta no S3. **Preparado e testado só local; nada aplicado na AWS.** O Lab 2A continua de pé (versão 1, alias `live`).

### 10.1. O que foi achado do Databricks dele

| Item | Valor | Fonte |
|---|---|---|
| Host | `https://dbc-XXXX.cloud.databricks.com` (workspace id no `~/.databrickscfg`; não commitar) | `~/.databrickscfg` (só host/ids lidos, sem token) |
| Tipo de workspace | **Free Edition** (um warehouse serverless 2X-Small, sem APIs de conta) | `/workspace/agent-sql-seed/docs/brief.md` §L; [limitações](https://docs.databricks.com/aws/en/getting-started/free-edition-limitations) |
| Auth no box | `auth_type = databricks-cli` (OAuth de usuário, via navegador). **O refresh token está inválido**: `databricks warehouses list` falhou (1 tentativa, sem login) | CLI v1.30.0 baixada em `lab/bin/databricks` |
| `warehouse_id` | **não encontrado** em nenhum arquivo do box | rg em `/workspace` e `/home/box` |
| Service principal / OAuth M2M | Free Edition **não tem service principal** (sem account console); então a credencial do Lambda tem que ser **PAT**. A tool já suporta `m2m` para quando houver SP (workspace pago) | [Ubunye](https://ubunye-ai-ecosystems.github.io/ubunye_engine/databricks-auth/), brief.md |
| Credencial no AWS | **Nenhuma.** SSM em us-east-2: 0 parâmetros (us-east-1 negado pelo SCP); Secrets Manager us-east-2: vazio | `ssm describe-parameters`, `secretsmanager list-secrets` |
| Dados | `samples.bakehouse` (tabelas esperadas: sales_transactions, sales_customers, sales_franchises, sales_suppliers, media_customer_reviews; confirmar com SHOW TABLES). `cardNumber` é sensível | brief.md |

**Falta do Matheus:** (a) o `warehouse_id` (Databricks → SQL Warehouses → o warehouse → Connection details → o HTTP path termina em `/sql/1.0/warehouses/<ID>`), ou refazer o login (`bin/databricks auth login --profile DEFAULT`, abre navegador) para eu listar sozinho; (b) um **PAT novo**.

**PAT, permissão mínima:** crie com **validade curta (7 dias)** e, se a UI oferecer, **escopo `sql`**. O PAT age como o usuário dele, então no Free Edition não há como limitar por permissão; a contenção fica no guard (abaixo) e na revogação do PAT no fim. O que o PAT precisa alcançar: **CAN USE** no warehouse e **USE CATALOG/USE SCHEMA/SELECT** em `samples.bakehouse` (o catálogo `samples` já é legível por todos). Se algum dia houver SP: só esses grants, e `DATABRICKS_AUTH_MODE=m2m`.

### 10.2. Arquivos (em `lab/`)

| Arquivo | O que é |
|---|---|
| `bundle/databricks-analyst/AGENTS.md` | agente (prompt pt-BR, `tools: [run_sql_readonly]`, `skills: [sql-analitico]`, teto de 3 SQLs) |
| `bundle/databricks-analyst/skills/sql-analitico/SKILL.md` | 1 skill de SQL analítico (roteiro: esquema, 1 consulta agregada, validar, formato de resposta) |
| `bundle/databricks-analyst/tools/run_sql_readonly.json` | schema da tool (formato CMA) |
| `bundle/databricks-analyst/tools/python/run_sql_readonly.py` | implementação (stdlib, sem dependências novas no zip) |
| `bundle/databricks-analyst/memory/schema-notes.md` | memória inicial |
| `bundle/databricks-analyst/runtimes/lambda.yaml` | mapa de modelo (test/haiku-direct/haiku), defaults não secretos da tool, SQL padrão do modo de teste |
| `bundle/databricks-analyst/runtimes/cma-bedrock.yaml` | mapa para o CMA (o `render.py` já gera o agente para ele) |
| `lambda/handler.py` | agora escolhe o agente pelo evento: `{"agent": "demo-analyst" \| "databricks-analyst", "prompt", "sql", "limit"}`; carrega `s3://<bucket>/agents/<agent>/` 1x por container; só aceita nomes em `AGENTS_ALLOWED` |
| `lambda/test_run_sql.py`, `lambda/fake_databricks.py`, `lambda/test_local.py` | testes locais com **Databricks falso** em 127.0.0.1 |
| `cfn/lab2-durable-base.yaml` | parâmetro opcional `DatabricksSsmPrefix` |
| `build/agent.zip` | refeito (14 MB), com os dois agentes embutidos |

**A tool** (`run_sql_readonly(sql, limit)`): POST `/api/2.0/sql/statements` com `wait_timeout` (30 s, `on_wait_timeout=CANCEL`), `disposition=INLINE`, `format=JSON_ARRAY`, `row_limit`, `byte_limit=64 KB`.
- **Guard (antes de qualquer rede):** só `SELECT/WITH/SHOW/DESCRIBE`; bloqueia `;` (fora de strings), comentários que escondam statements, DDL/DML/`SET`/`USE`/`COPY`/`INTO`..., funções `ai_query`/`http_request`/`read_files`/`current_user`...; `LIMIT` forçado (`SELECT * FROM (<sql>) LIMIT n`, teto 200); allowlist opcional de schemas (`DATABRICKS_ALLOWED_SCHEMAS=samples.bakehouse`); colunas sensíveis (`cardNumber`) removidas do resultado. Rejeição volta ao modelo como `{"state":"REJECTED","error":...}` e **não chama o Databricks**.
- **Credencial:** lida do SSM SecureString (`<prefix>/token`, ou `<prefix>/client_id` + `client_secret` em `m2m`), 1x por container, **nunca** no prompt, no resultado ou no log. HTTP 401/403 levanta erro sem eco; 5xx/429 levanta para o **step durável tentar de novo**.
- **Durável:** a tool é um step (`call_tool:run_sql_readonly`); o resultado é checkpointado e **no replay o Databricks não é chamado de novo**. Se a Lambda morrer entre o POST e o checkpoint, o step reenvia a mesma consulta somente leitura (inofensivo, só gasta mais um pouco de warehouse).

**Modo sem tokens:** com `MODEL_KEY=test` o handler troca o TestModel (que chamaria a tool com argumentos sintéticos) por um `FunctionModel` determinístico que chama `run_sql_readonly` **com o `sql` e o `limit` do evento** (padrão do `lambda.yaml`: `SELECT current_date() AS hoje`) e fecha com um resumo. Zero token; o Databricks real é chamado só com o SQL que você mandar.

**Resultado dos testes locais (03/12/2026 21:31, America/Sao_Paulo):** `test_run_sql.py` 54/54 (25 SQLs recusados, 8 aceitos, wrapper de LIMIT, clamp, allowlist, FAILED/CANCELED, 401/503 sem eco de segredo, M2M com 1 troca de token, PAT via SSM stub pedindo só `<prefix>/token`). `test_local.py` (emulador durável oficial) 5/5: `demo-analyst` continua ok; `databricks-analyst` com SQL do evento (statement com `LIMIT 5` chegou ao servidor falso), com SQL padrão, `DROP` recusado sem chegar ao Databricks, agente fora da lista (`../../etc`) falha. Passos vistos: `model.request` → `call_tool:run_sql_readonly` → `model.request`. `cardNumber` não apareceu no resultado.

### 10.3. Comandos mutantes (cada um precisa de "sim"); ordem

Pré-requisitos do Matheus: `warehouse_id` e o PAT (campo mascarado como env `DATABRICKS_TOKEN`; eu uso `ssm put-parameter` lendo da env, sem imprimir).

```bash
cd /workspace/aws-agent-paths/lab
unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN AWS_CREDENTIAL_EXPIRATION AWS_LOGIN_CODE
export HOME=/home/box AWS_PAGER="" AWS_DEFAULT_REGION=us-east-2
TAGS="owner=matheus lab=agent-paths project=agent-paths"; B=agent-paths-182313261298-use2
```

| # | Comando | Cria/altera | Custo |
|---|---|---|---|
| D1 | `aws s3 sync bundle s3://$B/agents/ --region us-east-2 --exclude "*__pycache__*"` | sobe `databricks-analyst/` (7 arquivos) e reenvia o demo | ~US$ 0 |
| D2 | `aws cloudformation deploy --region us-east-2 --stack-name agent-paths-lab2 --template-file cfn/lab2-durable-base.yaml --capabilities CAPABILITY_NAMED_IAM --tags $TAGS --parameter-overrides DatabricksSsmPrefix=/agent-paths/databricks` | a role ganha `ssm:GetParameter` só em `/agent-paths/databricks/*` e `kms:Decrypt` só `ViaService=ssm.us-east-2` | US$ 0 |
| D3 | `aws ssm put-parameter --region us-east-2 --name /agent-paths/databricks/token --type SecureString --value "$DATABRICKS_TOKEN" --tags Key=owner,Value=matheus Key=lab,Value=agent-paths Key=project,Value=agent-paths` | 1 parâmetro SecureString (chave `aws/ssm`) | US$ 0 (standard, [SSM pricing](https://aws.amazon.com/systems-manager/pricing/)) |
| D4 | `aws lambda update-function-configuration --region us-east-2 --function-name agentpaths-durable --environment 'Variables={MODEL_KEY=test,BUNDLE_BUCKET='$B',AGENTS_PREFIX=agents,PYDANTIC_AI_NO_BANNER=1,DATABRICKS_HOST=https://dbc-XXXX.cloud.databricks.com,DATABRICKS_WAREHOUSE_ID=<warehouse-id>,DATABRICKS_SSM_PREFIX=/agent-paths/databricks,DATABRICKS_AUTH_MODE=pat}'` e `aws lambda wait function-updated-v2 ...` | env do `$LATEST` | US$ 0 |
| D5 | `aws lambda update-function-code --region us-east-2 --function-name agentpaths-durable --zip-file fileb://infra/build/agent.zip --publish` (+ `wait function-updated-v2`) | versão 2 (a 1 continua intacta para rollback) | US$ 0 |
| D6 | `aws lambda update-alias --region us-east-2 --function-name agentpaths-durable --name live --function-version 2` | alias `live` aponta para a versão 2 | US$ 0 |
| D7 | `aws lambda invoke ... :live --durable-execution-name dbx-001 --payload '{"agent":"databricks-analyst","sql":"SELECT current_date() AS hoje"}'` | 1 execução durável, 1 statement no warehouse | < US$ 0,001 AWS + warehouse dele |
| D8 | `invoke` de `demo-analyst` (regressão) e de `{"agent":"databricks-analyst","sql":"DROP TABLE x"}` (guard: não chama o Databricks) | 2 execuções | < US$ 0,002 |

**Rollback sem custo:** `aws lambda update-alias ... --function-version 1`.

**Destroy extra:** `aws ssm delete-parameter --region us-east-2 --name /agent-paths/databricks/token` e **revogar o PAT no Databricks** (Settings → Developer → Access tokens). O destroy do §7 continua valendo.

**Custo:** AWS, menos de US$ 0,005 no total (SSM standard grátis; Lambda e operações durable como no 2A). **Databricks:** cada consulta consome o warehouse dele. No Free Edition não há cobrança (cota limitada, warehouse serverless 2X-Small pode subir frio e levar alguns segundos). Se fosse um workspace pago, o warehouse serverless gasta DBU enquanto roda, mais o auto-stop **[taxa por DBU NÃO VERIFICADA]**. Um `SELECT current_date()` é alguns segundos.

**Riscos abertos:** (1) o `kms:Decrypt` com `ViaService` + `CallerAccount` não foi provado em execução (só o D7 prova; se falhar com AccessDenied no KMS, ajusto a política e reporto, sem mudar o recurso); (2) o PAT dá acesso total do usuário, a barreira é o guard + revogação; (3) se o workspace tiver IP access list, a Lambda (IP público variável) será barrada, o que o D7 mostraria como HTTP 403; (4) `DATABRICKS_WAIT_TIMEOUT_S=30` + cold start de S3 cabem no timeout de 60 s da função, mas uma consulta que exceda 30 s é **cancelada** (volta `CANCELED` ao modelo).

**CMA (Lab 1):** `render.py` já gera o agente do `databricks-analyst` para o `ant apply` e o schema `run_sql_readonly.json` está no formato custom tool, mas o `cma_lab.py` só executa a tool `get_time`; para o CMA rodar o SQL falta ligar essa tool ao `run_sql_readonly.py` (não feito, o Lab 1 está bloqueado de qualquer forma).

---

## 11. Extensão: agente `taxi-analyst` (task de análise -> relatório no S3)

Preparado em 03/12/2026 (22:15, America/Sao_Paulo). **Só local; nada aplicado na AWS.** Leituras no Databricks real: `SHOW TABLES`, `DESCRIBE`, 1 agregação de estatísticas, e depois as 3 consultas do plano (warehouse Free, sem custo).

### 11.1. Schema real de `samples.nyctaxi.trips`

`SHOW TABLES IN samples.nyctaxi` devolve **só `trips`**. `DESCRIBE`: `tpep_pickup_datetime timestamp`, `tpep_dropoff_datetime timestamp`, `trip_distance double`, `fare_amount double`, `pickup_zip int`, `dropoff_zip int`. Medido: **21.932 corridas**, de 2016-01-01 00:04 a 2016-02-29 23:51, 128 CEPs de embarque, tarifa média US$ 12,35, distância média 2,85 mi. **Não existem** gorjeta, forma de pagamento, passageiros, valor total nem bairro (o pedido de "gorjeta" não dá para atender; a skill e o relatório dizem isso). Saída bruta: `lab/checks/nyctaxi-schema.json`.

### 11.2. Como funciona

- Evento: `{"agent":"taxi-analyst","task":"..."}`. Saída: `s3://agent-paths-182313261298-use2/outputs/taxi-analyst/<execution_name>/report.md` (+ `data.json`). O `<execution_name>` é o `--durable-execution-name` da invocação (extraído do ARN da execução, formato real confirmado).
- `write_report_s3(name, content_md, data_json?)`: o **modelo não escolhe bucket, prefixo nem chave** (agente e execução vêm do handler, sanitizados). `name` é só o título (vai em metadata). SSE-S3, sem ACL, tags `owner/lab/project`, limites de 200 KB (md) e 500 KB (json válido). É um step durável; chave fixa por execução, então o replay repete o mesmo objeto.
- `run_sql_readonly` reaproveitado (arquivo idêntico, verificado por hash no teste), com `DATABRICKS_ALLOWED_SCHEMAS=samples.nyctaxi` **por agente**: o handler aplica os defaults do `runtimes/lambda.yaml` a cada execução (o ambiente da Lambda tem prioridade), então `databricks-analyst` (bakehouse) e `taxi-analyst` (nyctaxi) coexistem no mesmo container sem herdar a config um do outro (testado).
- **Modo test (sem tokens):** `FunctionModel` determinístico roda o plano fixo de `runtimes/lambda.yaml` (3 SQLs agregados: corridas e tarifa por hora, tarifa por faixa de distância, top 10 CEPs de embarque), monta o `report.md` em Python e chama `write_report_s3`. Passos: 3 × `call_tool:run_sql_readonly` + 1 × `call_tool:write_report_s3` + chamadas `model.request`.
- **Modelo real depois:** `MODEL_KEY=haiku-direct` (chave Anthropic em SSM, já suportado no handler/CFN) ou `haiku` (Bedrock, hoje bloqueado). O `AGENTS.md` e a skill `analise-corridas` já instruem o loop (até 4 SQLs agregados, depois `write_report_s3` uma vez). Nada de código novo; só trocar o env e publicar versão.

### 11.3. Arquivos

`lab/bundle/taxi-analyst/` (`AGENTS.md`, `skills/analise-corridas/SKILL.md`, `tools/run_sql_readonly.json` + `tools/write_report_s3.json` + `tools/python/*.py`, `memory/schema-notes.md`, `runtimes/lambda.yaml`, `runtimes/cma-bedrock.yaml`), `lab/lambda/handler.py` (agente `taxi-analyst`, nome da execução, config por agente, modelo roteirizado de relatório), `lab/lambda/test_taxi.py` (moto + Databricks falso), `lab/lambda/test_taxi_real.py` (opcional, Databricks real + moto), `lab/lambda/fake_databricks.py` (respostas customizáveis), `lab/cfn/lab2-durable-base.yaml` (`s3:PutObject` + `s3:PutObjectTagging` só em `outputs/*`), `lab/cfn/shared-bucket.yaml` (lifecycle só em `outputs/`), `lab/build/agent.zip` (14 MB), exemplos em `lab/checks/exemplo-report-real.md` e `exemplo-report-fake.md`.

**Achado importante:** o bucket **hoje** expira **todos** os objetos em 7 dias (regra sem filtro), inclusive `agents/`. O bundle subido em 03/12 sumiria por volta de **10/12** e a Lambda falharia no cold start. O T1 abaixo limita a expiração a `outputs/`.

**IAM:** o pedido era só `s3:PutObject`. Acrescentei `s3:PutObjectTagging`, porque um PutObject com tags (`owner/lab/project`) exige essa ação. Continua restrito a `outputs/*`; o `GetObject` de `agents/*` não mudou.

### 11.4. Testes locais (03/12/2026 22:15)

`test_taxi.py` **23/23**; `test_run_sql.py` 54/54; `test_local.py` 5/5 (regressão dos dois agentes anteriores). O de taxi cobre: grava `report.md` + `data.json` na chave fixa; SSE-S3; título sanitizado; tags; sem grant público; repetição idempotente (2 objetos no total); `execution_name` malicioso (`../../agents/x; rm -rf /`) sanitizado e preso a `outputs/taxi-analyst/`; JSON inválido, vazio e md > 200 KB recusados sem gravar; sem contexto do handler levanta erro; execução durável completa com 3 SQLs embrulhados em LIMIT + 1 write; token não vaza no relatório; allowlist recusa `samples.bakehouse`; extração do nome da execução do ARN real. Execução opcional contra o **Databricks real** (3 SELECTs): SUCCEEDED e relatório com dados reais.

### 11.5. Comandos mutantes (cada um precisa de "sim")

Mesmo preâmbulo do §10.3 (unset das `AWS_*`, `HOME=/home/box`, `cd lab`).

| # | Comando | Efeito | Custo |
|---|---|---|---|
| T1 | `aws cloudformation deploy --region us-east-2 --stack-name agent-paths-shared --template-file cfn/shared-bucket.yaml --tags owner=matheus lab=agent-paths project=agent-paths` | lifecycle só em `outputs/` (agents/ deixa de expirar) | US$ 0 |
| T2 | `aws s3 sync bundle s3://agent-paths-182313261298-use2/agents/ --region us-east-2 --exclude "*__pycache__*"` | sobe `taxi-analyst/` (9 arquivos) | ~US$ 0 |
| T3 | `aws cloudformation deploy --region us-east-2 --stack-name agent-paths-lab2 --template-file cfn/lab2-durable-base.yaml --capabilities CAPABILITY_NAMED_IAM --tags owner=matheus lab=agent-paths project=agent-paths --parameter-overrides DatabricksSsmPrefix=/agent-paths/databricks` | role ganha PutObject/PutObjectTagging em `outputs/*` (**manter o parâmetro do Databricks**, senão as permissões SSM/KMS somem) | US$ 0 |
| T4 | `aws lambda update-function-configuration --region us-east-2 --function-name agentpaths-durable --timeout 120` + `aws lambda wait function-updated-v2 --region us-east-2 --function-name agentpaths-durable` | timeout 60 -> 120 s (3 SQLs com warehouse frio); env não muda. **Opcional** | US$ 0 (só o teto) |
| T5 | `aws lambda update-function-code --region us-east-2 --function-name agentpaths-durable --zip-file fileb://infra/build/agent.zip --publish` + `wait function-updated-v2` | versão **3** (1 e 2 ficam para rollback) | US$ 0 |
| T6 | `aws lambda update-alias --region us-east-2 --function-name agentpaths-durable --name live --function-version 3` | `live` -> 3 | US$ 0 |
| T7 | `aws lambda invoke --region us-east-2 --function-name agentpaths-durable:live --durable-execution-name taxi-001 --cli-binary-format raw-in-base64-out --payload '{"agent":"taxi-analyst","task":"Qual o padrão de demanda e de tarifa por hora do dia e por distância?"}' /tmp/out-taxi.json` | 1 execução durável, 3 statements no warehouse, 2 objetos no S3 | AWS < US$ 0,001; Databricks Free |
| T8 | `invoke` de regressão: `demo-analyst` e `databricks-analyst` (`SELECT current_date()`), nomes `reg-demo-002`/`dbx-002` | 2 execuções | < US$ 0,002 |

Leituras depois do T7 (sem "sim" extra): `aws s3 ls s3://agent-paths-182313261298-use2/outputs/taxi-analyst/taxi-001/`, `aws s3api head-object` (SSE), `aws s3api get-object-tagging`, `aws s3 cp s3://.../report.md -`, `aws lambda get-durable-execution-history`.

**Rollback:** `update-alias ... --function-version 2`. A role extra (PutObject em `outputs/*`) é inofensiva sem a versão 3.

**Custo total:** AWS < US$ 0,005 (operações durable ~US$ 0,0001 por execução, 2 PUTs de S3 ~US$ 0,00001, KB de armazenamento). Databricks: Free Edition, sem cobrança; em workspace pago seria DBU do warehouse **[taxa NÃO VERIFICADA]**.

### 11.6. Destroy

O destroy do §7/§10 **já cobre `outputs/`**: `aws s3 rm s3://agent-paths-182313261298-use2 --recursive` apaga todas as chaves do bucket (verificado: o bucket **não tem versionamento**, então não sobra nada; um `--dryrun` lista tudo sob `agents/`, e `outputs/` entra do mesmo jeito), e o `delete-stack agent-paths-shared` precisa do bucket vazio. Os relatórios também expiram sozinhos em 7 dias (depois do T1).

## 12. Viewer, observabilidade e OpenRouter (futuro)
Ver `lab/viewer/README.md` (uso), `lab/viewer/OBSERVABILIDADE.md` (opções, custos, propostas e nota do OpenRouter).
T1–T8 executados em 2026-12-03 (função v3, alias live→3, lifecycle só em outputs/).
