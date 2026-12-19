"""PC se chalane ke liye (optional). Phone se: bot me /fixdb use karo.

    python scripts/fix_metadata.py          # dry run
    python scripts/fix_metadata.py --apply  # real
"""

import asyncio
import sys

sys.path.insert(0, ".")

from motor.motor_asyncio import AsyncIOMotorClient  # noqa: E402

from config import get_settings  # noqa: E402
from database.shows import ShowRepository  # noqa: E402
from services.metadata_fix import fix_all  # noqa: E402


async def main(apply: bool) -> None:
    st = get_settings()
    client = AsyncIOMotorClient(st.mongo_uri)
    db = client[st.mongo_db_name]

    async def show(msg: str) -> None:
        print(msg)

    res = await fix_all(db, ShowRepository(db), apply, progress=show)
    print(res)
    if not apply:
        print("Dry run only. Run with --apply to write.")
    client.close()


if __name__ == "__main__":
    asyncio.run(main("--apply" in sys.argv))
