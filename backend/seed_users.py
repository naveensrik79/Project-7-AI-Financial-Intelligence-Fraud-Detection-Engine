from __future__ import annotations

import asyncio
import subprocess
import sys
from pathlib import Path

from sqlalchemy import select

from app.core.security import hash_password
from app.db.database import AsyncSessionLocal
from app.models.user import User, UserRole


async def _run_alembic_upgrade() -> None:
    backend_dir = Path(__file__).resolve().parent
    # Run alembic in a separate process to avoid nested-event-loop issues in `alembic/env.py`.
    subprocess.run(
        [
            sys.executable,
            "-m",
            "alembic",
            "-c",
            str(backend_dir / "alembic.ini"),
            "upgrade",
            "head",
        ],
        cwd=str(backend_dir),
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


async def seed_admin_only() -> None:
    # Ensure schema exists (migrations).
    await _run_alembic_upgrade()

    async with AsyncSessionLocal() as session:
        admin_email = "admin@finshield.local"
        admin_password = "Admin123!@#"
        expected_password_hash = hash_password(admin_password)

        existing = await session.scalar(select(User).where(User.email == admin_email))
        if existing:
            # Ensure the default admin password is consistent across environments.
            # Some environments may already have this user created with a different
            # password hash, which breaks login.
            if (
                existing.password_hash != expected_password_hash
                or existing.role != UserRole.admin
                or existing.is_active is not True
            ):
                existing.password_hash = expected_password_hash
                existing.role = UserRole.admin
                existing.is_active = True
                await session.commit()
            return

        session.add(
            User(
                email=admin_email,
                password_hash=expected_password_hash,
                first_name="Admin",
                last_name="User",
                role=UserRole.admin,
                is_active=True,
            )
        )
        await session.commit()


if __name__ == "__main__":
    asyncio.run(seed_admin_only())

