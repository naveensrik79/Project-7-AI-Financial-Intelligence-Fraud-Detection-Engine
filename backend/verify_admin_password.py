from __future__ import annotations

import asyncio

from sqlalchemy import select

from app.core.security import verify_password
from app.db.database import AsyncSessionLocal
from app.models.user import User


async def main() -> None:
    async with AsyncSessionLocal() as session:
        user = await session.scalar(select(User).where(User.email == "admin@finshield.local"))
        if not user:
            print("admin_not_found")
            return
        ok = verify_password("Admin123!@#", user.password_hash)
        print(f"verify_password_ok={ok}")
        print(f"stored_prefix={str(user.password_hash)[:20]!r}")


if __name__ == "__main__":
    asyncio.run(main())

