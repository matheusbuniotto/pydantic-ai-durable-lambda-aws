# Tools no bundle (formato ant)

- **Schema/descrição:** `../tools/*.json` (copiados para o CMA via `lab/render.py`).
- **Implementação na Lambda durable:** registry `agentpaths` (`time.now`, etc.) empacotado no zip — não executamos `.py` desta pasta a partir do S3.

Exceção: `output.py` na raiz do agente (se existir) ainda é importado para saída estruturada Pydantic.