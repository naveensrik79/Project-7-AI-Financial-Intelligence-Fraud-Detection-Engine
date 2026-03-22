from __future__ import annotations

import asyncio

from sqlalchemy import select

from app.db.database import AsyncSessionLocal
from app.models.user import User


async def main() -> None:
    async with AsyncSessionLocal() as session:
        user = await session.scalar(select(User).where(User.email == "admin@finshield.local"))
        if not user:
            print("admin_not_found")
            return
        h = user.password_hash or ""
        print(f"admin_found password_hash_prefix={h[:20]!r} length={len(h)}")


if __name__ == "__main__":
    asyncio.run(main())

