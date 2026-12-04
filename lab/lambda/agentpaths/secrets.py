from __future__ import annotations

import os


def _load_ssm_into_env(param_name: str | None, env_key: str) -> None:
    if not param_name or env_key in os.environ:
        return
    import boto3

    value = boto3.client("ssm").get_parameter(Name=param_name, WithDecryption=True)["Parameter"]["Value"]
    os.environ[env_key] = value


def load_provider_keys_from_ssm() -> None:
    """Carrega chaves de provedor no cold start (Parameter Store standard, sem eco em logs)."""
    _load_ssm_into_env(os.environ.get("ANTHROPIC_SSM_PARAM"), "ANTHROPIC_API_KEY")
    _load_ssm_into_env(os.environ.get("OPENROUTER_SSM_PARAM"), "OPENROUTER_API_KEY")