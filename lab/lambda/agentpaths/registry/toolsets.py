from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field
from pydantic_ai.toolsets import FunctionToolset

from agentpaths.registry.base import SecretRequirement, ToolsetFactory
from agentpaths.toolsets_impl import get_time as get_time_mod
from agentpaths.toolsets_impl import http_get as http_get_mod
from agentpaths.toolsets_impl import sql_readonly as sql_mod
from agentpaths.toolsets_impl import write_report_s3 as s3_mod


class DatabricksSqlConfig(BaseModel):
    """Config não secreta; host/warehouse/SSM vêm do ambiente da Lambda (lazy na 1ª query)."""

    allowed_schemas: str | None = None
    max_rows: int = Field(default=200, ge=1, le=500)
    denied_columns: str | None = None
    wait_timeout_s: int = Field(default=30, ge=5, le=50)


class S3WriteReportConfig(BaseModel):
    prefix: str = "outputs"


class TimeNowConfig(BaseModel):
    pass


class HttpGetConfig(BaseModel):
    allowed_hosts: list[str] = Field(min_length=1)


@dataclass(frozen=True)
class _Entry:
    id: str
    tool_names: frozenset[str]
    config_model: type[BaseModel]
    secrets: SecretRequirement
    build_fn: Any

    def build(self, config: BaseModel, *, bundle_root: Any) -> tuple[FunctionToolset, dict[str, str]]:
        return self.build_fn(config, bundle_root=bundle_root)


def _build_databricks(cfg: DatabricksSqlConfig, *, bundle_root: Any) -> tuple[FunctionToolset, dict[str, str]]:
    env: dict[str, str] = {"DATABRICKS_MAX_LIMIT": str(cfg.max_rows), "DATABRICKS_WAIT_TIMEOUT_S": str(cfg.wait_timeout_s)}
    if cfg.allowed_schemas:
        env["DATABRICKS_ALLOWED_SCHEMAS"] = cfg.allowed_schemas
    if cfg.denied_columns is not None:
        env["DATABRICKS_DENIED_COLUMNS"] = cfg.denied_columns
    ts = FunctionToolset(id="databricks-sql")
    ts.tool_plain(sql_mod.run_sql_readonly, name="run_sql_readonly")  # type: ignore[call-arg]
    return ts, env


def _build_s3_report(cfg: S3WriteReportConfig, *, bundle_root: Any) -> tuple[FunctionToolset, dict[str, str]]:
    prefix = cfg.prefix.strip().strip("/") or "outputs"
    ts = FunctionToolset(id="s3-report")
    ts.tool_plain(s3_mod.write_report_s3, name="write_report_s3")  # type: ignore[call-arg]
    return ts, {"AGENTPATHS_S3_REPORT_PREFIX": prefix}


def _build_time(_cfg: TimeNowConfig, *, bundle_root: Any) -> tuple[FunctionToolset, dict[str, str]]:
    ts = FunctionToolset(id="time")
    ts.tool_plain(get_time_mod.get_time, name="get_time")  # type: ignore[call-arg]
    return ts, {}


def _build_http(cfg: HttpGetConfig, *, bundle_root: Any) -> tuple[FunctionToolset, dict[str, str]]:
    hosts = ",".join(h.strip().lower() for h in cfg.allowed_hosts if h.strip())
    ts = FunctionToolset(id="http")
    ts.tool_plain(http_get_mod.http_get, name="http_get")  # type: ignore[call-arg]
    return ts, {"AGENTPATHS_HTTP_ALLOWED_HOSTS": hosts}


TOOLSET_REGISTRY: dict[str, _Entry] = {
    "databricks.sql_readonly": _Entry(
        id="databricks.sql_readonly",
        tool_names=frozenset({"run_sql_readonly"}),
        config_model=DatabricksSqlConfig,
        secrets=SecretRequirement(
            env_keys=("DATABRICKS_HOST", "DATABRICKS_WAREHOUSE_ID"),
            ssm_paths_env=("DATABRICKS_SSM_PREFIX",),
        ),
        build_fn=_build_databricks,
    ),
    "s3.write_report": _Entry(
        id="s3.write_report",
        tool_names=frozenset({"write_report_s3"}),
        config_model=S3WriteReportConfig,
        secrets=SecretRequirement(env_keys=("REPORT_BUCKET",)),
        build_fn=_build_s3_report,
    ),
    "time.now": _Entry(
        id="time.now",
        tool_names=frozenset({"get_time"}),
        config_model=TimeNowConfig,
        secrets=SecretRequirement(),
        build_fn=_build_time,
    ),
    "http.get": _Entry(
        id="http.get",
        tool_names=frozenset({"http_get"}),
        config_model=HttpGetConfig,
        secrets=SecretRequirement(),
        build_fn=_build_http,
    ),
}


def get_toolset_factory(name: str) -> ToolsetFactory:
    if name not in TOOLSET_REGISTRY:
        raise KeyError(name)
    return TOOLSET_REGISTRY[name]