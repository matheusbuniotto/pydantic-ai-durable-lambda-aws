from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

from pydantic import BaseModel, Field
from pydantic_ai.toolsets import FunctionToolset


@dataclass(frozen=True)
class ToolsetDeclaration:
    use: str
    config: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SecretRequirement:
    """Segredos necessários quando o toolset é montado (carregados lazy na 1ª chamada da tool)."""

    env_keys: tuple[str, ...] = ()
    ssm_paths_env: tuple[str, ...] = ()  # nomes de env que contêm o prefixo SSM


class ToolsetFactory(Protocol):
    """Factory registrada na Lambda (código confiável)."""

    id: str
    tool_names: frozenset[str]
    config_model: type[BaseModel]
    secrets: SecretRequirement

    def build(self, config: BaseModel, *, bundle_root: Any) -> tuple[FunctionToolset, dict[str, str]]:
        """Retorna (toolset, env extras não secretos para aplicar por execução)."""


class CapabilityFactory(Protocol):
    id: str

    def build(self, *, bundle_root: Any, manifest_name: str, has_memory_dir: bool) -> Any | None: ...


class ToolsetDeclModel(BaseModel):
    use: str
    config: dict[str, Any] = Field(default_factory=dict, validation_alias="with")


class ManifestMountsModel(BaseModel):
    toolsets: list[ToolsetDeclModel] = Field(default_factory=list)
    capabilities: list[str] = Field(
        default_factory=lambda: ["skills", "memory_readonly", "wrap_up_at_limits"]
    )