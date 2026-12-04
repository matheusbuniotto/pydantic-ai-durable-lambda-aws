from __future__ import annotations

from pathlib import Path


def load_memory_seed(root: Path, memory_file: str | None) -> str:
    """Injeta o arquivo de memória estático do bundle (ex.: memory/seed.md) no prompt do sistema."""
    if not memory_file:
        return ""
    path = root / "memory" / memory_file if not memory_file.startswith("memory/") else root / memory_file
    if not path.is_file():
        # permite memory/seed.md referenciado só como seed.md
        alt = root / "memory" / Path(memory_file).name
        path = alt if alt.is_file() else path
    if not path.is_file():
        return ""
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        return ""
    return f"\n\n<memory_bundle>\n{text}\n</memory_bundle>\n"