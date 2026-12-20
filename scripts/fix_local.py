"""PC se SAFE aur FAST fix (bot band rakho).

    python scripts/fix_local.py          # dry run (kuch change nahi)
    python scripts/fix_local.py --apply  # real fix

- Bot nahi chalta, koi user/search beech me nahi aata.
- Chhote batches + har DB call ka retry => CursorNotFound / net hiccup se nahi toot'ta.
- Updates bulk me hote hain (fast). Dobara chalana safe hai (resume jaisa).
"""

import asyncio
import re
import sys
import time
import uuid
from typing import Any, Dict, List, Optional

sys.path.insert(0, ".")

from motor.motor_asyncio import AsyncIOMotorClient  # noqa: E402
from pymongo import UpdateOne  # noqa: E402

from config import get_settings  # noqa: E402
from database.media import _split_languages  # noqa: E402
from services.metadata_extractor import extract_metadata  # noqa: E402
from utils.helpers import utc_now  # noqa: E402

GENERIC = re.compile(r"^media_\d+\.\w+$", re.IGNORECASE)


async def retry(fn, what: str = "db"):
    for attempt in range(8):
        try:
            return await fn()
        except Exception as exc:  # network / cursor hiccup
            wait = min(30, 2 * (attempt + 1))
            print(f"   ! {what} fail ({type(exc).__name__}), {wait}s baad retry...")
            await asyncio.sleep(wait)
    raise RuntimeError(f"{what} baar-baar fail hua")


async def read_all_media(col) -> List[Dict[str, Any]]:
    docs: List[Dict[str, Any]] = []
    last_id = None
    proj = {"media_id": 1, "original_filename": 1, "show_id": 1, "season_number": 1,
            "episode_number": 1, "title": 1, "normalized_title": 1, "quality": 1,
            "language": 1, "languages": 1, "category": 1, "file_format": 1}
    while True:
        q = {"_id": {"$gt": last_id}} if last_id is not None else {}
        batch = await retry(lambda: col.find(q, proj).sort("_id", 1).limit(500).to_list(length=500), "read media")
        if not batch:
            break
        last_id = batch[-1]["_id"]
        docs.extend(batch)
        if len(docs) % 5000 < 500:
            print(f"   read {len(docs)} files...")
    return docs


async def main(apply: bool) -> None:
    st = get_settings()
    print("DB:", st.mongo_db_name)
    client = AsyncIOMotorClient(st.mongo_uri, serverSelectionTimeoutMS=20000)
    db = client[st.mongo_db_name]
    media, shows = db.media, db.shows
    t0 = time.time()

    print("1/6 Files padh raha hoon...")
    docs = await read_all_media(media)
    print(f"    total files: {len(docs)}")

    print("2/6 Filenames se metadata nikal raha hoon...")
    plan: List[Dict[str, Any]] = []  # per media: new fields + meta for show
    for d in docs:
        fname = d.get("original_filename") or ""
        m = extract_metadata(fname) if fname and not GENERIC.match(fname) else None
        if m is not None and m.normalized_title:
            new = {
                "title": m.title, "normalized_title": m.normalized_title,
                "season_number": m.season_number, "episode_number": m.episode_number,
                "quality": m.quality, "language": m.language,
                "languages": _split_languages(m.language), "category": m.category,
            }
            if m.file_format != "Unknown":
                new["file_format"] = m.file_format
            plan.append({"doc": d, "new": new, "norm": m.normalized_title, "meta": m})
        else:
            plan.append({"doc": d, "new": None, "norm": None, "meta": None})

    norms = {p["norm"] for p in plan if p["norm"]}
    print(f"    unique shows (fix ke baad): {len(norms)}")
    if not apply:
        changed = sum(
            1 for p in plan if p["new"] and any(p["doc"].get(k) != v for k, v in p["new"].items())
        )
        before = await retry(lambda: shows.count_documents({}), "count shows")
        print(f"\nDRY RUN: files={len(docs)}, badlenge={changed}, shows {before} -> ~{len(norms)}")
        print("Asli fix: python scripts/fix_local.py --apply")
        client.close()
        return

    print("3/6 Shows bana/match kar raha hoon...")
    norm_to_id: Dict[str, str] = {}
    norm_list = sorted(norms)
    for i in range(0, len(norm_list), 500):
        chunk = norm_list[i : i + 500]
        found = await retry(
            lambda: shows.find({"normalized_title": {"$in": chunk}}, {"show_id": 1, "normalized_title": 1}).to_list(length=2000),
            "find shows",
        )
        for s in found:
            norm_to_id.setdefault(s["normalized_title"], s["show_id"])
    first_meta: Dict[str, Any] = {}
    for p in plan:
        if p["norm"] and p["norm"] not in first_meta:
            first_meta[p["norm"]] = p["meta"]
    now = utc_now()
    new_shows = []
    for norm in norm_list:
        if norm in norm_to_id:
            continue
        m = first_meta[norm]
        sid = f"show_{uuid.uuid4().hex[:12]}"
        norm_to_id[norm] = sid
        new_shows.append({
            "show_id": sid, "canonical_title": m.title, "normalized_title": norm,
            "aliases": [], "category": m.category, "year": m.year, "part_label": m.part_label,
            "available_seasons": [], "featured": False, "search_count": 0,
            "created_at": now, "updated_at": now,
        })
    for i in range(0, len(new_shows), 500):
        chunk = new_shows[i : i + 500]
        await retry(lambda: shows.insert_many(chunk, ordered=False), "insert shows")
    print(f"    naye shows: {len(new_shows)}, purane reuse: {len(norm_list) - len(new_shows)}")

    print("4/6 Media records update kar raha hoon (bulk)...")
    ops, structure, used = [], {}, set()
    for p in plan:
        d, new = p["doc"], p["new"]
        if new:
            sid = norm_to_id[p["norm"]]
            new = dict(new, show_id=sid)
            if any(d.get(k) != v for k, v in new.items()):
                ops.append(UpdateOne({"_id": d["_id"]}, {"$set": new}))
            season, episode = new["season_number"], new["episode_number"]
        else:
            sid, season, episode = d.get("show_id"), d.get("season_number"), d.get("episode_number")
        if sid:
            used.add(sid)
            if season is not None:
                structure.setdefault(sid, {}).setdefault(season, {}).setdefault(episode, []).append(d.get("media_id"))
    done = 0
    for i in range(0, len(ops), 500):
        chunk = ops[i : i + 500]
        await retry(lambda: media.bulk_write(chunk, ordered=False), "bulk update media")
        done += len(chunk)
        if done % 5000 < 500:
            print(f"   updated {done}/{len(ops)}")
    print(f"    media updated: {len(ops)}")

    print("5/6 Seasons / episodes dobara bana raha hoon...")
    await retry(lambda: db.seasons.delete_many({}), "clear seasons")
    await retry(lambda: db.episodes.delete_many({}), "clear episodes")
    season_docs, episode_docs, show_seasons = [], [], {}
    for sid, seasons in structure.items():
        show_seasons[sid] = sorted(seasons)
        for s_num, eps in seasons.items():
            season_id = f"season_{uuid.uuid4().hex[:12]}"
            season_docs.append({
                "season_id": season_id, "show_id": sid, "season_number": s_num,
                "season_title": f"Season {s_num}",
                "available_episodes": sorted(e for e in eps if e is not None),
                "metadata": {}, "created_at": now, "updated_at": now,
            })
            for e_num, mids in eps.items():
                if e_num is None:
                    continue
                episode_docs.append({
                    "episode_id": f"ep_{uuid.uuid4().hex[:12]}", "show_id": sid,
                    "season_id": season_id, "season_number": s_num, "episode_number": e_num,
                    "episode_title": f"Episode {e_num}", "release_date": None,
                    "media_versions": mids, "created_at": now, "updated_at": now,
                })
    for i in range(0, len(season_docs), 500):
        c = season_docs[i : i + 500]
        await retry(lambda: db.seasons.insert_many(c), "insert seasons")
    for i in range(0, len(episode_docs), 500):
        c = episode_docs[i : i + 500]
        await retry(lambda: db.episodes.insert_many(c), "insert episodes")

    print("6/6 Shows me seasons set + khali shows delete...")
    await retry(lambda: shows.update_many({}, {"$set": {"available_seasons": []}}), "reset seasons")
    items = list(show_seasons.items())
    for i in range(0, len(items), 500):
        chunk = [UpdateOne({"show_id": sid}, {"$set": {"available_seasons": nums}}) for sid, nums in items[i : i + 500]]
        await retry(lambda: shows.bulk_write(chunk, ordered=False), "set show seasons")
    deleted = await retry(lambda: shows.delete_many({"show_id": {"$nin": list(used)}}), "delete empty shows")
    after = await retry(lambda: shows.count_documents({}), "count shows")

    print(f"\nDONE in {int(time.time() - t0)}s: files={len(docs)}, media_updated={len(ops)}, "
          f"shows_now={after}, shows_deleted={deleted.deleted_count}, seasons={len(season_docs)}, episodes={len(episode_docs)}")
    client.close()


if __name__ == "__main__":
    asyncio.run(main("--apply" in sys.argv))
