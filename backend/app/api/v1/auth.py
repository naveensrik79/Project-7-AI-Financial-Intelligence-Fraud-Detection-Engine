from __future__ import annotations

import datetime
import os
import secrets
import smtplib
from email.message import EmailMessage
from typing import Any, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.api.dependencies import get_current_jwt_user
from app.api.dependencies import require_roles
from app.db.database import get_db
from app.models.user import User, UserRole
from app.models.audit_log import AuditLog
from app.services.auth_service import AuthService
from app.core.jwt import create_token, decode_token
from app.core.azure_oidc import azure_oidc_configured, verify_azure_id_token
from app.core.password_policy import password_matches_history, record_password_history, validate_password_strength
from app.core.security import hash_password, verify_password
from app.core.totp import totp_verify

router = APIRouter()


class LoginRequest(BaseModel):
    # PRD: internal operator auth. We allow internal domains like `*.local`.
    email: str
    password: str


class RefreshRequest(BaseModel):
    refresh_token: str


class LogoutRequest(BaseModel):
    refresh_token: Optional[str] = None


class RegisterRequest(BaseModel):
    email: str
    password: str
    first_name: str
    last_name: str
    role: Optional[str] = "viewer"


class ForgotPasswordRequest(BaseModel):
    email: str


class ResetPasswordRequest(BaseModel):
    token: str
    new_password: str


class MFAEnableResponse(BaseModel):
    otpauth_url: str
    mfa_secret: str


class MFAVerifyRequest(BaseModel):
    code: str


class MFALoginRequest(BaseModel):
    mfa_token: str
    code: str


class AzureLoginRequest(BaseModel):
    id_token: str


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str


class UpdateProfileRequest(BaseModel):
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None


async def _audit(
    session: AsyncSession,
    *,
    request: Request,
    action: str,
    resource_type: str,
    resource_id: str | None,
    user_id: str | None,
    details: dict[str, Any] | None = None,
) -> None:
    ip = None
    try:
        ip = request.client.host if request.client else None
    except Exception:
        ip = None

    ua = request.headers.get("user-agent")
    session.add(
        AuditLog(
            user_id=user_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            details=details,
            ip_address=ip,
            user_agent=ua,
        )
    )
    await session.commit()


def _send_email_fallback(*, to_email: str, subject: str, body: str) -> None:
    smtp_host = os.getenv("SMTP_HOST", "localhost")
    smtp_port = int(os.getenv("SMTP_PORT", "1025"))
    smtp_user = os.getenv("SMTP_USER", "")
    smtp_password = os.getenv("SMTP_PASSWORD", "")

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = smtp_user if smtp_user else "noreply@finshield.local"
    msg["To"] = to_email
    msg.set_content(body)

    try:
        if smtp_port == 465:
            server = smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=10)
        else:
            server = smtplib.SMTP(smtp_host, smtp_port, timeout=10)
            if smtp_host not in ["127.0.0.1", "localhost"]:
                try:
                    server.starttls()
                except Exception:
                    pass
        with server:
            if smtp_user and smtp_password:
                server.login(smtp_user, smtp_password)
            server.send_message(msg)
    except Exception:
        # Best-effort local spool, similar to `EmailService`.
        outbox_dir = os.path.join(os.getcwd(), "email_outbox")
        os.makedirs(outbox_dir, exist_ok=True)
        timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        safe_to = to_email.replace("@", "_at_")
        filepath = os.path.join(outbox_dir, f"{safe_to}_{timestamp}.eml")
        with open(filepath, "wb") as f:
            f.write(bytes(msg))


@router.post("/register")
async def register(payload: RegisterRequest, request: Request, session: AsyncSession = Depends(get_db), current_user: dict[str, str] = Depends(require_roles("admin"))):
    try:
        validate_password_strength(payload.password)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    existing = await session.scalar(select(User).where(User.email == payload.email))
    if existing:
        raise HTTPException(status_code=409, detail="Email already exists")

    role = (payload.role or "viewer").lower()
    try:
        # UserRole is enum; let SQLAlchemy handle validation.
        user_role = role  # store raw, SQLAlchemy will coerce enum on insert
    except Exception:
        user_role = "viewer"

    pw_hash = hash_password(payload.password)
    user = User(
        email=str(payload.email),
        password_hash=pw_hash,
        first_name=payload.first_name,
        last_name=payload.last_name,
        role=user_role,  # type: ignore[arg-type]
        is_active=True,
    )
    session.add(user)
    await session.flush()
    await record_password_history(session, user_id=str(user.id), password_hash=pw_hash)
    await session.commit()

    await _audit(
        session,
        request=request,
        action="auth.register",
        resource_type="user",
        resource_id=str(user.id),
        user_id=current_user.get("id"),
        details={"new_role": role},
    )

    return {"id": str(user.id), "email": user.email, "role": role}


@router.post("/login")
async def login(payload: LoginRequest, request: Request, session: AsyncSession = Depends(get_db)):
    try:
        res = await AuthService.login(session, email=str(payload.email), password=payload.password)
        user = await session.scalar(select(User).where(User.email == payload.email, User.is_active.is_(True)))
        await _audit(
            session,
            request=request,
            action="auth.login",
            resource_type="user",
            resource_id=str(user.id) if user else None,
            user_id=str(user.id) if user else None,
            details={"login_email": str(payload.email), "mfa_required": bool(res.get("mfa_required"))},
        )
        return res
    except ValueError:
        raise HTTPException(status_code=401, detail="Invalid email or password")
    except Exception:
        raise HTTPException(status_code=500, detail="Login failed")


@router.post("/refresh")
async def refresh(payload: RefreshRequest, request: Request, session: AsyncSession = Depends(get_db)):
    try:
        res = await AuthService.refresh(session, refresh_token=payload.refresh_token)
        # Log based on refresh token claims
        try:
            claims = decode_token(payload.refresh_token)
            user_id = claims.get("sub")
        except Exception:
            user_id = None
        await _audit(
            session,
            request=request,
            action="auth.refresh",
            resource_type="user",
            resource_id=str(user_id) if user_id else None,
            user_id=str(user_id) if user_id else None,
            details=None,
        )
        return res
    except ValueError:
        raise HTTPException(status_code=401, detail="Invalid refresh token")
    except Exception:
        raise HTTPException(status_code=500, detail="Refresh failed")


@router.post("/logout")
async def logout(payload: LogoutRequest, request: Request, session: AsyncSession = Depends(get_db)):
    # Frontend uses refresh token persistence; accept it directly here.
    if not payload.refresh_token:
        raise HTTPException(status_code=400, detail="refresh_token is required")
    try:
        claims = {}
        try:
            claims = decode_token(payload.refresh_token)
        except Exception:
            claims = {}
        user_id = claims.get("sub")
        res = await AuthService.logout(session, refresh_token=payload.refresh_token)
        await _audit(
            session,
            request=request,
            action="auth.logout",
            resource_type="user",
            resource_id=str(user_id) if user_id else None,
            user_id=str(user_id) if user_id else None,
            details=None,
        )
        return res
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid refresh token")


@router.post("/login/mfa")
async def login_mfa(payload: MFALoginRequest, request: Request, session: AsyncSession = Depends(get_db)):
    try:
        res = await AuthService.complete_mfa_login(session, mfa_token=payload.mfa_token, code=payload.code)
        claims = decode_token(payload.mfa_token)
        user_id = claims.get("sub")
        await _audit(
            session,
            request=request,
            action="auth.login_mfa",
            resource_type="user",
            resource_id=str(user_id) if user_id else None,
            user_id=str(user_id) if user_id else None,
            details=None,
        )
        return res
    except ValueError:
        raise HTTPException(status_code=401, detail="Invalid MFA code or token")
    except Exception:
        raise HTTPException(status_code=500, detail="MFA login failed")


@router.post("/logout-all")
async def logout_all(request: Request, session: AsyncSession = Depends(get_db), current_user: dict[str, str] = Depends(get_current_jwt_user)):
    n = await AuthService.revoke_all_sessions(session, user_id=current_user["id"])
    await _audit(
        session,
        request=request,
        action="auth.logout_all",
        resource_type="user",
        resource_id=current_user.get("id"),
        user_id=current_user.get("id"),
        details={"sessions_revoked": n},
    )
    return {"status": "ok", "sessions_revoked": n}


@router.get("/me")
async def me(session: AsyncSession = Depends(get_db), current_user: dict[str, str] = Depends(get_current_jwt_user)):
    try:
        return await AuthService.get_me(session, user_id=current_user["id"])
    except ValueError:
        raise HTTPException(status_code=404, detail="User not found")


@router.put("/me")
async def update_profile(
    payload: UpdateProfileRequest,
    request: Request,
    session: AsyncSession = Depends(get_db),
    current_user: dict[str, str] = Depends(get_current_jwt_user),
):
    user = await session.scalar(select(User).where(User.id == current_user["id"]))
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if payload.email is not None and payload.email != user.email:
        existing = await session.scalar(select(User).where(User.email == payload.email))
        if existing:
            raise HTTPException(status_code=409, detail="Email already in use")
        user.email = payload.email

    if payload.first_name is not None:
        user.first_name = payload.first_name
    if payload.last_name is not None:
        user.last_name = payload.last_name
    if payload.phone is not None:
        user.phone = payload.phone

    await session.commit()

    await _audit(
        session,
        request=request,
        action="auth.update_profile",
        resource_type="user",
        resource_id=str(user.id),
        user_id=str(user.id),
        details={"updated_fields": [f for f in ["email", "first_name", "last_name", "phone"] if getattr(payload, f) is not None]},
    )

    return {
        "id": str(user.id),
        "email": user.email,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "phone": user.phone,
        "role": user.role.value if hasattr(user.role, "value") else user.role,
    }


@router.put("/me/password")
async def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    session: AsyncSession = Depends(get_db),
    current_user: dict[str, str] = Depends(get_current_jwt_user),
):
    user = await session.scalar(select(User).where(User.id == current_user["id"]))
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if not verify_password(payload.current_password, user.password_hash):
        raise HTTPException(status_code=401, detail="Current password is incorrect")
    try:
        validate_password_strength(payload.new_password)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    if await password_matches_history(session, user_id=str(user.id), plain_password=payload.new_password):
        raise HTTPException(status_code=422, detail="Cannot reuse a recent password.")
    new_hash = hash_password(payload.new_password)
    user.password_hash = new_hash
    await session.flush()
    await record_password_history(session, user_id=str(user.id), password_hash=new_hash)
    await session.commit()
    await AuthService.revoke_all_sessions(session, user_id=user.id)
    await _audit(
        session,
        request=request,
        action="auth.password_change",
        resource_type="user",
        resource_id=str(user.id),
        user_id=str(user.id),
        details=None,
    )
    return {"status": "ok"}


@router.post("/azure")
async def login_azure(payload: AzureLoginRequest, request: Request, session: AsyncSession = Depends(get_db)):
    if not azure_oidc_configured():
        raise HTTPException(status_code=501, detail="Azure AD SSO is not configured on this server")
    try:
        claims = verify_azure_id_token(payload.id_token)
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid Azure token")
    oid = str(claims.get("sub") or "")
    email = (claims.get("email") or claims.get("preferred_username") or claims.get("upn") or "").strip().lower()
    if not email or not oid:
        raise HTTPException(status_code=422, detail="Token missing email or subject")
    user = await session.scalar(select(User).where(User.azure_oid == oid))
    if not user:
        user = await session.scalar(select(User).where(User.email == email))
    if not user:
        user = User(
            email=email,
            password_hash=hash_password(secrets.token_urlsafe(32)),
            first_name=claims.get("given_name") or "Azure",
            last_name=claims.get("family_name") or "User",
            role=UserRole.viewer,
            is_active=True,
            azure_oid=oid,
        )
        session.add(user)
        await session.flush()
    else:
        user.azure_oid = oid
        await session.flush()
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Account inactive")
    res = await AuthService.issue_full_session(session, user=user)
    await _audit(
        session,
        request=request,
        action="auth.login_azure",
        resource_type="user",
        resource_id=str(user.id),
        user_id=str(user.id),
        details={"email": email},
    )
    return res


@router.post("/forgot-password")
async def forgot_password(payload: ForgotPasswordRequest, request: Request, session: AsyncSession = Depends(get_db)):
    user = await session.scalar(select(User).where(User.email == payload.email))
    # Don't leak existence; always respond success.
    token, _, _ = create_token(subject=str(user.id) if user else "unknown", role=str(user.role.value if user else "viewer"), token_type="reset")
    if user:
        _send_email_fallback(
            to_email=user.email,
            subject="FinShield AI - Password reset",
            body=f"Use this token to reset your password:\n\n{token}\n\nThis token expires in 24 hours.",
        )

    await _audit(
        session,
        request=request,
        action="auth.forgot_password",
        resource_type="user",
        resource_id=str(user.id) if user else None,
        user_id=str(user.id) if user else None,
        details=None,
    )
    return {"status": "ok"}


@router.post("/reset-password")
async def reset_password(payload: ResetPasswordRequest, request: Request, session: AsyncSession = Depends(get_db)):
    try:
        claims = decode_token(payload.token)
        if claims.get("type") != "reset":
            raise ValueError("Invalid reset token type")
        try:
            validate_password_strength(payload.new_password)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
        user_id = claims.get("sub")
        user = await session.scalar(select(User).where(User.id == user_id))
        if not user:
            raise HTTPException(status_code=400, detail="Invalid token")
        if await password_matches_history(session, user_id=str(user.id), plain_password=payload.new_password):
            raise HTTPException(status_code=422, detail="Cannot reuse a recent password.")
        new_hash = hash_password(payload.new_password)
        user.password_hash = new_hash
        await session.flush()
        await record_password_history(session, user_id=str(user.id), password_hash=new_hash)
        await session.commit()
        await AuthService.revoke_all_sessions(session, user_id=user.id)
        await _audit(
            session,
            request=request,
            action="auth.reset_password",
            resource_type="user",
            resource_id=str(user.id),
            user_id=str(user.id),
            details=None,
        )
        return {"status": "ok"}
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid reset token")


@router.post("/mfa/enable", response_model=MFAEnableResponse)
async def mfa_enable(request: Request, session: AsyncSession = Depends(get_db), current_user: dict[str, str] = Depends(get_current_jwt_user)):
    # Minimal MFA: generate a secret and save it, require verification to set enabled flag.
    import base64
    import hmac
    import struct
    import hashlib
    import secrets

    user = await session.scalar(select(User).where(User.id == current_user["id"]))
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    secret_bytes = secrets.token_bytes(20)
    secret_b32 = base64.b32encode(secret_bytes).decode("utf-8").strip("=")
    user.mfa_secret = secret_b32
    user.mfa_enabled = False
    await session.commit()

    # otpauth_url: label is email; issuer is FinShieldAI
    otpauth_url = f"otpauth://totp/FinShieldAI:{user.email}?secret={secret_b32}&issuer=FinShieldAI&algorithm=SHA1&digits=6&period=30"

    await _audit(
        session,
        request=request,
        action="auth.mfa_enable",
        resource_type="user",
        resource_id=str(user.id),
        user_id=str(user.id),
        details={"mfa_enabled_before": user.mfa_enabled},
    )
    return {"otpauth_url": otpauth_url, "mfa_secret": secret_b32}


@router.post("/mfa/verify")
async def mfa_verify(payload: MFAVerifyRequest, request: Request, session: AsyncSession = Depends(get_db), current_user: dict[str, str] = Depends(get_current_jwt_user)):
    user = await session.scalar(select(User).where(User.id == current_user["id"]))
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if not user.mfa_secret:
        raise HTTPException(status_code=400, detail="MFA not initialized")

    if not totp_verify(user.mfa_secret, str(payload.code).strip()):
        await _audit(
            session,
            request=request,
            action="auth.mfa_verify_failed",
            resource_type="user",
            resource_id=str(user.id),
            user_id=str(user.id),
            details=None,
        )
        raise HTTPException(status_code=401, detail="Invalid MFA code")

    user.mfa_enabled = True
    await session.commit()

    await _audit(
        session,
        request=request,
        action="auth.mfa_verify",
        resource_type="user",
        resource_id=str(user.id),
        user_id=str(user.id),
        details=None,
    )
    return {"status": "ok"}

