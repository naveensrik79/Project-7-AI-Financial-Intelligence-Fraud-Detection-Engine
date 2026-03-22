from __future__ import annotations

import datetime
import os
import uuid
from typing import Any, Literal

from jose import JWTError, jwt

JWT_SECRET = os.getenv("JWT_SECRET")
if not JWT_SECRET:
    # Raising during import can break tooling; route-level errors are handled elsewhere.
    JWT_SECRET = "dev-insecure-secret-change-in-prod"

JWT_ALG = os.getenv("JWT_ALG", "HS256")
JWT_ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("JWT_ACCESS_TOKEN_EXPIRE_MINUTES", "15"))
JWT_REFRESH_TOKEN_EXPIRE_DAYS = int(os.getenv("JWT_REFRESH_TOKEN_EXPIRE_DAYS", "7"))
JWT_MFA_PENDING_MINUTES = int(os.getenv("JWT_MFA_PENDING_MINUTES", "10"))


TokenType = Literal["access", "refresh", "reset", "mfa_pending"]


def create_token(
    *, subject: str, role: str, token_type: TokenType, jti: str | None = None
) -> tuple[str, str, datetime.datetime]:
    now = datetime.datetime.now(datetime.timezone.utc)
    jti_value = jti or str(uuid.uuid4())

    if token_type == "access":
        exp = now + datetime.timedelta(minutes=JWT_ACCESS_TOKEN_EXPIRE_MINUTES)
    elif token_type == "refresh":
        exp = now + datetime.timedelta(days=JWT_REFRESH_TOKEN_EXPIRE_DAYS)
    elif token_type == "mfa_pending":
        exp = now + datetime.timedelta(minutes=JWT_MFA_PENDING_MINUTES)
    else:
        # Reset tokens are short-lived but user-friendly.
        exp = now + datetime.timedelta(hours=24)

    payload: dict[str, Any] = {
        "sub": subject,
        "role": role,
        "type": token_type,
        "jti": jti_value,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    encoded = jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALG)
    return encoded, jti_value, exp


def decode_token(token: str) -> dict[str, Any]:
    try:
        return jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALG])
    except JWTError as e:
        raise ValueError("Invalid or expired token") from e

