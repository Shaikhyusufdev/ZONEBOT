"""Re-read every stored filename with the current extractor and rebuild the library.

Fixes old records: quality 'Unknown', wrong language list, 'Complete' / episode names
inside the show title (one show split into many fake shows), missing season/episode.
Then rebuilds the `seasons` and `episodes` collections and removes empty shows.

Used by the /fixdb bot command (works from the phone) and by scripts/fix_metadata.py.
"""

import asyncio
import uuid
from typing import Any, Awaitable, Callable, Dict, Optional, Set, Tuple

from database.media import _split_languages
from database.shows import ShowRepository
from services.metadata_extractor import extract_metadata
from utils.helpers import utc_now

_GENERIC_NAME = __import__("re").compile(r"^media_\d+\.\w+$", __import__("re").IGNORECASE)

Progress = Optional[Callable[[str], Awaitable[None]]]


async def fix_all(db: Any, shows_repo: ShowRepository, apply: bool, progress: Progress = None) -> Dict[str, int]:
    media_col, shows_col = db.media, db.shows
    total = changed = 0
    show_cache: Dict[str, str] = {}  # normalized_title -> show_id
    would_titles: Set[str] = set()
    # show_id -> season -> episode(or None) -> [media_id]
    structure: Dict[str, Dict[int, Dict[Optional[int], list]]] = {}
    used_show_ids: Set[str] = set()

    async def _iter_media(batch: int = 200):
        # Short-lived cursors: Atlas closes long idle cursors (CursorNotFound).
        last_id = None
        while True:
            q = {"_id": {"$gt": last_id}} if last_id is not None else {}
            docs = None
            for attempt in range(6):
                try:
                    docs = await media_col.find(q).sort("_id", 1).limit(batch).to_list(length=batch)
                    break
                except Exception:  # CursorNotFound / network hiccup: retry this batch
                    await asyncio.sleep(2 * (attempt + 1))
            if docs is None:
                raise RuntimeError("Database read kept failing, run /fixdb apply again")
            if not docs:
                return
            last_id = docs[-1]["_id"]
            for d in docs:
                yield d

    async for doc in _iter_media():
        total += 1
        fname = doc.get("original_filename") or ""
        if fname and not _GENERIC_NAME.match(fname):
            m = extract_metadata(fname)
            new = {
                "title": m.title,
                "normalized_title": m.normalized_title,
                "season_number": m.season_number,
                "episode_number": m.episode_number,
                "quality": m.quality,
                "language": m.language,
                "languages": _split_languages(m.language),
                "category": m.category,
            }
            if m.file_format != "Unknown":
                new["file_format"] = m.file_format
            norm = m.normalized_title
            would_titles.add(norm)
            show_id = doc.get("show_id")
            if apply:
                show_id = show_cache.get(norm)
                if show_id is None:
                    show = await shows_repo.upsert_show(
                        canonical_title=m.title,
                        normalized_title=norm,
                        category=m.category,
                        year=m.year,
                        part_label=m.part_label,
                    )
                    show_id = show["show_id"]
                    show_cache[norm] = show_id
                new["show_id"] = show_id
            if any(doc.get(k) != v for k, v in new.items()):
                changed += 1
                if apply:
                    await media_col.update_one({"media_id": doc["media_id"]}, {"$set": new})
            season, episode = m.season_number, m.episode_number
        else:
            show_id = doc.get("show_id")
            season, episode = doc.get("season_number"), doc.get("episode_number")

        if apply and show_id:
            used_show_ids.add(show_id)
            if season is not None:
                structure.setdefault(show_id, {}).setdefault(season, {}).setdefault(episode, []).append(
                    doc["media_id"]
                )
        if progress and total % 500 == 0:
            await progress(f"⏳ {total} files checked, {changed} fixed so far...")
        if total % 100 == 0:
            await asyncio.sleep(0)  # let the bot answer users meanwhile

    result = {"total": total, "changed": changed, "titles": len(would_titles), "shows_before": await shows_col.count_documents({})}
    if not apply:
        return result

    # ---- rebuild seasons / episodes from the media collection
    now = utc_now()
    await db.seasons.delete_many({})
    await db.episodes.delete_many({})
    season_docs, episode_docs = [], []
    show_seasons: Dict[str, list] = {}
    for show_id, seasons in structure.items():
        show_seasons[show_id] = sorted(seasons)
        for s_num, eps in seasons.items():
            season_id = f"season_{uuid.uuid4().hex[:12]}"
            season_docs.append(
                {
                    "season_id": season_id,
                    "show_id": show_id,
                    "season_number": s_num,
                    "season_title": f"Season {s_num}",
                    "available_episodes": sorted(e for e in eps if e is not None),
                    "metadata": {},
                    "created_at": now,
                    "updated_at": now,
                }
            )
            for e_num, media_ids in eps.items():
                if e_num is None:
                    continue
                episode_docs.append(
                    {
                        "episode_id": f"ep_{uuid.uuid4().hex[:12]}",
                        "show_id": show_id,
                        "season_id": season_id,
                        "season_number": s_num,
                        "episode_number": e_num,
                        "episode_title": f"Episode {e_num}",
                        "release_date": None,
                        "media_versions": media_ids,
                        "created_at": now,
                        "updated_at": now,
                    }
                )
    for i in range(0, len(season_docs), 500):
        await db.seasons.insert_many(season_docs[i : i + 500])
    for i in range(0, len(episode_docs), 500):
        await db.episodes.insert_many(episode_docs[i : i + 500])

    # ---- shows: set seasons, drop the ones with no files left
    await shows_col.update_many({}, {"$set": {"available_seasons": []}})
    for show_id, nums in show_seasons.items():
        await shows_col.update_one({"show_id": show_id}, {"$set": {"available_seasons": nums}})
    deleted = await shows_col.delete_many({"show_id": {"$nin": list(used_show_ids)}})
    shows_repo._cache_ts = 0.0  # force the search cache to reload

    result["shows_after"] = await shows_col.count_documents({})
    result["shows_deleted"] = deleted.deleted_count
    result["seasons"] = len(season_docs)
    result["episodes"] = len(episode_docs)
    return result
