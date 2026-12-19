"""One-time migration: re-read every stored filename with the FIXED extractor.

Fixes old records: quality 'Unknown', wrong language list, 'Complete' / episode names
inside the show title (shows split into many fake shows), missing season/episode.

Run from the project folder (PowerShell):
    python scripts/fix_metadata.py          # dry run: only prints how many would change
    python scripts/fix_metadata.py --apply  # really writes to MongoDB

Stop bulk indexing first (do not run while a bulk job is active).
"""

import asyncio
import sys

sys.path.insert(0, ".")

from motor.motor_asyncio import AsyncIOMotorClient  # noqa: E402

from config import get_settings  # noqa: E402
from database.episodes import EpisodeRepository  # noqa: E402
from database.media import MediaRepository, _split_languages  # noqa: E402
from database.seasons import SeasonRepository  # noqa: E402
from database.shows import ShowRepository  # noqa: E402
from services.metadata_extractor import extract_metadata  # noqa: E402


async def main(apply: bool) -> None:
    st = get_settings()
    client = AsyncIOMotorClient(st.mongo_uri)
    db = client[st.mongo_db_name]
    shows, seasons, episodes = ShowRepository(db), SeasonRepository(db), EpisodeRepository(db)
    media = MediaRepository(db)

    total = changed = 0
    async for doc in db.media.find({}):
        total += 1
        fname = doc.get("original_filename") or ""
        if not fname:
            continue
        m = extract_metadata(fname)
        new = {
            "title": m.title,
            "normalized_title": m.normalized_title,
            "season_number": m.season_number,
            "episode_number": m.episode_number,
            "quality": m.quality,
            "language": m.language,
            "languages": _split_languages(m.language),
            "file_format": m.file_format if m.file_format != "Unknown" else doc.get("file_format", "Unknown"),
            "category": m.category,
        }
        if all(doc.get(k) == v for k, v in new.items()):
            continue
        changed += 1
        if not apply:
            continue

        show = await shows.upsert_show(
            canonical_title=m.title,
            normalized_title=m.normalized_title,
            category=m.category,
            year=m.year,
            part_label=m.part_label,
        )
        new["show_id"] = show["show_id"]
        await db.media.update_one({"media_id": doc["media_id"]}, {"$set": new})
        if m.season_number is not None:
            season = await seasons.upsert_season(show["show_id"], m.season_number)
            await shows.add_season_to_show(show["show_id"], m.season_number)
            if m.episode_number is not None:
                await seasons.add_episode_to_season(show["show_id"], m.season_number, m.episode_number)
                await episodes.upsert_episode(
                    show_id=show["show_id"],
                    season_id=season["season_id"],
                    season_number=m.season_number,
                    episode_number=m.episode_number,
                    media_id=doc["media_id"],
                )
        if changed % 200 == 0:
            print(f"...{changed} updated")

    print(f"Total media: {total} | would change / changed: {changed}")
    if not apply:
        print("Dry run only. Run with --apply to write.")
    client.close()


if __name__ == "__main__":
    asyncio.run(main("--apply" in sys.argv))
