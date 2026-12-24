"""Filenames me @channel, website aur [tag] naam ginta hai. Sirf padhta hai, kuch change nahi.

    python scripts/find_junk.py            # junk naam ki ginti
    python scripts/find_junk.py --preview  # filename -> naya title (40 namune)
"""

import asyncio
import random
import re
import sys
from collections import Counter

sys.path.insert(0, ".")

from motor.motor_asyncio import AsyncIOMotorClient  # noqa: E402

from config import get_settings  # noqa: E402
from services.metadata_extractor import extract_metadata  # noqa: E402

PATTERNS = (
    re.compile(r"@[A-Za-z0-9_]+"),
    re.compile(r"www[._ ][A-Za-z0-9-]+[._ ][A-Za-z]{2,4}", re.IGNORECASE),
    re.compile(r"^\s*[\[\(\{][^\]\)\}]{3,30}[\]\)\}]"),
)


async def main() -> None:
    st = get_settings()
    client = AsyncIOMotorClient(st.mongo_uri, serverSelectionTimeoutMS=20000)
    col = client[st.mongo_db_name].media
    found: Counter = Counter()
    tagged: list = []
    last_id, total = None, 0
    while True:
        q = {"_id": {"$gt": last_id}} if last_id is not None else {}
        docs = await col.find(q, {"original_filename": 1}).sort("_id", 1).limit(1000).to_list(length=1000)
        if not docs:
            break
        last_id = docs[-1]["_id"]
        total += len(docs)
        for d in docs:
            name = d.get("original_filename") or ""
            if any(p.search(name) for p in PATTERNS):
                tagged.append(name)
            for pattern in PATTERNS:
                for hit in pattern.findall(name):
                    found[hit.strip().lower()] += 1
    print(f"DB: {st.mongo_db_name}, files: {total}")
    if "--preview" in sys.argv:
        for name in random.sample(tagged, min(40, len(tagged))):
            print(f"{name}\n      -> {extract_metadata(name).title}")
    else:
        for name, count in found.most_common(60):
            print(f"{count:6}  {name}")
    client.close()


if __name__ == "__main__":
    asyncio.run(main())
