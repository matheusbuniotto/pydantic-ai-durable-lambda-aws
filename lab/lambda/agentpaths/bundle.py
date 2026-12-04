from __future__ import annotations

import importlib.util
import pathlib
import re
from typing import Any, Callable

import yaml

from agentpaths.types import AgentBundle, AgentManifest, RuntimeConfig

TMP_BUNDLE = pathlib.Path("/tmp/bundle")
AGENT_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")


def split_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    _, fm, body = text.split("---\n", 2)
    data = yaml.safe_load(fm) or {}
    return data, body.lstrip("\n")


def parse_manifest(root: pathlib.Path) -> AgentManifest:
    fm, body = split_frontmatter((root / "AGENTS.md").read_text())
    memory = fm.get("memory")
    return AgentManifest(
        name=str(fm["name"]),
        description=str(fm.get("description", "")),
        instructions_body=body,
        skills=[str(s) for s in fm.get("skills", [])],
        tools=[str(t) for t in fm.get("tools", [])],
        memory_file=str(memory) if memory else None,
        limits=dict(fm.get("limits") or {}),
        raw=fm,
    )


def _runtime_cfg(bundle: pathlib.Path) -> RuntimeConfig:
    data: dict[str, Any] | None = None
    for name in ("lambda.yaml", "lambda-durable.yaml"):
        p = bundle / "runtimes" / name
        if p.exists():
            data = yaml.safe_load(p.read_text()) or {}
            break
    if data is None:
        raise FileNotFoundError("runtimes/lambda.yaml (ou lambda-durable.yaml) não encontrado")
    return RuntimeConfig(
        region=str(data.get("region", "us-east-2")),
        model_map=dict(data.get("model_map") or {}),
        tool_env_defaults={k: str(v) for k, v in (data.get("tool_env_defaults") or {}).items()},
        test_mode=dict(data.get("test_mode") or {}),
        durable=dict(data.get("durable") or {}),
    )


def load_bundle(root: pathlib.Path) -> AgentBundle:
    return AgentBundle(root=root, manifest=parse_manifest(root), runtime=_runtime_cfg(root))


def load_tool_impl(bundle: pathlib.Path, name: str) -> Callable[..., Any]:
    spec = importlib.util.spec_from_file_location(f"tool_{name}", bundle / "tools/python" / f"{name}.py")
    if spec is None or spec.loader is None:
        raise ImportError(f"tool {name!r} não encontrada em {bundle}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return getattr(mod, name)


def sync_agent_from_s3(bucket: str, root_prefix: str, agent: str) -> pathlib.Path:
    import boto3

    s3 = boto3.client("s3")
    prefix = f"{root_prefix.strip('/')}/{agent}/"
    dest_root = TMP_BUNDLE / agent
    n = 0
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            if obj["Key"].endswith("/") or "__pycache__" in obj["Key"]:
                continue
            dest = dest_root / obj["Key"][len(prefix) :]
            dest.parent.mkdir(parents=True, exist_ok=True)
            s3.download_file(bucket, obj["Key"], str(dest))
            n += 1
    if n == 0:
        raise FileNotFoundError(f"agente sem arquivos em s3://{bucket}/{prefix}")
    return dest_root


def resolve_bundle_dir(agent: str, *, bundle_root: pathlib.Path, bundle_bucket: str | None, agents_prefix: str) -> pathlib.Path:
    if bundle_bucket:
        return sync_agent_from_s3(bundle_bucket, agents_prefix, agent)
    return bundle_root / agent