# Observabilidade do agente — opções, custo, o que habilitar depois
(Nada abaixo foi executado; comandos que mudam a AWS são PROPOSTA. Preços pesquisados em 2026-12-03.)

| Opção | Mostra | Custo | Fonte |
|---|---|---|---|
| **viewer local** (este) | tool calls, args, resultados, tokens, duração, logs | US$ 0 (só leitura de histórico/logs) | — |
| **Pydantic AI + OTel** (`Agent.instrument_all(InstrumentationSettings(include_content=False))` ou capability Instrumentation) | spans `invoke_agent`, `chat <modelo>`, `execute_tool` (GenAI semantic conv.), qualquer backend OTLP | grátis (código) | https://pydantic.dev/docs/ai/capabilities/instrumentation/ |
| **Logfire** (backend do OTel acima) | UI de traces/custos de LLM | plano **Personal grátis**: 10M registros/mês, teto duro US$ 0, 3 projetos, 1 usuário, retenção 30 d. Team US$ 49/mês + US$ 2/milhão extra | https://pydantic.dev/pricing , https://pydantic.dev/docs/logfire/manage/logfire-costs/ |
| **X-Ray / Active tracing** do Lambda | traces sampled (1 req/s + 5%), segmentos Lambda; não vê dentro do agente sem OTel | 100.000 traces gravados/mês grátis, depois US$ 5/milhão; 1M lidos/escaneados grátis | https://aws.amazon.com/xray/pricing/ , https://docs.aws.amazon.com/lambda/latest/dg/services-xray.html (comportamento com durable functions não verificado) |
| **CloudWatch Transaction Search / GenAI Observability** (OTel → spans no CloudWatch) | traces completos + painel GenAI | spans cobrados como logs US$ 0,35/GB (primeiros 10 TB), 1% indexado grátis; usage grátis nos 3 primeiros meses (até 100 GB) | https://aws.amazon.com/cloudwatch/pricing/ , https://aws.amazon.com/cloudwatch/omni/pricing/ |
| **AgentCore Observability** | sem taxa própria, cobra CloudWatch (spans 0,35/GB, logs 0,50/GB, métricas OTel 0,50/GB; exemplo AWS: 200k invocações ≈ US$ 6,50/mês) | | https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/observability-configure.html |

## Recomendação
1. Agora: viewer local (grátis, já cobre tool calls/tokens/tempo).
2. Depois (se quiser UI de verdade): Logfire Personal (grátis, teto US$ 0) via OTLP — exige adicionar `logfire`/`opentelemetry-*` ao zip e `LOGFIRE_TOKEN` no SSM (SecureString, padrão do token Databricks). Sem custo AWS; usar `include_content=False` para não enviar dados de táxi/prompt.
3. Opcional AWS-nativo: Active tracing + Transaction Search; custo ≈ zero neste volume (poucos KB por execução), mas só habilitar com "sim".

## Comandos PROPOSTOS (não executados — mudam a conta)
```bash
# X-Ray Active tracing
aws lambda update-function-configuration --region us-east-2 --function-name agentpaths-durable --tracing-config Mode=Active
# (precisa de xray:PutTraceSegments no role agentpaths-durable-role: AWSXRayDaemonWriteAccess)
# OTel -> CloudWatch: layer AWS Distro for OpenTelemetry (Python) + wrapper
aws lambda update-function-configuration --region us-east-2 --function-name agentpaths-durable \
  --layers <ARN do layer ADOT python us-east-2> \
  --environment 'Variables={...vars atuais...,AWS_LAMBDA_EXEC_WRAPPER=/opt/otel-instrument}'
# Transaction Search é habilitado uma vez por conta/região no console CloudWatch (Application Signals)
```
Cuidado: `--environment` substitui todas as variáveis; sempre ler as atuais antes.

## Nota futura — OpenRouter como modelo real (NÃO implementado)
- Pydantic AI já traz `OpenRouterProvider`/`OpenRouterModel` (extra `openai`): `requirements.txt` → `pydantic-ai-slim[openai]` (zip cresce), string do modelo `openrouter:<vendor>/<modelo>`.
- Chave: `aws ssm put-parameter --name /agent-paths/openrouter/key --type SecureString --value "$OPENROUTER_API_KEY"` (sem eco).
- CFN lab2: parâmetro `OpenRouterSsmParam=/agent-paths/openrouter/key` + `ssm:GetParameter` nesse ARN (+ kms:Decrypt via ssm, como o token Databricks).
- handler.py: se `MODEL_KEY=openrouter`, ler a chave do SSM no cold start para `OPENROUTER_API_KEY` (igual `_load_anthropic_key_from_ssm`).
- bundle `runtimes/lambda.yaml`: `model_map: { openrouter: "openrouter:anthropic/claude-haiku-4.5" }` (exemplo; escolher modelo barato) e setar `MODEL_KEY=openrouter` na função.
- Custo: pago por token no OpenRouter (fora do Free Tier AWS) → precisa de aprovação explícita e limite de crédito na conta OpenRouter. Lambda precisa de saída para a internet (já tem, como o Databricks).
