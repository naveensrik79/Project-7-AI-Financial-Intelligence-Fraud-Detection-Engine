from __future__ import annotations

import os
import socket
import ssl
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import declarative_base

# Always load backend/.env regardless of the current working directory.
_backend_dir = Path(__file__).resolve().parents[2]
_env_path = _backend_dir / ".env"
load_dotenv(dotenv_path=str(_env_path), override=False)


def _env_bool(name: str, default: str = "false") -> bool:
    return os.getenv(name, default).strip().lower() in {"1", "true", "yes", "y", "on"}


DATABASE_URL = os.getenv("DATABASE_URL")
if not DATABASE_URL:
    raise RuntimeError(
        "DATABASE_URL must be set to your Supabase/Postgres connection string. "
        "SQLite is not supported in this configuration."
    )
if DATABASE_URL.startswith("sqlite+"):
    raise RuntimeError(
        "SQLite is not supported in this configuration. "
        "Set DATABASE_URL to your Supabase/Postgres connection string."
    )

# Supabase/Postgres connection tuning
_raw_url = urlparse(DATABASE_URL)
_host = _raw_url.hostname or ""
_port = _raw_url.port or 5432

_prefer_ipv4 = _env_bool("DB_PREFER_IPV4", "true")
if _prefer_ipv4 and _host:
    try:
        ipv4_infos = socket.getaddrinfo(_host, _port, socket.AF_INET, socket.SOCK_STREAM)
        if ipv4_infos:
            _host = ipv4_infos[0][4][0]
    except Exception:
        # Best-effort only; if resolution fails we still try the original host.
        pass

_connect_args: dict[str, object] = {}

_raw_password = None
try:
    _raw_password = DATABASE_URL.split(":", 1)[1].split("@", 1)[0]  # best-effort extraction
except Exception:
    _raw_password = None

_ssl_skip_verify = _env_bool("DB_SSL_SKIP_VERIFY", "false")
_use_ssl_no_verify = _ssl_skip_verify or _raw_password is not None or "supabase" in DATABASE_URL.lower()
if _use_ssl_no_verify:
    _ctx = ssl.create_default_context()
    _ctx.check_hostname = False
    _ctx.verify_mode = ssl.CERT_NONE
    _connect_args["ssl"] = _ctx

_timeout_s = os.getenv("DB_CONNECT_TIMEOUT", "").strip()
if _timeout_s.isdigit():
    _connect_args["timeout"] = int(_timeout_s)

# Ensure DDL/DML operates in the expected schema when the role has multiple schemas.
_connect_args["server_settings"] = {"search_path": "public"}

# Note: pool settings below are safe defaults; keep conservative limits for local dev.
engine = create_async_engine(
    DATABASE_URL.replace(_raw_url.hostname or "", _host) if _host and _raw_url.hostname else DATABASE_URL,
    echo=False,
    pool_pre_ping=True,
    pool_recycle=1800,
    connect_args=_connect_args,
)

AsyncSessionLocal = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

Base = declarative_base()


async def get_db():
    async with AsyncSessionLocal() as session:
        yield session
