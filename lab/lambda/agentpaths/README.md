# agentpaths

Runner do Lab 2 no estilo Claude Agent SDK / `ant`:

- `AGENTS.md` → instruções + allowlist de tools/skills
- `Skills()` → skills sob demanda via `load_capability`
- `Memory` + `FileMemoryStore` → snapshot de `memory/MEMORY.md` (gerado a partir de `seed.md` em `/tmp`)
- `PrepareTools` + `ToolGuardrail` → permissões em duas camadas
- `WrapUpAtLimits` + `UsageLimits` → respeita `limits` do frontmatter
- `FunctionToolset(id=bundle-tools)` → tools Python do bundle, com metadados `aws_lambda` por tool
- `AWSLambdaDurability` → checkpoint de modelo e tools no emulador / Lambda durable

Code Mode (Monty) não está ligado no handler; ver `code_mode.py`.