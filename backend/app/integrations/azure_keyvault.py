"""Azure Key Vault integration for secrets management."""
from __future__ import annotations
import os
from typing import Optional
import structlog

logger = structlog.get_logger(__name__)

_cache: dict[str, str] = {}


async def get_secret(secret_name: str) -> Optional[str]:
    """Retrieve a secret from Azure Key Vault. Falls back to env var."""
    env_value = os.getenv(secret_name.upper().replace("-", "_"))
    if env_value:
        return env_value
    if secret_name in _cache:
        return _cache[secret_name]
    vault_url = os.getenv("AZURE_KEY_VAULT_URL", "")
    if not vault_url:
        return None
    try:
        from azure.keyvault.secrets.aio import SecretClient
        from azure.identity.aio import DefaultAzureCredential
        async with SecretClient(vault_url=vault_url, credential=DefaultAzureCredential()) as client:
            secret = await client.get_secret(secret_name)
            value = secret.value or ""
            _cache[secret_name] = value
            return value
    except Exception as exc:
        logger.warning("keyvault_secret_fetch_failed", secret=secret_name, error=str(exc))
        return None
