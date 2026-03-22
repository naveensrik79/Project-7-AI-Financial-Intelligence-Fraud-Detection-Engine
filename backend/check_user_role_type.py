from __future__ import annotations

import asyncio

from sqlalchemy import text

from app.db.database import AsyncSessionLocal


async def main() -> None:
    async with AsyncSessionLocal() as session:
        row = await session.execute(
            text(
                """
                SELECT
                  data_type,
                  udt_name
                FROM information_schema.columns
                WHERE table_name = 'users'
                  AND column_name = 'role'
                """
            )
        )
        r = row.first()
        print("users.role column:", r)


if __name__ == "__main__":
    asyncio.run(main())

