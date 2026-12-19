"""Media repository operations with dynamic filtering and composite identity."""

import re
import uuid
from typing import Any, Dict, List, Optional
from motor.motor_asyncio import AsyncIOMotorDatabase

from services.query_parser import LANGUAGE_ALIASES
from utils.helpers import utc_now

# Stored quality is "2160p / 4K"; this also catches 2K / UHD / 8K / 4320p.
_HIGH_QUALITY_REGEX = r"(2160p|4k|2k|uhd|4320p|8k)"


def _size_bucket_query(bucket: str) -> Dict[str, Any]:
    mb = 1024 * 1024
    gb = 1024 * mb
    mapping = {
        "lt_300mb": {"$lt": 300 * mb},
        "300_700mb": {"$gte": 300 * mb, "$lt": 700 * mb},
        "700mb_1_5gb": {"$gte": 700 * mb, "$lt": int(1.5 * gb)},
        "1_5_3gb": {"$gte": int(1.5 * gb), "$lt": 3 * gb},
        "gt_3gb": {"$gte": 3 * gb},
    }
    return mapping.get(bucket, {})


def _split_languages(language: Any) -> List[str]:
    """'Hindi + Tamil' -> ['Hindi', 'Tamil']; 'Unknown' / empty -> []."""
    if not language:
        return []
    if isinstance(language, (list, tuple)):
        parts = [str(p).strip() for p in language]
    else:
        parts = [p.strip() for p in str(language).split("+")]
    return [p for p in parts if p and p.lower() != "unknown"]


def _language_conditions(lang: str) -> Dict[str, Any]:
    """Mongo condition for the language filter.

    Hindi  -> every file that has Hindi in it: "Hindi", "Hindi + Tamil", multi-audio ...
    dual   -> exactly 2 languages, multi -> 3 or more (or "Multi Audio").
    Works for old records too (no `languages` list): it falls back to the text fields.
    """
    low = str(lang).strip().lower()
    multi_text = {"language": {"$regex": "multi", "$options": "i"}}
    if low == "dual":
        return {
            "$or": [
                {"languages.1": {"$exists": True}, "languages.2": {"$exists": False}},
                {"language": {"$regex": r"^[^+]+\+[^+]+$"}},
            ]
        }
    if low in ("multi", "multi-audio"):
        return {
            "$or": [
                {"languages.2": {"$exists": True}},
                {"language": {"$regex": r"\+.*\+"}},
                multi_text,
            ]
        }
    # normal language: canonical name + its long aliases (hindi, ...) but not 3-letter codes
    canonical = next((v for v in LANGUAGE_ALIASES.values() if v.lower() == low), str(lang))
    names = {canonical.lower()} | {k for k, v in LANGUAGE_ALIASES.items() if v == canonical and len(k) > 3 and " " not in k and "-" not in k}
    pattern = r"(?<![A-Za-z])(" + "|".join(re.escape(n) for n in sorted(names)) + r")(?![A-Za-z])"
    return {
        "$or": [
            {"languages": canonical},
            {"language": {"$regex": pattern, "$options": "i"}},
            multi_text,  # multi-audio files can contain this language too
            {"original_filename": {"$regex": pattern, "$options": "i"}},
        ]
    }


def _quality_conditions(qual: str) -> Dict[str, Any]:
    """720p -> also "480p / 720p / 1080p". Falls back to the filename for old records."""
    if str(qual).lower() in ("2160p", "4k", "2160p / 4k"):
        pattern = r"(?<![A-Za-z0-9])" + _HIGH_QUALITY_REGEX + r"(?![A-Za-z0-9])"
    else:
        pattern = rf"(?<!\d){re.escape(str(qual))}(?!\d)"
    return {
        "$or": [
            {"quality": {"$regex": pattern, "$options": "i"}},
            {"original_filename": {"$regex": pattern, "$options": "i"}},
        ]
    }


class MediaRepository:
    def __init__(self, db: AsyncIOMotorDatabase):
        self.col = db.media

    async def upsert_media(self, record: Dict[str, Any]) -> tuple[Dict[str, Any], bool]:
        """Insert or update a media record. Returns (doc, created_new)."""
        now = utc_now()
        file_unique_id = record.get("telegram_file_unique_id")
        source_id = record.get("source_id")
        source_msg_id = record.get("source_message_id")

        existing = None
        if file_unique_id:
            existing = await self.col.find_one({"telegram_file_unique_id": file_unique_id})
        if not existing and source_id is not None and source_msg_id is not None:
            existing = await self.col.find_one(
                {"source_ids": source_id, "source_message_ids": source_msg_id}
            )

        if existing:
            add_to_set: Dict[str, Any] = {}
            if source_id is not None:
                add_to_set["source_ids"] = source_id
            if source_msg_id is not None:
                add_to_set["source_message_ids"] = source_msg_id
            update_op: Dict[str, Any] = {"$set": {"updated_at": now, "availability_status": "available"}}
            if add_to_set:
                update_op["$addToSet"] = add_to_set
            await self.col.update_one({"media_id": existing["media_id"]}, update_op)
            return await self.col.find_one({"media_id": existing["media_id"]}), False

        media_id = record.get("media_id") or f"med_{uuid.uuid4().hex[:12]}"
        doc = {
            "media_id": media_id,
            "show_id": record.get("show_id"),
            "season_number": record.get("season_number"),
            "episode_number": record.get("episode_number"),
            "part_label": record.get("part_label"),
            "part_number": record.get("part_number"),
            "title": record.get("title", "Unknown"),
            "normalized_title": record.get("normalized_title", ""),
            "original_filename": record.get("original_filename", ""),
            "category": record.get("category", "tv_show"),
            "year": record.get("year"),
            "release_date": record.get("release_date"),
            "language": record.get("language", "Unknown"),
            "languages": record.get("languages") or _split_languages(record.get("language")),
            "quality": record.get("quality", "Unknown"),
            "release_type": record.get("release_type"),
            "file_size": record.get("file_size", 0),
            "file_format": record.get("file_format", "Unknown"),
            "telegram_file_id": record.get("telegram_file_id"),
            "telegram_file_unique_id": file_unique_id,
            "source_ids": [source_id] if source_id is not None else record.get("source_ids", []),
            "source_message_ids": (
                [source_msg_id] if source_msg_id is not None else record.get("source_message_ids", [])
            ),
            "availability_status": record.get("availability_status", "available"),
            "metadata_confidence": record.get("metadata_confidence", 1.0),
            "is_unclassified": record.get("is_unclassified", False),
            "featured": record.get("featured", False),
            "download_count": 0,
            "date_added": record.get("date_added") or now,
            "updated_at": now,
        }
        await self.col.insert_one(doc)
        return doc, True

    async def get_by_id(self, media_id: str) -> Optional[Dict[str, Any]]:
        return await self.col.find_one({"media_id": media_id})

    async def update_metadata(self, media_id: str, fields: Dict[str, Any]) -> bool:
        fields["updated_at"] = utc_now()
        res = await self.col.update_one({"media_id": media_id}, {"$set": fields})
        return res.matched_count > 0

    async def increment_downloads(self, media_id: str) -> None:
        await self.col.update_one({"media_id": media_id}, {"$inc": {"download_count": 1}})

    def build_filter_query(
        self,
        show_id: Optional[str] = None,
        season_number: Optional[int] = None,
        episode_number: Optional[int] = None,
        filters: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        query: Dict[str, Any] = {"availability_status": "available"}
        if show_id:
            query["show_id"] = show_id
        if season_number is not None:
            query["season_number"] = season_number
        if episode_number is not None:
            query["episode_number"] = episode_number

        if filters:
            if filters.get("seasons"):
                query["season_number"] = {"$in": list(filters["seasons"])}
            elif filters.get("season") is not None:
                query["season_number"] = filters["season"]

            if filters.get("episodes"):
                query["episode_number"] = {"$in": list(filters["episodes"])}
            elif filters.get("episode") is not None:
                query["episode_number"] = filters["episode"]

            if filters.get("year") is not None:
                query["year"] = int(filters["year"])

            conditions: List[Dict[str, Any]] = []
            if filters.get("language"):
                conditions.append(_language_conditions(filters["language"]))
            if filters.get("quality"):
                conditions.append(_quality_conditions(filters["quality"]))
            if conditions:
                query["$and"] = conditions

            if filters.get("category"):
                query["category"] = filters["category"]
            if filters.get("file_format"):
                query["file_format"] = filters["file_format"]
            if filters.get("source_id") is not None:
                query["source_ids"] = filters["source_id"]
            if filters.get("file_size"):
                size_q = _size_bucket_query(filters["file_size"])
                if size_q:
                    query["file_size"] = size_q
        return query

    async def find_media(
        self,
        show_id: Optional[str] = None,
        season_number: Optional[int] = None,
        episode_number: Optional[int] = None,
        filters: Optional[Dict[str, Any]] = None,
        limit: int = 200,
    ) -> List[Dict[str, Any]]:
        query = self.build_filter_query(show_id, season_number, episode_number, filters)
        cursor = self.col.find(query).sort(
            [("season_number", 1), ("episode_number", 1), ("date_added", -1)]
        ).limit(limit)
        return await cursor.to_list(length=limit)

    async def get_distinct_values(
        self,
        field: str,
        base_query: Optional[Dict[str, Any]] = None,
    ) -> List[Any]:
        query = dict(base_query or {"availability_status": "available"})
        if field == "language":
            field = "languages"  # distinct() on an array returns each element
        values = await self.col.distinct(field, query)
        cleaned = [v for v in values if v is not None and v != ""]
        try:
            return sorted(cleaned)
        except TypeError:
            return cleaned

    async def list_unclassified(self, limit: int = 20) -> List[Dict[str, Any]]:
        cursor = self.col.find({"is_unclassified": True}).sort("date_added", -1).limit(limit)
        return await cursor.to_list(length=limit)

    async def count_media(self) -> int:
        return await self.col.count_documents({"availability_status": "available"})