# pydantic-ai-durable-lambda-aws

Monólito modular: pacote **`agent/`** (runtime Lambda durable), **`bundles/`** (formato ant), **`ui/`** (viewer CLI), **`infra/`** (CFN e zip), **`tests/`**, **`docs/`**.

## Quickstart (local)

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"

pytest
cd infra/scripts && ./build_all.sh   # layer.zip + agent.zip (ver infra/README.md)
```

- **Handler Lambda:** `agent.handlers.lambda_handler.handler` (ver `docs/LAB-PLAN.md`).
- **Viewer:** `agent-trace` ou `python -m ui.agent_trace`.

Documentação: `docs/DESIGN.md`, `docs/LAB-PLAN.md`, `docs/agent-runtime.md`, `docs/viewer.md`.