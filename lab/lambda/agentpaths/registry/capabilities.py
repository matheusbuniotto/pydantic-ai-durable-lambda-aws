from __future__ import annotations

from typing import Any

from pydantic_ai.workspaces import LocalWorkspaceBackend
from pydantic_ai_harness import Skills
from pydantic_ai_harness.memory import FileMemoryStore, Memory
from pydantic_ai_harness.wrap_up_at_limits import WrapUpAtLimits

from agentpaths.registry.base import CapabilityFactory


class SkillsCapability:
    id = "skills"

    def build(self, *, bundle_root: Any, manifest_name: str, has_memory_dir: bool) -> Any:
        workspace = LocalWorkspaceBackend(bundle_root)
        return Skills("skills", workspace=workspace, read_files=True)


class MemoryReadonlyCapability:
    id = "memory_readonly"

    def build(self, *, bundle_root: Any, manifest_name: str, has_memory_dir: bool) -> Any | None:
        if not has_memory_dir:
            return None
        workspace = LocalWorkspaceBackend(bundle_root)
        return Memory(
            FileMemoryStore("memory", workspace=workspace),
            agent_name=manifest_name,
            inject_memory=True,
        )


class WrapUpCapability:
    id = "wrap_up_at_limits"

    def build(self, *, bundle_root: Any, manifest_name: str, has_memory_dir: bool) -> Any:
        return WrapUpAtLimits()


CAPABILITY_REGISTRY: dict[str, CapabilityFactory] = {
    "skills": SkillsCapability(),
    "memory_readonly": MemoryReadonlyCapability(),
    "wrap_up_at_limits": WrapUpCapability(),
}


def get_capability_factory(name: str) -> CapabilityFactory:
    if name not in CAPABILITY_REGISTRY:
        raise KeyError(name)
    return CAPABILITY_REGISTRY[name]