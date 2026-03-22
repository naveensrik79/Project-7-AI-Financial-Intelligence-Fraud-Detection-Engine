"""Validate Azure AD ID tokens (OIDC) for SSO login."""

from __future__ import annotations

import os
from typing import Any

import jwt
from jwt import PyJWKClient

AZURE_TENANT_ID = os.getenv("AZURE_AD_TENANT_ID", "").strip()
AZURE_CLIENT_ID = os.getenv("AZURE_AD_CLIENT_ID", "").strip()


def azure_oidc_configured() -> bool:
    return bool(AZURE_TENANT_ID and AZURE_CLIENT_ID)


def verify_azure_id_token(id_token: str) -> dict[str, Any]:
    if not azure_oidc_configured():
        raise RuntimeError("Azure AD SSO is not configured")
    issuer = f"https://login.microsoftonline.com/{AZURE_TENANT_ID}/v2.0"
    jwks_url = f"https://login.microsoftonline.com/{AZURE_TENANT_ID}/discovery/v2.0/keys"
    jwks_client = PyJWKClient(jwks_url)
    signing_key = jwks_client.get_signing_key_from_jwt(id_token)
    payload = jwt.decode(
        id_token,
        signing_key.key,
        algorithms=["RS256"],
        audience=AZURE_CLIENT_ID,
        issuer=issuer,
    )
    return payload
