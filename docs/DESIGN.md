# Dois caminhos para agentes Claude na AWS + bundle portável em S3

> AWS Sensei · 03/12/2026 · **só pesquisa e desenho, nenhum recurso criado ou alterado.**
> Conta 182313261298 (Organization o-g2gerfs92x, SCP p-py84o1m0). **Atualizado em 03/12/2026 21:30 (America/Sao_Paulo) com checagens reais de leitura em us-east-2** (§6.0): a CLI foi reinstalada (v2.43.2) e o login está válido. Itens ainda sem prova estão marcados **[NÃO VERIFICADO]**.
> Reaproveita: `/workspace/agent-runner-antifraude/review-aws-sensei.md` (IAM do AgentCore, MMDS, Terraform, custos) e `/workspace/asaas-evals-platform/aws-design.md`.

---

## 0. Resumo executivo

1. **Região: `us-east-2` (Ohio), sem alternativa.** Verificado: o SCP nega por completo Lambda, Logs, Bedrock, AgentCore, ECR, EC2, Scheduler e tagging em outras regiões (testei us-east-1, us-west-2, eu-west-1 e sa-east-1). Em us-east-2 tudo isso responde.
2. **Caminho 1 mudou de figura em 01/12/2026: existe "Claude Managed Agents for Amazon Bedrock" (preview).** É o harness gerenciado da Anthropic, operado pela AWS. O loop do agente roda no Bedrock e as tools rodam numa AgentCore Runtime sua ou num *tool runner* self-hosted. Não há cobrança adicional no preview: paga só tokens e os recursos AWS usados. É o "managed Claude agents" que o Matheus quer, e já aceita skills montadas de S3.
3. **Caminho 2 tem integração oficial:** `pydantic-ai-harness[aws-lambda]` → `AWSLambdaDurability`. Cada request ao modelo, cada tool call e cada MCP call vira um *step* durável da Lambda, e aprovações humanas suspendem a execução sem cobrar compute. Não precisa de Temporal, DBOS nem Prefect.
4. **Free Tier: a infra cabe (ou custa centavos); tokens não.** Lambda, DynamoDB e CloudWatch Logs têm cota *Always Free*. As operações durable, o S3, a ECR e a AgentCore Runtime custam centavos num lab. **Os tokens do Claude são sempre pagos.**
5. **Créditos: a conta TEM créditos (verificado).** `freetier get-account-plan-state` retorna plano **FREE, ACTIVE, US$ 139,57 de crédito restante, expira em 04/05/2027**. Isso corrige a minha suposição anterior, de que membro de Organization não teria créditos. Pegadinhas do Free plan: a conta fecha quando o crédito acaba ou em 6 meses, e a doc diz que o Free plan não acessa serviços que possam consumir todo o crédito.
6. **NOVO BLOQUEIO (verificado): o Claude não está liberado nesta conta.**
   - `GET /anthropic/v1/agents` no CMA devolve **403 "This service is not available for this account. For access options, contact AWS Sales"** (testei com dois clientes, `ant` e SigV4 próprio).
   - **Todas as cotas de inferência do Bedrock estão aplicadas em 0** em us-east-2 (50 de 50 cotas Anthropic; o default da AWS para Haiku 5.5 é 10.000.000 tokens/min). A doc fala em "acesso adicional por conta" que só o AWS Sales libera.
   - Consequência: **Lab 1 (CMA) fica bloqueado hoje**, e o Lab 2B via Bedrock também. **O Lab 2A (Lambda durable com TestModel, sem tokens) roda hoje**, e já passou no emulador local oficial.
7. **Recomendação:**
   - Escrever os agentes **uma vez**, no formato `ant`, num bundle em S3 (já existe um de exemplo em `lab/bundle/demo-analyst/`).
   - **Executar já o Lab 2A** (infra de centavos, zero token) para provar durable + loader do bundle.
   - Para gastar token no Lab 2B, ou (a) pedir ao AWS Sales/Support o desbloqueio do Bedrock, ou (b) usar a API da Anthropic direta, com a chave em SSM (gasto fora da AWS).
   - O Lab 1 só destrava quando o Bedrock/CMA for liberado para a conta. Alternativa: uma conta standalone nova, que ganha os US$ 100 a 200 e pode não ter o bloqueio **[NÃO VERIFICADO]**.


---

## 1. Tabela comparativa

| | **Caminho 1: Claude Managed Agents (Bedrock) + AgentCore** | **Caminho 2: Lambda durable + Pydantic AI** |
|---|---|---|
| O que é | Loop de agente gerenciado (Anthropic, operado pela AWS) com API `/anthropic/v1/` assinada com SigV4. As tools rodam numa AgentCore Runtime (1 container por sessão) ou num tool runner self-hosted. MCP só via AgentCore Gateway. | Função Lambda com `--durable-config`. O agente é Pydantic AI com a capability `AWSLambdaDurability`, o loop é seu (código Python) e o checkpoint/replay é da Lambda. |
| Região | us-east-2 (CMA está em 14 regiões, incluindo us-east-2 e sa-east-1) | us-east-2 (durable em 31+ regiões, mas o SCP bloqueia Lambda em us-east-1 e sa-east-1) |
| Modelos | Só Claude, por *inference profile ID* (`us.`/`global.`). Nome cru é recusado. | Qualquer um: Bedrock (Claude, Nova…), Anthropic API direta, OpenAI etc. |
| Custo de serviço | CMA: **sem cobrança adicional no preview** (pode mudar no GA) | Lambda: Always Free 1M req + 400k GB-s/mês. **Durable: US$ 8/M operações + US$ 0,25/GB escrito + US$ 0,15/GB-mês retido** (sem free tier). |
| Custo de infra no lab | Self-hosted: **~US$ 0** (só IAM). Com AgentCore Runtime: vCPU/GB por segundo de sessão + ECR (cobrada parada) + Logs. | Centavos (operações durable + S3). DynamoDB e Logs no Always Free. |
| Tokens | Pagos (Bedrock). A política `auto` gasta tokens extras para avaliar cada tool call. | Pagos (Bedrock ou Anthropic API). Pode usar modelo barato ou de outro provedor. |
| Complexidade | Baixa no loop (zero código de loop). Média no setup: 3 roles, imagem do tool runner (se AgentCore) e caller com role. | Média: você escreve o handler, o loader do bundle e as tools. Precisa de passos determinísticos no replay. |
| Lock-in | Alto: API da Anthropic + AgentCore + IAM da AWS. Preview, com nomes de ações IAM que podem mudar. | Baixo no agente (Pydantic AI troca de engine/provedor). Médio na durabilidade (SDK da Lambda). |
| Durabilidade | Sessão stateful no serviço (histórico guardado até você apagar). Steer/interrupt. Container trocado após idle. **Não é checkpoint de passo como no durable.** [NÃO VERIFICADO: comportamento exato em falha do tool runner] | Checkpoint por step, replay automático, execução até **1 ano**, *waits* sem compute, aprovação humana via callback. Limites: 30.000 operações e 100 MB de estado por execução. |
| Skills | Pastas com `SKILL.md` no tool runner: `sandbox_path` ou **`s3_mount` (só em AgentCore Runtime V2)**. Máximo de 100 skills por sessão, 20 paths. | `Skills()` do pydantic-ai-harness lê `SKILL.md` de um diretório local (ex.: `/tmp/bundle/skills` sincronizado do S3) |
| Memória | Memory stores gerenciados (API) | O que você quiser: S3 (`memory/`), DynamoDB, ou `StepPersistence` do harness |
| Pronto pra dado real do Asaas? | **Não**: preview, sem direitos de auditoria até o GA, JWT/OBO só em preview privado | Sim, em tese (serviços GA). Depende do provedor do modelo. |

Fontes principais: [CMA on Bedrock](https://docs.aws.amazon.com/bedrock/latest/userguide/claude-managed-agents-bedrock.html), [limitações do preview](https://docs.aws.amazon.com/bedrock/latest/userguide/claude-managed-agents-bedrock-limitations.html), [Lambda durable](https://docs.aws.amazon.com/lambda/latest/dg/durable-functions.html), [Lambda pricing](https://aws.amazon.com/lambda/pricing/), [Pydantic AI · AWS Lambda Durability](https://pydantic.dev/docs/ai/harness/aws-lambda/).

---

## 2. Caminho 1: "AWS Managed Claude Agents"

### 2.1 Opções que existem hoje

| Opção | O que é | Serve para nós? |
|---|---|---|
| **Claude Managed Agents for Amazon Bedrock (preview, 01/12/2026)** | API de Managed Agents da Anthropic servida pelo Bedrock (`https://bedrock.us-east-2.amazonaws.com/anthropic/v1`, header `anthropic-beta: managed-agents-2026-04-01`). Recursos: agents, sessions, memory stores e projects. **Sem** environments API, vaults, files API, skills API, deployments agendados, web_search/web_fetch ou webhooks. | **Sim, é a recomendação do caminho 1.** É o formato `ant`, e o `ant apply --bedrock-region` gerencia agents e memory stores. |
| **AgentCore harness (GA)** | Loop gerenciado da AWS, baseado em Strands, configurado por declaração (modelo, tools, skills de Git/S3, memória). Qualquer modelo do Bedrock, OpenAI, Gemini ou LiteLLM. Sem cobrança própria, só as capabilities do AgentCore. | Alternativa se quiser multi-modelo gerenciado. **Não usa o formato `ant`.** |
| **AgentCore Runtime + Claude Agent SDK (DIY)** | Seu container com Claude Agent SDK (ou Claude Code headless) em `CLAUDE_CODE_USE_BEDROCK=1`. Você opera o loop. Já revisado em `review-aws-sensei.md` (MMDS, IAM, Terraform). | Possível, mas o CMA entrega o mesmo sem você manter o loop. [NÃO VERIFICADO nesta sessão: flags atuais do Agent SDK] |
| **Bedrock Agents (clássico)** | Agentes com *action groups* e OpenAPI/Lambda. Sem formato de skills e sem sandbox de código. | Não recomendo: legado em relação a AgentCore e CMA. [NÃO VERIFICADO: preço atual, que historicamente era só modelo + recursos] |

### 2.2 Como o CMA roda (arquitetura proposta)

```mermaid
flowchart LR
  dev["Matheus / CI<br/>ant apply --bedrock-region us-east-2<br/>(agents/, memory_stores/)"] -->|SigV4, role| cma
  app["App / script / EventBridge Scheduler<br/>(cria sessão, manda user.message)"] -->|SigV4, role caller| cma
  subgraph bedrock["Amazon Bedrock (us-east-2), operado pela AWS"]
    cma["Claude Managed Agents<br/>loop do agente + histórico + memory stores"]
    model["Claude via us./global. inference profile"]
    cma -->|assume session role| model
  end
  subgraph acct["Sua conta 182313261298"]
    subgraph optA["Opção A: self-hosted (lab, ~US$0 infra)"]
      tr1["cma-tool-runner (box/notebook, em container)<br/>skills em /opt/bundle/skills (sync do S3)"]
    end
    subgraph optB["Opção B: AgentCore Runtime V2 (custo por sessão)"]
      tr2["tool runner image (ECR)<br/>1 container/sessão"]
      s3m[("S3 bundle<br/>s3_mount read-only skills/<br/>outputs/&lt;session&gt;/")]
      tr2 --- s3m
    end
    gw["AgentCore Gateway (opcional)<br/>MCP → Lambda/APIs"]
  end
  cma -->|bash/file tools| tr1
  cma -->|bash/file tools| tr2
  cma -->|MCP tools| gw
  tr1 -.->|conexão de saída TLS<br/>bedrock:CreateAnthropicSessionConnection| cma
```

Pontos verificados na doc:
- **Roles.**
  - *Session role* `ClaudeManagedAgentsSessionRole`: precisa da tag `ManagedAgentsExecutionRole=enabled` e de `bedrock:InvokeModel*` no projeto.
  - *Tool runner role*: no AgentCore, roda o container. No self-hosted, deve ter **só** `bedrock:CreateAnthropicSessionConnection`.
  - *Caller policy*: só credencial de **IAM role** chama a API, e IAM user ou root recebe 403. ([setup](https://docs.aws.amazon.com/bedrock/latest/userguide/claude-managed-agents-bedrock-account-setup.html), [self-hosted](https://docs.aws.amazon.com/bedrock/latest/userguide/claude-managed-agents-bedrock-self-hosted.html)). O login via portal na `AccountFullAccessRole` já é role.
- **S3 só com AgentCore Runtime V2.** Uma sessão self-hosted que nomeia `s3_mount` é recusada. As pastas são montadas `noexec`, então scripts de skill precisam ser chamados com `bash`/`python3`. ([S3 folders](https://docs.aws.amazon.com/bedrock/latest/userguide/claude-managed-agents-bedrock-s3-folders-and-files.html))
- **Segurança.** O tool runner roda cada comando **sem sandbox**: lê os arquivos, a rede e as credenciais do usuário dele. No self-hosted, rode em container sem montar `~` e com a role "só conecta". Isso conversa com o achado de MMDS da revisão anterior.
- **Agendamento.** "Scheduled deployments" não existem no Bedrock: use EventBridge Scheduler, permitido pelo SCP só em us-east-2.
- **Orçamento de sessão.** `budget` é recusado no Bedrock. O app soma `span.model_request_end` e manda `user.interrupt` quando passa do limite.

### 2.3 Preços do caminho 1 (fontes oficiais)

| Item | Preço | Fonte |
|---|---|---|
| CMA (preview) | sem cobrança adicional; pode mudar no GA | [CMA · Charges](https://docs.aws.amazon.com/bedrock/latest/userguide/claude-managed-agents-bedrock.html) |
| AgentCore Runtime microVM v2 ARM (consumo) | US$ 0,1276/vCPU-h + US$ 0,0169/GB-h, cobrado por segundo, mínimo de 128 MB, CPU zera em I/O wait | [AgentCore pricing](https://aws.amazon.com/bedrock/agentcore/pricing/) (tabela da página; não diz se varia por região) |
| AgentCore Gateway | US$ 0,005 por 1.000 invocações; Search US$ 0,025 por 1.000 | idem |
| AgentCore Memory (STM) | US$ 1,00/GB ingerido, US$ 0,20/GB lido, US$ 0,10/GB-mês | idem |
| Policy | US$ 0,000025 por request | idem |
| Observability | preço do CloudWatch | idem |
| ECR (imagem do tool runner) | cobrada enquanto existir, mesmo sem sessão | [CMA · Charges](https://docs.aws.amazon.com/bedrock/latest/userguide/claude-managed-agents-bedrock.html); valor por GB **[NÃO VERIFICADO]**, ver [ECR pricing](https://aws.amazon.com/ecr/pricing/) |
| Free tier próprio do AgentCore | **não existe** (a página só cita os créditos para novos clientes) | [AgentCore pricing](https://aws.amazon.com/bedrock/agentcore/pricing/) |

---

## 3. Caminho 2: Lambda durable functions + Pydantic AI

### 3.1 O que está verificado

- **Lambda durable functions:**
  - Steps com retry e checkpoint, *waits* que suspendem sem cobrar compute, execução de até 1 ano, replay do início pulando os passos concluídos.
  - Runtimes: `python3.13`/`python3.14`, Node 22/24, Java 17+, .NET 8/10, ou container.
  - Sobe com `--durable-config '{"ExecutionTimeout":3600,"RetentionPeriodInDays":7}'`.
  - Fontes: [overview](https://docs.aws.amazon.com/lambda/latest/dg/durable-functions.html), [runtimes](https://docs.aws.amazon.com/lambda/latest/dg/durable-supported-runtimes.html).
- **IAM.** A role de execução precisa de `lambda:CheckpointDurableExecution` e `lambda:GetDurableExecutionState` (a managed policy `AWSLambdaBasicDurableExecutionRolePolicy` inclui essas duas + Logs). No least-privilege, escopo `function:<nome>:*`. ([security](https://docs.aws.amazon.com/lambda/latest/dg/durable-security.html))
- **Versão publicada.** Invoque sempre uma **versão publicada ou alias**: execuções em andamento ficam presas à versão que as iniciou.
- **Pydantic AI:**
  - A página de [durable execution](https://pydantic.dev/docs/ai/capabilities/durable_execution/overview/) lista 10 engines, **incluindo AWS Lambda** (`pydantic-ai-harness[aws-lambda]` → `AWSLambdaDurability`, co-mantida por Pydantic e AWS).
  - Detalhes em [harness/aws-lambda](https://pydantic.dev/docs/ai/harness/aws-lambda/):
    - O agente precisa de `name`, e cada toolset precisa de `id` único.
    - **Só é durável se entrar por `durable_agent_handler`/`run_durable`.** `run_sync` roda sem durabilidade e sem aviso.
    - Aprovação humana: `HandleDeferredToolCalls` cria um callback da Lambda. A resposta volta com `send-durable-execution-callback-success`.
    - Limites: 30.000 operações e 100 MB de estado por execução. Devolva *referências* (chave S3), não blobs.
    - Retries empilham. Desligue um lado, por exemplo com `model_settings={'max_retries': 0}`.
    - Não use `asyncio.gather` entre runs, porque o replay casa pela ordem.
  - O harness está em 0.x, então a API pode mudar entre minors: fixe a versão.

### 3.2 Arquitetura proposta

```mermaid
flowchart LR
  caller["aws lambda invoke --qualifier live<br/>(lab, sem API Gateway)"] --> fn
  subgraph use2["us-east-2"]
    fn["Lambda durable (python3.13, arm64)<br/>Pydantic AI Agent + AWSLambdaDurability<br/>loader do bundle"]
    log[("Lambda checkpoint log<br/>(gerenciado pela Lambda)")]
    fn <-->|steps: model request,<br/>tool call, MCP call| log
    s3[("S3 bundle<br/>agents/&lt;nome&gt;/")]
    ddb[("DynamoDB (provisioned 1/1)<br/>memória / runs")]
    ssm[("SSM Parameter Store<br/>SecureString (API key, se houver)")]
    cw[("CloudWatch Logs<br/>retenção 1 dia")]
    fn -->|GetObject no cold start → /tmp| s3
    fn --> ddb
    fn --> ssm
    fn --> cw
  end
  fn -->|opção A| bedrock["Bedrock Claude<br/>(us./global. profile)"]
  fn -->|opção B| anth["Anthropic API direta<br/>(fora da AWS)"]
  approver["Aprovador humano"] -->|send-durable-execution-callback-success| fn
```

### 3.3 Preços do caminho 2 (fontes oficiais)

| Item | Preço / Free tier | Fonte |
|---|---|---|
| Lambda requests + compute | **Always Free:** 1M req + 400.000 GB-s/mês. Depois US$ 0,20/M req e US$ 0,0000133334/GB-s (exemplo ARM us-east-1 da página) | [Lambda pricing](https://aws.amazon.com/lambda/pricing/), [free compute](https://aws.amazon.com/free/compute/) |
| **Durable operations** | US$ 8,00 por milhão (start, step, wait…), **sem free tier** | [Lambda pricing](https://aws.amazon.com/lambda/pricing/) |
| Durable: dados escritos / retidos | US$ 0,25/GB · US$ 0,15/GB-mês; retenção de 1 a 90 dias (padrão 14) | idem |
| Replays | cada sub-invocação conta como request + compute normal | idem |
| Tempo esperando o modelo **dentro** de um step | é duração da Lambda, então **cobra** (só *waits* suspendem) | inferido da doc de pricing + harness |
| DynamoDB | Always Free: 25 GB + 25 RCU/25 WCU **provisionados** (on-demand não entra no free) | [free tier whitepaper](https://docs.aws.amazon.com/whitepapers/latest/how-aws-pricing-works/get-started-with-the-aws-free-tier.html) |
| CloudWatch Logs | Always Free: 5 GB/mês | [CloudWatch pricing](https://aws.amazon.com/cloudwatch/pricing/) |
| SSM Parameter Store (standard) | **sem custo adicional** (SecureString com a chave `aws/ssm`) | [SSM pricing](https://aws.amazon.com/systems-manager/pricing/) |
| Secrets Manager | US$ 0,40/segredo-mês + US$ 0,05 por 10k chamadas, então **evitar no lab** | [Secrets Manager pricing](https://aws.amazon.com/secrets-manager/pricing/) |
| S3 | **não é Always Free** (os 5 GB eram do free tier temporário). Um bundle de KB custa centavos. Valor/GB **[NÃO VERIFICADO aqui]** | [S3 pricing](https://aws.amazon.com/s3/pricing/) |

---

## 4. Tokens: custo mínimo realista e alternativas

**Bedrock não tem free tier de tokens.** Preços de lista da Anthropic (API direta, roteamento global) na [página de preços](https://platform.claude.com/docs/en/about-claude/pricing). A Anthropic diz que o Bedrock tem preço próprio, e o *regional* (`us.`) costuma ter acréscimo sobre o `global.`. **[NÃO VERIFICADO na página da AWS]**: confirmar em [Bedrock pricing](https://aws.amazon.com/bedrock/pricing/).

| Modelo | Input / Output por MTok (Anthropic, global) | Uma "rodada de lab" (100k in + 10k out) |
|---|---|---|
| Claude Haiku 5.5 (prompt ≤ 100k) | US$ 0,10 / US$ 0,50 | **≈ US$ 0,015** |
| Claude Sonnet 5.5 | US$ 2 / US$ 10 | ≈ US$ 0,30 |
| Claude Opus 5.5 | US$ 4 / US$ 20 | ≈ US$ 0,60 |

- Lab de 100 rodadas com Haiku ≈ **US$ 1,50 em tokens**. Com Sonnet ≈ US$ 30.
- Os modelos 4.7+ usam um tokenizer que gera ~30% mais tokens.
- No CMA com política `auto`, cada tool call gasta tokens extras para ser avaliada.

Alternativas para baixar ou desviar o custo:
1. **Haiku 5.5** como padrão de lab, e Sonnet só para avaliar qualidade.
2. **Caminho 2 com Anthropic API direta** (`anthropic:claude-haiku-5-5` no Pydantic AI). A chave fica em SSM SecureString (grátis). O gasto sai da conta Anthropic, não da AWS, e evita Marketplace e SCP do Bedrock.
3. **Outro provedor ou modelo** (o Pydantic AI é agnóstico: Nova no Bedrock, OpenAI, Gemini). Escolha pelo [registro de modelos](https://pydantic.dev/models/). Isso **não** existe no caminho 1, que é só Claude.
4. **Marketplace / primeiro uso.** Claude no Bedrock é cobrado via AWS Marketplace e exige o formulário de primeiro uso da Anthropic (achado da revisão anterior). Créditos podem não cobrir **[NÃO VERIFICADO]**.

**Créditos do Free Plan (desde 15/07/2025):**
- US$ 100 no cadastro + até US$ 100 em atividades, para contas novas. O Free Plan dura 6 meses ou até acabar o crédito, e os créditos expiram em 12 meses. ([anúncio](https://aws.amazon.com/about-aws/whats-new/2025/07/aws-free-tier-credits-month-free-plan/), [planos](https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/free-tier-plans.html), [termos](https://aws.amazon.com/free/terms/))
- A doc diz que **entrar numa Organization expira os créditos e passa a conta para o Paid plan** (e que não dá mais para ganhar créditos por atividade). **A conta real contradiz isso**: está em FREE/ACTIVE com crédito. Provável explicação: foi criada já dentro da org, ou o saldo vem de outro programa **[NÃO VERIFICADO]**. ([planos](https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/free-tier-plans.html), [atividades](https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/free-tier-plans-activities.html), [re:Post](https://repost.aws/knowledge-center/aws-free-tier-account-start-expire))
- **Conclusão (corrigida): a 182313261298 está no Free plan com US$ 139,57 de crédito até 04/05/2027** (`freetier get-account-plan-state`). O crédito cobre serviços sem free tier, mas **não adianta nada enquanto o Bedrock estiver com cota 0 e o CMA bloqueado** (§6.0). Efeito colateral do Free plan: acesso restrito a serviços que possam esgotar o crédito; Marketplace é um deles. **[NÃO VERIFICADO se é isso que bloqueia o Claude]**

---

## 5. Formato portável: bundle de agente em S3 no formato `ant`

### 5.1 O que o formato `ant` é (verificado)

- Fonte: [`ant apply`](https://platform.claude.com/docs/en/cli-sdks-libraries/cli/apply), CLI ≥ 1.30.
- **Agente** = Markdown em `agents/`: o frontmatter é a config (name, model, tools, skills, multiagent) e o corpo é o **system prompt**.
- **Skill** = diretório com `SKILL.md` (frontmatter `name`, `description`).
- **Memory store** = YAML em `memory_stores/`. **Deployment** = Markdown em `deployments/`. **Environment** = YAML em `environments/`. **Vault** = `vaults/`.
- **Tools custom** = JSON (`type: custom`, `name`, `description`, `input_schema`), inseridos por glob (`./tools/*.json`).
- Referências entre recursos são por caminho relativo. O `claude-lock.json` guarda os IDs.
- O kind é inferido por: (1) `type` no topo do arquivo, (2) o diretório, ou (3) o prefixo do nome.
- **No Bedrock** (`--bedrock-region`, CLI v2.15.0+), o `ant apply` só gerencia **agents e memory stores** e **para** se encontrar skill, environment, vault ou deployment ([release v2.15.0](https://github.com/anthropics/anthropic-cli/releases)). `execution_identity` (session role) é imutável depois de criado.

Consequência para o layout: as pastas que o `ant` interpreta (`agents/`, `memory_stores/`, `deployments/`, `environments/`, `vaults/`) só podem ter arquivos válidos para o `ant`. Os manifests de runtime nossos **não vão em `deployments/`** (o `ant` leria como deployment da Anthropic e o Bedrock recusaria). Vão em `runtimes/`.

### 5.2 Layout proposto

```
s3://matheus-agents-182313261298-use2/agents/<nome>/
├── AGENTS.md                  # fonte única: frontmatter neutro + corpo = system prompt
├── agents/
│   └── <nome>.md              # gerado do AGENTS.md: frontmatter ant (model, tools, skills) + o mesmo corpo
├── skills/
│   ├── sql-readonly/
│   │   ├── SKILL.md
│   │   ├── references/schema.md
│   │   └── scripts/check.py   # chamar com python3 (mount é noexec)
│   └── relatorio/SKILL.md
├── tools/
│   ├── get_ci_status.json     # schema custom no formato Anthropic (portável)
│   ├── mcp.yaml               # gateways MCP por nome lógico → ARN/URL por runtime
│   └── python/
│       └── get_ci_status.py   # implementação para o Pydantic AI (caminho 2)
├── memory_stores/
│   └── notas.yaml             # memory store gerenciado (caminho 1)
├── memory/
│   └── seed.md                # memória "arquivo" portável (caminho 2 lê/escreve S3/DynamoDB)
├── runtimes/
│   ├── cma-bedrock.yaml       # região, environment (runtime ARN ou self-hosted), mapa de modelo
│   └── lambda-durable.yaml    # função, modelo Pydantic, durable-config, toolsets
├── evals/                     # opcional: casos de teste por agente
└── claude-lock.json           # um por conta/região (use --lock-file por alvo)
```

### 5.3 `AGENTS.md` de exemplo

```markdown
---
name: analista-sql
description: Responde perguntas de negócio com SQL somente leitura e explica o resultado.
model:
  default: claude-haiku-5-5          # nome lógico; cada runtime traduz (runtimes/*.yaml)
skills: [sql-readonly, relatorio]     # pastas em skills/
tools: [get_ci_status]                # schemas em tools/*.json
mcp: [sql-gateway]                    # nomes lógicos em tools/mcp.yaml
memory: notas                         # memory_stores/notas.yaml (CMA) ou memory/ (Pydantic)
limits:
  max_turns: 20
  max_tokens_per_run: 200000          # o runner corta (CMA não tem budget no Bedrock)
---

Você é um analista de dados. Responda em pt-BR, direto.

Regras:
- Só leitura. Nunca rode DDL/DML. Use a tool `run_sql_readonly` via MCP.
- Antes de consultar, carregue a skill `sql-readonly` e confira o schema.
- Cite a query usada e o número de linhas retornadas.
- Se a pergunta exigir dado pessoal, recuse e explique.
```

`agents/analista-sql.md` (gerado para o CMA no Bedrock):

```markdown
---
name: analista-sql
model: us.anthropic.claude-haiku-5-5       # verificado: perfil ACTIVE em us-east-2 (list-inference-profiles, 03/12/2026)
execution_identity: { type: aws_role, role_arn: arn:aws:iam::182313261298:role/ClaudeManagedAgentsSessionRole }   # forma confirmada no cma-env.py da AWS
tools:
  - type: agent_toolset_20260401
    default_config: { permission_policy: always_ask }
  - ../tools/*.json
skills:
  - type: s3_mount                           # AgentCore Runtime V2
    s3_uri: s3://matheus-agents-182313261298-use2/agents/analista-sql/skills/
    region: us-east-2
    mount_path: /mnt/skills
  # self-hosted: { type: sandbox_path, path: /opt/bundle/skills }
---
(mesmo corpo do AGENTS.md)
```

> Por que não apontar o `ant` direto para `AGENTS.md`? Até daria (`type: agent` no frontmatter), mas o frontmatter neutro tem campos (`mcp`, `memory`, `limits`) que a API recusaria. Um gerador de ~50 linhas (`render.py`) produz `agents/<nome>.md` por alvo, e o `AGENTS.md` continua sendo a fonte. **[NÃO VERIFICADO: se a API ignora ou recusa campos desconhecidos]**

### 5.4 Como cada runtime carrega o bundle

**Caminho 1 (CMA):**
1. `ANTHROPIC_BEDROCK_REGION=us-east-2 ant apply agents/ memory_stores/ --lock-file claude-lock.use2.json` cria e atualiza o agente. É a única etapa com escrita, e passa pelo plano + aprovação do `ant`.
2. Skills: `s3_mount` (Runtime V2) ou `aws s3 sync` para `/opt/bundle` + `sandbox_path` (self-hosted).
3. Tools custom (`tools/*.json`) são executadas **pelo seu app**, que recebe o evento e devolve o resultado. MCP vem só de AgentCore Gateway.

**Caminho 2 (Pydantic AI na Lambda):** loader no cold start.

```python
# handler.py (esboço; não executado)
import pathlib, json, yaml, boto3
from aws_durable_execution_sdk_python import DurableContext, durable_execution
from pydantic_ai import Agent
from pydantic_ai.workspaces import LocalWorkspaceBackend
from pydantic_ai_harness import Skills
from pydantic_ai_harness.aws_lambda import AWSLambdaDurability, durable_agent_handler

BUNDLE = pathlib.Path('/tmp/bundle')

def sync_bundle(bucket: str, prefix: str) -> None:        # roda fora de step, no cold start (idempotente)
    s3 = boto3.client('s3')
    for page in s3.get_paginator('list_objects_v2').paginate(Bucket=bucket, Prefix=prefix):
        for o in page.get('Contents', []):
            dest = BUNDLE / o['Key'][len(prefix):]
            dest.parent.mkdir(parents=True, exist_ok=True)
            s3.download_file(bucket, o['Key'], str(dest))

def load_agent() -> Agent:
    fm, body = parse_frontmatter((BUNDLE / 'AGENTS.md').read_text())   # helper simples
    rt = yaml.safe_load((BUNDLE / 'runtimes/lambda-durable.yaml').read_text())
    agent = Agent(
        rt['model_map'][fm['model']['default']],   # ex.: 'bedrock:us.anthropic.claude-haiku-5-5' ou 'anthropic:claude-haiku-5-5'
        name=fm['name'],
        instructions=body,
        capabilities=[
            Skills('skills', workspace=LocalWorkspaceBackend(BUNDLE), read_files=True),
            AWSLambdaDurability(),
        ],
        model_settings={'max_retries': 0},           # retry fica com o step durável
    )
    register_tools(agent, BUNDLE / 'tools')          # json schema + implementação em tools/python
    return agent

sync_bundle('matheus-agents-182313261298-use2', 'agents/analista-sql/')
AGENT = load_agent()

@durable_execution
@durable_agent_handler
async def handler(event, context: DurableContext) -> str:
    result = await AGENT.run(str(event['prompt']))
    return result.output
```

Fontes do loader: [Skills](https://pydantic.dev/docs/ai/harness/skills/) (lê `SKILL.md` de diretório, `workspace=LocalWorkspaceBackend(...)`, `read_files=True`; **não roda scripts** sem `Shell`) e [Agent Specs](https://pydantic.dev/docs/ai/core-concepts/agent-spec/) (alternativa: `Agent.from_spec`). Um spec só deve ser carregado de fonte confiável, porque ele escolhe modelo e endpoints.

### 5.5 O que é portável e o que não é

| Peça | Portável? | Observação |
|---|---|---|
| Corpo do `AGENTS.md` (system prompt) | **Sim** | Igual nos dois |
| `skills/*/SKILL.md` + `references/` | **Sim** | CMA: tool `read` + bash. Pydantic: `Skills` + `read_skill_file`. Mesmo formato (frontmatter `name`/`description`). |
| `skills/*/scripts/` | Parcial | CMA roda via bash no tool runner. Pydantic só roda com `Shell`/workspace. Na Lambda, `/tmp` é efêmero. |
| `tools/*.json` (schema) | **Sim (schema)** | A implementação é diferente: CMA executa no seu app, Pydantic em `tools/python/` |
| MCP | **Sim, via AgentCore Gateway** | CMA só aceita Gateway. Pydantic fala MCP com qualquer servidor (SigV4 no Gateway, ver revisão anterior §3). |
| Modelo | Parcial | Nome lógico → ID por runtime. CMA só aceita Claude com prefixo `us.`/`global.`. |
| Built-in `agent_toolset` (bash, read, write, edit…) | **Não** | Exclusivo do CMA. O equivalente no Pydantic é harness `Shell`/`FileSystem` (outro comportamento). |
| `memory_stores/` | **Não** | API gerenciada do CMA. No caminho 2: S3 `memory/` ou DynamoDB. |
| Permission policy (`always_ask`/`auto`) | Não | CMA: eventos de confirmação. Pydantic: `requires_approval=True` + `HandleDeferredToolCalls` (callback durable). |
| Multiagente (`multiagent`) | Não | CMA: coordinator. Pydantic: delegação por tool/agent-as-tool. |
| Agendamento | Não (formato) | `deployments/` não existe no Bedrock. Os dois usam EventBridge Scheduler (us-east-2). |
| `claude-lock.json` | Só caminho 1 | Um por conta/região (`--lock-file`) |

---

## 6. O que dá para fazer 100% no free tier hoje (lab mínimo, **só plano**)

**Honestamente: "100% grátis" só existe sem tokens.** Infra cabe no Always Free ou custa centavos. Qualquer chamada ao Claude é paga.

Tags em tudo: `owner=matheus`, `lab=agent-paths`, `project=aws-agent-paths`. Região `us-east-2`. Nada abaixo foi executado. Cada comando de escrita precisa do "sim" do Matheus.

### 6.0 Pré-checagens: resultados reais (03/12/2026 ~21:30 America/Sao_Paulo, só leitura, `--region us-east-2`)

Identidade: `assumed-role/AccountFullAccessRole` (AdministratorAccess, path `/managed/`) na conta 182313261298. CLI v2.43.2. Saídas brutas ficaram em `checks/`.

| Checagem | Resultado | Status |
|---|---|---|
| Lambda: `get-account-settings` / `list-functions` | OK. 0 funções. **Concorrência máxima da conta = 10** (cota baixa de conta nova; cabe no lab) | verificado |
| Lambda durable disponível? | A API existe na CLI 2.43.2 (`--durable-config`, `CheckpointDurableExecution`, `SendDurableExecutionCallbackSuccess`…). A região é a do lançamento (doc AWS). O teste real é o `create-function`, que é mutante | API verificada; criação **[NÃO VERIFICADO]** |
| Runtimes Python aceitos pela API | até `python3.15` no enum da CLI. **Durable só documentado para `python3.13` e `python3.14`** ([runtimes](https://docs.aws.amazon.com/lambda/latest/dg/durable-supported-runtimes.html)). Usar `python3.13` (o harness tem suporte 3.13+) | verificado |
| Logs / S3 / DynamoDB / SSM | OK e vazios (0 log groups, 0 buckets, 0 tabelas, 0 parâmetros) | verificado |
| CloudFormation | `validate-template` e `list-stacks` OK; 0 stacks. Os 3 templates do lab validaram | verificado |
| Bedrock: perfis de inferência Anthropic | 33 perfis ACTIVE, incluindo `us.anthropic.claude-haiku-5-5`, `global.anthropic.claude-haiku-5-5`, `us.anthropic.claude-sonnet-5-5`, `us.anthropic.claude-opus-5-5`, vários Fable e Opus | verificado |
| Bedrock: acesso ao Haiku 5.5 | `get-foundation-model-availability`: **authorization AUTHORIZED, entitlement AVAILABLE, region AVAILABLE**, agreement `NOT_AVAILABLE` (não exige acordo). FTU form não é exigido a partir do Opus 4.7 ([doc](https://docs.aws.amazon.com/bedrock/latest/userguide/model-access.html)); `get-use-case-for-model-access` diz "form não preenchido" | verificado |
| **Bedrock: cotas de inferência** | **50 de 50 cotas Anthropic = 0** (ex.: tokens/min do Haiku 5.5, regional L-47520EB7 e global L-F26CA8D1, ambas `Adjustable=True`, default AWS = 10.000.000). Nova Lite também 0. Nenhum pedido de aumento no histórico | **BLOQUEIO verificado** |
| **Claude Managed Agents (CMA)** | **403 "This service is not available for this account… contact AWS Sales"** em `GET /anthropic/v1/agents` e `/sessions` (SigV4 via botocore e via `ant` 2.16.0). Não existe comando na CLI `aws` (nem `aws bedrock`, nem `bedrock-agentcore-control`): o acesso é só REST `/anthropic/v1` ou o `ant --bedrock-region`/SDK Anthropic | **BLOQUEIO verificado** |
| Projeto Bedrock | `default` ativo (`arn:aws:bedrock:us-east-2:182313261298:project/default`), data retention `inherit` | verificado |
| AgentCore | `list-agent-runtimes`, `list-gateways`, `list-memories` = vazios (API acessível, sem recursos). Existe `CreateHarness` na API | verificado |
| ECR / EC2 / Scheduler / Lightsail | ECR vazio; 1 VPC default; 0 schedules; Lightsail lê OK (SCP nega só criação/uso conforme registro anterior, **[NÃO VERIFICADO]**) | verificado (leitura) |
| Budgets existentes | **`lab-5usd` já existe** (US$ 5/mês, alertas ACTUAL > 50% e > 100%, estado OK). Não precisa criar outro | verificado |
| Plano e créditos | `freetier get-account-plan-state`: **FREE / ACTIVE, US$ 139,57 restantes, expira 04/05/2027** | verificado |
| Custo do mês | Cost Explorer: ~US$ 0 em novembro e dezembro até agora | verificado |
| Recursos com tag `owner=matheus` | **0** (`resourcegroupstaggingapi`, us-east-2) | verificado |
| IAM | Só `AccountFullAccessRole` e 2 roles gerenciados pela org; nenhum `ClaudeManagedAgents*`/`Cma*`/`agentpaths-*` | verificado |
| **SCP p-py84o1m0 (efeito observado)** | `AccessDenied ... explicit deny in a service control policy` em: lambda (us-east-1, us-west-2, eu-west-1, sa-east-1), logs (us-west-2), bedrock (us-east-1, us-west-2, eu-west-1, sa-east-1), agentcore (sa-east-1), ecr (us-east-1), ec2 (us-east-1), scheduler/tagging (us-east-1). **Não consegui ler o texto do SCP** (`organizations describe-policy` = AccessDenied na conta-membro). `sts` e `s3` global funcionam | verificado (efeito) |
| Risco extra: inferência cruzada (`us.*`) | O perfil `us.` roteia para us-east-1/us-east-2/us-west-2. Como o SCP nega Bedrock em us-east-1 e us-west-2, a chamada **pode falhar** a menos que o SCP tenha exceção por `bedrock:InferenceProfileArn` ([doc](https://docs.aws.amazon.com/bedrock/latest/userguide/geographic-cross-region-inference.html)). O perfil `global.` exige `aws:RequestedRegion = unspecified` liberado | **[NÃO VERIFICADO]**, só se prova invocando |

Comandos usados (todos leitura): `sts get-caller-identity`, `lambda get-account-settings|list-functions`, `logs describe-log-groups`, `s3api list-buckets`, `dynamodb list-tables`, `ssm describe-parameters`, `cloudformation list-stacks|validate-template`, `bedrock list-inference-profiles|list-foundation-models|get-foundation-model-availability|get-use-case-for-model-access|list-projects`, `service-quotas list-service-quotas|get-aws-default-service-quota|list-requested-service-quota-change-history`, `bedrock-agentcore-control list-*`, `budgets describe-budgets|describe-notifications-for-budget`, `resourcegroupstaggingapi get-resources`, `freetier get-account-plan-state`, `ce get-cost-and-usage`, `iam list-roles|list-attached-role-policies`, `ecr describe-repositories`, `GET /anthropic/v1/agents`.

> Execução dos labs: ver **`LAB-PLAN.md`** e os artefatos prontos em `lab/` (o Lab A abaixo virou o Lab 2A; o Lab B virou os labs 1 e 2B).

### Lab A: Caminho 2 sem tokens (≈ US$ 0,00 a 0,05)

Objetivo: validar durable + loader do bundle com um modelo **fake** (`TestModel` do Pydantic AI, sem custo) e uma aprovação humana via callback.

| # | Recurso | Custo |
|---|---|---|
| A1 | S3 bucket `matheus-agents-182313261298-use2` (SSE-S3, Block Public Access, lifecycle) com o bundle de exemplo | centavos. Variante R$0: embutir o bundle no zip da Lambda e pular o S3. |
| A2 | Role `agentpaths-durable-role`: Checkpoint/GetState em `function:agentpaths-durable:*`, Logs só no log group, `s3:GetObject` em `agents/*` | grátis |
| A3 | Log group `/aws/lambda/agentpaths-durable`, retenção 1 dia | Always Free |
| A4 | Lambda `agentpaths-durable` python3.13 arm64 1024 MB, timeout 300, `--durable-config '{"ExecutionTimeout":3600,"RetentionPeriodInDays":1}'`, versão + alias `live` | Always Free (compute) + ~US$ 0,01 (operações durable) |
| A5 | (opcional) DynamoDB `agentpaths-memory` **PROVISIONED 1/1** | Always Free |
| A6 | ~~Budget US$ 5~~: **já existe `lab-5usd`** (não criar outro) | já existe |

Comandos (plano, **não executar**):

```bash
R=us-east-2; ACC=182313261298; TAGS='owner=matheus,lab=agent-paths,project=aws-agent-paths'
aws s3api create-bucket --bucket matheus-agents-$ACC-use2 --region $R --create-bucket-configuration LocationConstraint=$R
aws s3api put-public-access-block --bucket matheus-agents-$ACC-use2 --public-access-block-configuration BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
aws s3api put-bucket-tagging --bucket matheus-agents-$ACC-use2 --tagging 'TagSet=[{Key=owner,Value=matheus},{Key=lab,Value=agent-paths},{Key=project,Value=aws-agent-paths}]'
aws s3 sync ./bundle/analista-sql s3://matheus-agents-$ACC-use2/agents/analista-sql/
aws iam create-role --role-name agentpaths-durable-role --assume-role-policy-document file://trust-lambda.json --tags Key=owner,Value=matheus Key=lab,Value=agent-paths Key=project,Value=aws-agent-paths
aws iam put-role-policy --role-name agentpaths-durable-role --policy-name least-priv --policy-document file://durable-least-priv.json
aws logs create-log-group --log-group-name /aws/lambda/agentpaths-durable --region $R --tags owner=matheus,lab=agent-paths,project=aws-agent-paths
aws logs put-retention-policy --log-group-name /aws/lambda/agentpaths-durable --retention-in-days 1 --region $R
aws lambda create-function --function-name agentpaths-durable --runtime python3.13 --architectures arm64 \
  --handler agent.handlers.lambda_handler.handler --role arn:aws:iam::$ACC:role/agentpaths-durable-role --zip-file fileb://agent.zip \
  --timeout 300 --memory-size 1024 --durable-config '{"ExecutionTimeout":3600,"RetentionPeriodInDays":1}' \
  --tags $TAGS --region $R
aws lambda publish-version --function-name agentpaths-durable --region $R
aws lambda create-alias --function-name agentpaths-durable --name live --function-version 1 --region $R
aws lambda invoke --function-name agentpaths-durable:live --invocation-type Event --payload '{"prompt":"teste"}' --cli-binary-format raw-in-base64-out /dev/null --region $R
```

### Lab B: tokens mínimos (≈ US$ 0,10 a 2, só tokens)

- **B1, Caminho 2 com Claude:** mesmo Lab A, trocando o `TestModel` por Haiku.
  - Via Bedrock: adicionar `bedrock:InvokeModel` no perfil e nos foundation models de destino.
  - Ou via Anthropic API: `ssm put-parameter --type SecureString` grátis + `ssm:GetParameter` na role.
  - Teto no código: `max_turns` e `max_tokens_per_run`.
- **B2, Caminho 1 self-hosted (zero infra AWS cobrada):**
  1. Criar só IAM: `ClaudeManagedAgentsSessionRole` (tag `ManagedAgentsExecutionRole=enabled`), `CmaSelfHostedToolRunnerRole` (só `bedrock:CreateAnthropicSessionConnection`) e a caller policy.
  2. `ANTHROPIC_BEDROCK_REGION=us-east-2 ant apply agents/ memory_stores/ --dry-run` → mostrar o plano → aplicar com "sim".
  3. Criar sessão com `environment_id = arn:aws:bedrock:us-east-2:182313261298:project/default/anthropic-self-hosted`.
  4. Rodar `cma-tool-runner` **em container no box** (sem montar `~`, sem credenciais além da role de conexão), com o bundle sincronizado em `/opt/bundle`.
- **B3 (só com aprovação de custo), Caminho 1 com AgentCore Runtime V2 + `s3_mount`:** template CloudFormation do bundle CMA (`cma-account.yaml`), ECR com a imagem do tool runner e runtime V2 com idle de 15 min. Custo: ECR parada + vCPU/GB por sessão + Logs. A revisão anterior estimou < US$ 3 de infra numa PoC.

### Encerramento (obrigatório em todo lab)

1. Destroy em ordem inversa: alias/versões/função, log group, role (detach/delete inline), bucket (esvaziar e apagar), budget (se quiser); no B2/B3: `ant apply --prune` ou arquivar o agente, apagar sessões e memory stores, ECR, runtime.
2. Varredura de órfãos (só leitura): `aws resourcegroupstaggingapi get-resources --tag-filters Key=lab,Values=agent-paths --region us-east-2`, `aws lambda list-functions`, `aws logs describe-log-groups --log-group-name-prefix /aws/lambda/agentpaths`, `aws s3 ls`, `aws iam list-roles --query "Roles[?contains(RoleName,'agentpaths')||contains(RoleName,'ClaudeManagedAgents')||contains(RoleName,'Cma')]"`.
3. Perguntar ao Matheus se apaga o que sobrou.

---

## 7. Custos fora do free tier (resumo com fonte)

| Item | Quando aparece | Preço | Fonte |
|---|---|---|---|
| Tokens Claude | qualquer chamada | Haiku 5.5 US$ 0,10/0,50 · Sonnet 5.5 US$ 2/10 por MTok (lista Anthropic; Bedrock pode diferir) | [Claude pricing](https://platform.claude.com/docs/en/about-claude/pricing), [Bedrock pricing](https://aws.amazon.com/bedrock/pricing/) |
| Durable operations | caminho 2 | US$ 8/M + US$ 0,25/GB + US$ 0,15/GB-mês | [Lambda pricing](https://aws.amazon.com/lambda/pricing/) |
| AgentCore Runtime v2 ARM | caminho 1 opção B | US$ 0,1276/vCPU-h + US$ 0,0169/GB-h | [AgentCore pricing](https://aws.amazon.com/bedrock/agentcore/pricing/) |
| AgentCore Gateway | se usar MCP | US$ 0,005 por 1k invocações | idem |
| ECR | caminho 1 opção B | por GB-mês, **cobrado parado** | [ECR pricing](https://aws.amazon.com/ecr/pricing/) **[valor NÃO VERIFICADO]** |
| S3 | bundle | centavos | [S3 pricing](https://aws.amazon.com/s3/pricing/) |
| Secrets Manager | se preferir a SSM | US$ 0,40/segredo-mês | [Secrets Manager pricing](https://aws.amazon.com/secrets-manager/pricing/) |
| **Evitar (cobrança por hora/fixa)** | VPC mode | NAT, VPC endpoints, EIP, ALB, Fargate: **fora sem aprovação**. Os dois caminhos funcionam em rede pública. | regra do Matheus |

---

## 8. Bloqueios

1. **SCP p-py84o1m0** (efeito verificado em 03/12/2026; texto não legível): nega Lambda, Logs, Bedrock, AgentCore, ECR, EC2, Scheduler e tagging fora de us-east-2. **Tudo em us-east-2.** Em us-east-2 as leituras desses serviços funcionam; o que o SCP nega em *escrita* só se descobre ao criar (a CloudFormation falha e dá rollback sem custo). Risco aberto: perfis `us.*` cruzam para us-east-1/us-west-2 (§6.0).
2. **Claude/CMA bloqueado na conta**: CMA 403 "contact AWS Sales" e cotas de inferência do Bedrock em 0. Desbloqueio é por AWS Sales/Support (fora da CLI) ou conta standalone nova **[NÃO VERIFICADO se esta teria o mesmo bloqueio]**.
3. **Créditos existem (US$ 139,57 até 04/05/2027), mas o Free plan restringe serviços** que possam consumi-los; não sei se Bedrock/Marketplace entram **[NÃO VERIFICADO]**.
4. **CMA é preview:**
   - API e nomes de ação IAM podem mudar. Sem direitos de auditoria e sem JWT/OBO.
   - S3 só com Runtime V2. Creates não são idempotentes (listar antes de repetir).
   - **Não usar com dado real do Asaas.**
5. **Pydantic AI Harness 0.x:** fixar versão (0.78.0). Mudar o posicionamento de tools muda os steps e quebra execuções em andamento.
6. **Concorrência Lambda da conta = 10:** suficiente para o lab; não rodar testes de carga.

## 9. Próximos passos sugeridos

1. Executar o **Lab 2A** (zero token) conforme `LAB-PLAN.md`, com "sim" do Matheus.
2. Decidir o desbloqueio de tokens: (a) pedir ao AWS Sales/Support o acesso ao Bedrock/CMA e o aumento de cota; (b) API da Anthropic direta no Lab 2B (chave em SSM); (c) conta standalone nova.
3. Só depois do desbloqueio: Lab 1 (CMA no Bedrock) e Lab 2B via Bedrock.
4. Destroy + varredura (`lab/scripts/sweep.sh`) + pergunta de exclusão no fim de cada lab.

## 10. Itens [NÃO VERIFICADO] consolidados

- Texto do SCP (só o efeito foi observado) e se ele permite a escrita de IAM/CFN/Lambda/S3 em us-east-2 (provável).
- `create-function --durable-config` em us-east-2 nesta conta (só provado criando).
- Se o perfil `us.*` do Bedrock funciona sob o SCP, e se o `global.*` é permitido.
- Preço do Claude **no Bedrock** (global vs `us.`) e se os créditos cobrem Bedrock/Marketplace.
- Por que a conta tem créditos mesmo em Organization, e se uma conta standalone teria o mesmo bloqueio de Claude.
- Se a API do CMA recusa campos desconhecidos no frontmatter (o `ant apply --dry-run` aceitou o arquivo renderizado).
- Valores de ECR, S3 e da cota grátis de Budgets (o budget `lab-5usd` já existe).
- Comportamento do CMA em falha do tool runner (retomada de turno).
- Flags atuais do Claude Agent SDK no AgentCore (opção DIY).
