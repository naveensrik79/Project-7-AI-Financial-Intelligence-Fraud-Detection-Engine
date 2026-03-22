from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from sqlalchemy import func, select

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db.database import AsyncSessionLocal
from app.models.entity import Entity
from app.models.transaction import Transaction


async def main() -> None:
    async with AsyncSessionLocal() as session:
        ent = await session.scalar(select(func.count()).select_from(Entity))
        tx = await session.scalar(select(func.count()).select_from(Transaction))
        print(f"entities={int(ent or 0)}")
        print(f"transactions={int(tx or 0)}")


if __name__ == "__main__":
    asyncio.run(main())

