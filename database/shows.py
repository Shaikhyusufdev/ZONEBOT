"""Show repository operations."""

import asyncio
import time
import uuid
from typing import Any, Dict, List, Optional

from motor.motor_asyncio import AsyncIOMotorDatabase
from rapidfuzz import fuzz, process

from services.title_normalizer import normalize_title
from utils.helpers import utc_now


class ShowRepository:
    def __init__(self, db: AsyncIOMotorDatabase):
        self.col = db.shows
        self.aliases_col = db.title_aliases
        self._cache_docs: List[Dict[str, Any]] = []
        self._cache_ts: float = 0.0

    async def upsert_show(
        self,
        canonical_title: str,
        normalized_title: str,
        category: str = "tv_show",
        aliases: Optional[List[str]] = None,
        year: Optional[int] = None,
        part_label: Optional[str] = None,
        featured: bool = False,
    ) -> Dict[str, Any]:
        existing = await self.col.find_one({"normalized_title": normalized_title})
        now = utc_now()
        if existing:
            merged_aliases = sorted(set(existing.get("aliases", []) + (aliases or [])))
            update_fields: Dict[str, Any] = {"aliases": merged_aliases, "updated_at": now}
            if year and not existing.get("year"):
                update_fields["year"] = year
            if part_label and not existing.get("part_label"):
                update_fields["part_label"] = part_label
            await self.col.update_one({"show_id": existing["show_id"]}, {"$set": update_fields})
            return await self.col.find_one({"show_id": existing["show_id"]})

        show_id = f"show_{uuid.uuid4().hex[:12]}"
        doc = {
            "show_id": show_id,
            "canonical_title": canonical_title,
            "normalized_title": normalized_title,
            "aliases": sorted(set(aliases or [])),
            "category": category,
            "year": year,
            "part_label": part_label,
            "available_seasons": [],
            "featured": featured,
            "search_count": 0,
            "created_at": now,
            "updated_at": now,
        }
        await self.col.insert_one(doc)
        self._cache_ts = 0.0  # naya show aaya, cache refresh ho
        return doc

    async def add_season_to_show(self, show_id: str, season_number: int) -> None:
        await self.col.update_one(
            {"show_id": show_id},
            {"$addToSet": {"available_seasons": season_number}, "$set": {"updated_at": utc_now()}},
        )

    async def get_by_id(self, show_id: str) -> Optional[Dict[str, Any]]:
        return await self.col.find_one({"show_id": show_id})

    async def get_by_normalized_title(self, normalized_title: str) -> Optional[Dict[str, Any]]:
        return await self.col.find_one({"normalized_title": normalized_title})

    async def list_all_shows(self, limit: int = 1000) -> List[Dict[str, Any]]:
        return await self.col.find({}).to_list(length=limit)

    async def _all_cached(self) -> List[Dict[str, Any]]:
        if self._cache_docs and (time.time() - self._cache_ts) < 120:
            return self._cache_docs
        proj = {
            "show_id": 1, "canonical_title": 1, "normalized_title": 1, "aliases": 1,
            "category": 1, "year": 1, "part_label": 1, "search_count": 1,
            "available_seasons": 1, "featured": 1,
        }
        docs: List[Dict[str, Any]] = []
        last_id = None
        while True:  # short cursors in batches (Atlas drops long ones: CursorNotFound)
            q = {"_id": {"$gt": last_id}} if last_id is not None else {}
            batch = None
            for attempt in range(5):
                try:
                    batch = await self.col.find(q, {**proj, "_id": 1}).sort("_id", 1).limit(2000).to_list(length=2000)
                    break
                except Exception:
                    if attempt == 4:
                        raise
                    await asyncio.sleep(1 + attempt)
            if not batch:
                break
            last_id = batch[-1]["_id"]
            docs.extend(batch)
        self._cache_docs = docs
        self._cache_ts = time.time()
        return self._cache_docs

    async def find_candidates(self, query: str, limit: int = 1500) -> List[Dict[str, Any]]:
        """Fast candidate shortlist: substring token hits + fuzzy (typo) hits."""
        docs = await self._all_cached()
        q = normalize_title(query)
        if not q:
            return docs[:limit]
        tokens = [t for t in q.split() if len(t) >= 2]
        picked: Dict[str, Dict[str, Any]] = {}
        names = []
        for d in docs:
            nt = d.get("normalized_title", "") or ""
            names.append(nt)
            # compact check: "kgf" must also find "k g f" (from K.G.F file names)
            if (tokens and any(t in nt for t in tokens)) or nt.replace(" ", "").startswith(q.replace(" ", "")):
                picked[d["show_id"]] = d
        for _name, _score, idx in process.extract(q, names, scorer=fuzz.WRatio, limit=150, score_cutoff=60):
            picked.setdefault(docs[idx]["show_id"], docs[idx])
        return list(picked.values())[:limit]

    async def search_text(self, query: str, limit: int = 30) -> List[Dict[str, Any]]:
        try:
            cursor = self.col.find({"$text": {"$search": query}}).limit(limit)
            return await cursor.to_list(length=limit)
        except Exception:
            return []

    async def add_alias(self, show_id: str, alias_raw: str, alias_normalized: str) -> None:
        await self.col.update_one({"show_id": show_id}, {"$addToSet": {"aliases": alias_raw}})
        await self.aliases_col.update_one(
            {"alias_normalized": alias_normalized},
            {
                "$set": {
                    "alias_raw": alias_raw,
                    "alias_normalized": alias_normalized,
                    "show_id": show_id,
                    "updated_at": utc_now(),
                }
            },
            upsert=True,
        )

    async def find_by_alias(self, alias_normalized: str) -> Optional[Dict[str, Any]]:
        alias_doc = await self.aliases_col.find_one({"alias_normalized": alias_normalized})
        if alias_doc:
            return await self.get_by_id(alias_doc["show_id"])
        return await self.col.find_one({"aliases": alias_normalized})

    async def increment_search_count(self, show_id: str) -> None:
        await self.col.update_one({"show_id": show_id}, {"$inc": {"search_count": 1}})

    async def count_shows(self) -> int:
        return await self.col.count_documents({})
