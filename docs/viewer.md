# viewer — ver execução do agente (tool calls, tokens, logs) — somente leitura

Usa só `aws lambda get/list-durable-execution*` e `aws logs filter-log-events` (o script recusa qualquer outro comando).
Requer: login AWS ativo (`aws login`), `python3`, chromium/chrome só para PNG.

```bash
unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN AWS_CREDENTIAL_EXPIRATION AWS_LOGIN_CODE
export HOME=/home/box AWS_PAGER="" AWS_DEFAULT_REGION=us-east-2
cd /workspace/aws-agent-paths/lab
python3 viewer/agent_trace.py list                 # tabela colorida (todas as versões)
python3 viewer/agent_trace.py show taxi-001        # timeline no terminal
python3 viewer/agent_trace.py --no-logs show dbx-001   # opções globais vão ANTES do subcomando
python3 viewer/agent_trace.py html                 # HTML de todas + out/index.html
python3 viewer/agent_trace.py html taxi-001        # só uma
google-chrome --headless=new --no-sandbox --disable-gpu --hide-scrollbars \
  --window-size=1200,2600 --screenshot=viewer/out/taxi-001.png file://$PWD/viewer/out/taxi-001.html
```
Saída: `viewer/out/<exec>.html|png`, `viewer/out/index.html|png`. Horários em America/Sao_Paulo.
Segredos (dapi*, Bearer, sk-*, AKIA*, valores de env sensíveis, chaves tipo password/token) são redigidos; `python3 viewer/test_redact.py`.

## O que o histórico durável expõe
- Entrada/saída da execução, status, versão, TraceHeader (Sampled=0), erros/tentativas.
- Cada step: início/fim (duração), resultado do checkpoint: resposta do modelo (texto, tool call pedido **com args**, tokens, model_name) e retorno de cada tool.
- RequestId de cada invocação (replay) → casa com platform.report (duração, billed ms, memória, init/cold start) e logs.
## O que NÃO expõe
- Input do step (os args da tool vêm da resposta do modelo anterior), prompt/histórico completo enviado ao modelo, tempo interno de um step, nada dentro de um step em andamento.
Para isso: tracing OTel (ver OBSERVABILIDADE.md).
