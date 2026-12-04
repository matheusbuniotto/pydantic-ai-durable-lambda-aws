from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from pydantic_ai.toolsets import FunctionToolset

from agentpaths.registry.base import ManifestMountsModel, ToolsetDeclModel
from agentpaths.registry.capabilities import CAPABILITY_REGISTRY, get_capability_factory
from agentpaths.registry.toolsets import TOOLSET_REGISTRY, get_toolset_factory
from agentpaths.types import AgentBundle


class BundleMountError(ValueError):
    pass


@dataclass(frozen=True)
class MountedBundle:
    toolsets: list[FunctionToolset]
    tool_names: frozenset[str]
    tool_env: dict[str, str]
    capabilities: list[Any] = field(default_factory=list)
    declared_toolsets: tuple[str, ...] = ()
    declared_capabilities: tuple[str, ...] = ()


def _parse_mounts(raw: dict[str, Any]) -> ManifestMountsModel:
    if raw.get("tools") and not raw.get("toolsets"):
        raise BundleMountError(
            "frontmatter tools: está obsoleto; declare toolsets: com use/with "
            "(ex.: databricks.sql_readonly, s3.write_report, time.now, http.get)"
        )
    decls = raw.get("toolsets") or []
    if not isinstance(decls, list):
        raise BundleMountError("toolsets no frontmatter deve ser uma lista")
    try:
        return ManifestMountsModel(
            toolsets=[ToolsetDeclModel.model_validate(item) for item in decls],
            capabilities=list(raw.get("capabilities") or ["skills", "memory_readonly", "wrap_up_at_limits"]),
        )
    except ValidationError as e:
        raise BundleMountError(f"toolsets/capabilities inválidos no frontmatter: {e}") from e


def _ensure_tool_schemas(bundle_root: Path, tool_names: frozenset[str]) -> None:
    for name in sorted(tool_names):
        schema = bundle_root / "tools" / f"{name}.json"
        if not schema.is_file():
            raise BundleMountError(
                f"schema da tool {name!r} ausente em tools/{name}.json "
                "(metadados ant/CMA; implementação vem do registry na Lambda)"
            )


def mount_bundle(bundle: AgentBundle) -> MountedBundle:
    mounts = _parse_mounts(bundle.manifest.raw)
    built_toolsets: list[FunctionToolset] = []
    tool_names: set[str] = set()
    tool_env: dict[str, str] = {}
    used_ids: list[str] = []

    for decl in mounts.toolsets:
        try:
            factory = get_toolset_factory(decl.use)
        except KeyError as exc:
            known = ", ".join(sorted(TOOLSET_REGISTRY))
            raise BundleMountError(f"toolset desconhecido {decl.use!r}; registrados: {known}") from exc
        try:
            cfg = factory.config_model.model_validate(decl.config or {})
        except ValidationError as e:
            raise BundleMountError(f"config inválida para toolset {decl.use!r}: {e}") from e
        ts, env_extra = factory.build(cfg, bundle_root=bundle.root)
        built_toolsets.append(ts)
        tool_names |= set(factory.tool_names)
        tool_env.update(env_extra)
        used_ids.append(decl.use)

    _ensure_tool_schemas(bundle.root, frozenset(tool_names))

    caps: list[Any] = []
    has_mem = (bundle.root / "memory").is_dir()
    for cap_name in mounts.capabilities:
        try:
            factory = get_capability_factory(cap_name)
        except KeyError as exc:
            known = ", ".join(sorted(CAPABILITY_REGISTRY))
            raise BundleMountError(f"capability desconhecida {cap_name!r}; registradas: {known}") from exc
        built = factory.build(bundle_root=bundle.root, manifest_name=bundle.manifest.name, has_memory_dir=has_mem)
        if built is not None:
            caps.append(built)

    return MountedBundle(
        toolsets=built_toolsets,
        tool_names=frozenset(tool_names),
        tool_env=tool_env,
        capabilities=caps,
        declared_toolsets=tuple(used_ids),
        declared_capabilities=tuple(mounts.capabilities),
    )