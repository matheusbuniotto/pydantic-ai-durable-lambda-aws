from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from agentpaths.types import AgentBundle


class OutputSchemaError(ValueError):
    pass


def _parse_output_spec(raw: dict[str, Any], bundle_root: Path) -> tuple[Path, str]:
    class_name = "Output"
    spec = raw.get("output")
    if not spec:
        path = bundle_root / "output.py"
        if not path.is_file():
            raise OutputSchemaError(f"{path.name} não encontrado no bundle e frontmatter output ausente")
        return path, class_name
    path = bundle_root / "output.py"
    if not isinstance(spec, str):
        raise OutputSchemaError(f"frontmatter output deve ser string, veio {type(spec).__name__}")
    if ":" in spec:
        rel, class_name = spec.split(":", 1)
        path = bundle_root / rel.strip()
    elif spec.endswith(".py"):
        path = bundle_root / spec.strip()
    else:
        class_name = spec.strip()
        if not path.is_file():
            path = bundle_root / "output.py"
    if not path.is_file():
        raise OutputSchemaError(f"arquivo de saída estruturada não encontrado: {path.relative_to(bundle_root)}")
    if not class_name:
        raise OutputSchemaError("nome da classe BaseModel vazio no frontmatter output")
    return path, class_name


def load_output_model(bundle: AgentBundle) -> tuple[type[BaseModel], str] | None:
    """Carrega a classe Pydantic opcional do bundle (output.py + frontmatter)."""
    path = bundle.root / "output.py"
    if not path.is_file() and not bundle.manifest.raw.get("output"):
        return None
    path, class_name = _parse_output_spec(bundle.manifest.raw, bundle.root)
    module_name = f"agentpaths_bundle_output_{bundle.manifest.name.replace('-', '_')}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise OutputSchemaError(f"não foi possível carregar {path.name} do bundle {bundle.manifest.name!r}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    try:
        model_cls = getattr(mod, class_name)
    except AttributeError as exc:
        raise OutputSchemaError(
            f"{path.name} não define a classe {class_name!r} (declare uma subclasse de pydantic.BaseModel)"
        ) from exc
    if not isinstance(model_cls, type) or not issubclass(model_cls, BaseModel):
        raise OutputSchemaError(
            f"{class_name!r} em {path.name} precisa ser uma subclasse de pydantic.BaseModel, veio {model_cls!r}"
        )
    ns = vars(mod)
    for obj in ns.values():
        if isinstance(obj, type) and issubclass(obj, BaseModel) and obj is not BaseModel:
            obj.model_rebuild(_types_namespace=ns)
    return model_cls, class_name


def serialize_agent_output(output: Any, schema_name: str | None) -> tuple[Any, str | None]:
    if isinstance(output, BaseModel):
        return output.model_dump(mode="json"), schema_name or output.__class__.__name__
    return output, schema_name