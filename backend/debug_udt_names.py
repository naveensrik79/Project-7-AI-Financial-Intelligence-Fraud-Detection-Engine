from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import text

from app.db.database import AsyncSessionLocal


async def main() -> None:
    async with AsyncSessionLocal() as session:
        q = text(
            """
            SELECT table_schema, table_name, column_name, udt_name
            FROM information_schema.columns
            WHERE table_schema='public'
              AND table_name='notifications'
              AND column_name='type';
            """
        )
        rows = (await session.execute(q)).all()
        for r in rows:
            print(dict(r._mapping))


if __name__ == "__main__":
    asyncio.run(main())

