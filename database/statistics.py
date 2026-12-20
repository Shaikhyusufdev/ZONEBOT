"""Statistics, analytics, force-join, groups, settings, and activity log operations."""

import uuid
from datetime import timedelta
from typing import Any, Dict, List, Optional
from motor.motor_asyncio import AsyncIOMotorDatabase

from utils.helpers import utc_now


class StatisticsRepository:
    def __init__(self, db: AsyncIOMotorDatabase):
        self.db = db

    async def log_search(
        self,
        user_id: int,
        raw_query: str,
        normalized_query: str,
        show_id: Optional[str] = None,
        season_number: Optional[int] = None,
        episode_number: Optional[int] = None,
        results_count: int = 0,
    ) -> None:
        await self.db.searches.insert_one(
            {
                "user_id": user_id,
                "raw_query": raw_query,
                "normalized_query": normalized_query,
                "show_id": show_id,
                "season_number": season_number,
                "episode_number": episode_number,
                "results_count": results_count,
                "searched_at": utc_now(),
            }
        )

    async def log_download(
        self,
        user_id: int,
        media_id: str,
        show_id: Optional[str] = None,
        season_number: Optional[int] = None,
        episode_number: Optional[int] = None,
        status: str = "delivered",
    ) -> None:
        await self.db.downloads.insert_one(
            {
                "user_id": user_id,
                "media_id": media_id,
                "show_id": show_id,
                "season_number": season_number,
                "episode_number": episode_number,
                "status": status,
                "downloaded_at": utc_now(),
            }
        )

    async def log_activity(
        self,
        actor_id: int,
        action: str,
        target: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        await self.db.activity_logs.insert_one(
            {
                "actor_id": actor_id,
                "action": action,
                "target": target,
                "details": details or {},
                "created_at": utc_now(),
            }
        )

    async def get_recent_logs(self, limit: int = 20) -> List[Dict[str, Any]]:
        return await self.db.activity_logs.find({}).sort("created_at", -1).limit(limit).to_list(length=limit)

    async def get_trending_shows(self, limit: int = 10, days: int = 14) -> List[Dict[str, Any]]:
        featured = await self.db.shows.find({"featured": True}).limit(limit).to_list(length=limit)
        cutoff = utc_now() - timedelta(days=days)
        pipeline = [
            {"$match": {"searched_at": {"$gte": cutoff}, "show_id": {"$ne": None}}},
            {"$group": {"_id": "$show_id", "count": {"$sum": 1}}},
            {"$sort": {"count": -1}},
            {"$limit": limit},
        ]
        agg = await self.db.searches.aggregate(pipeline).to_list(length=limit)
        seen = {s["show_id"] for s in featured}
        results = list(featured)
        for item in agg:
            sid = item["_id"]
            if sid not in seen:
                show = await self.db.shows.find_one({"show_id": sid})
                if show:
                    show["trend_score"] = item["count"]
                    results.append(show)
                    seen.add(sid)
        if len(results) < limit:
            top_shows = (
                await self.db.shows.find({})
                .sort([("search_count", -1), ("updated_at", -1)])
                .limit(limit)
                .to_list(length=limit)
            )
            for s in top_shows:
                if s["show_id"] not in seen:
                    results.append(s)
                    seen.add(s["show_id"])
                if len(results) >= limit:
                    break
        return results[:limit]

    async def get_dashboard_counts(self) -> Dict[str, int]:
        total_deliveries = await self.db.downloads.count_documents({"status": "delivered"})
        total_searches = await self.db.searches.count_documents({})
        return {
            "total_deliveries": total_deliveries,
            "total_searches": total_searches,
        }

    # --- Settings ---
    async def get_setting(self, key: str, default: Any = None) -> Any:
        doc = await self.db.bot_settings.find_one({"key": key})
        return doc.get("value", default) if doc else default

    async def set_setting(self, key: str, value: Any) -> None:
        await self.db.bot_settings.update_one(
            {"key": key},
            {"$set": {"key": key, "value": value, "updated_at": utc_now()}},
            upsert=True,
        )

    # --- Force Join ---
    async def add_force_join_channel(
        self,
        channel_id: int,
        title: str,
        invite_link: str,
        enabled: bool = True,
    ) -> Dict[str, Any]:
        now = utc_now()
        await self.db.force_join.update_one(
            {"channel_id": channel_id},
            {
                "$set": {
                    "title": title,
                    "invite_link": invite_link,
                    "enabled": enabled,
                    "updated_at": now,
                },
                "$setOnInsert": {"channel_id": channel_id, "verified_count": 0, "created_at": now},
            },
            upsert=True,
        )
        return await self.db.force_join.find_one({"channel_id": channel_id})

    async def remove_force_join_channel(self, channel_id: int) -> bool:
        res = await self.db.force_join.delete_one({"channel_id": channel_id})
        return res.deleted_count > 0

    async def list_force_join_channels(self, enabled_only: bool = True) -> List[Dict[str, Any]]:
        query = {"enabled": True} if enabled_only else {}
        return await self.db.force_join.find(query).to_list(length=50)

    async def increment_force_join_verified(self, channel_id: int) -> None:
        await self.db.force_join.update_one({"channel_id": channel_id}, {"$inc": {"verified_count": 1}})

    # --- Groups ---
    async def upsert_group(self, chat_id: int, title: str, enabled: bool = True) -> None:
        await self.db.groups.update_one(
            {"chat_id": chat_id},
            {
                "$set": {"title": title, "enabled": enabled, "updated_at": utc_now()},
                "$setOnInsert": {"chat_id": chat_id, "created_at": utc_now()},
            },
            upsert=True,
        )

    async def list_groups(self) -> List[Dict[str, Any]]:
        return await self.db.groups.find({}).to_list(length=500)

    # --- Indexing Jobs ---
    async def create_indexing_job(self, source_id: int, job_type: str = "bulk") -> Dict[str, Any]:
        doc = {
            "job_id": f"job_{uuid.uuid4().hex[:12]}",
            "source_id": source_id,
            "job_type": job_type,
            "status": "running",
            "processed": 0,
            "indexed": 0,
            "duplicates": 0,
            "errors": 0,
            "last_message_id": 0,
            "started_at": utc_now(),
            "finished_at": None,
        }
        await self.db.indexing_jobs.insert_one(doc)
        return doc

    async def update_indexing_job(self, job_id: str, fields: Dict[str, Any]) -> None:
        await self.db.indexing_jobs.update_one({"job_id": job_id}, {"$set": fields})

    async def get_resumable_bulk_job(self, source_id: int) -> Optional[Dict[str, Any]]:
        job = await self.db.indexing_jobs.find_one(
            {"source_id": source_id, "job_type": "bulk"}, sort=[("started_at", -1)]
        )
        if job and job.get("status") in ("running", "interrupted", "paused") and job.get("oldest_message_id", 0) > 0:
            return job
        return None

    async def mark_stale_running_jobs(self) -> int:
        res = await self.db.indexing_jobs.update_many({"status": "running"}, {"$set": {"status": "interrupted"}})
        return res.modified_count

    async def set_latest_bulk_status(self, source_id: int, status: str) -> None:
        """Mark the newest bulk job of a source (paused / stopped)."""
        await self.db.indexing_jobs.find_one_and_update(
            {"source_id": source_id, "job_type": "bulk"},
            {"$set": {"status": status}},
            sort=[("started_at", -1)],
        )
