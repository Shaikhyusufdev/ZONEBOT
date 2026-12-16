"""Source channel/group repository operations."""

from typing import Any, Dict, List, Optional
from motor.motor_asyncio import AsyncIOMotorDatabase

from utils.helpers import utc_now


class SourceRepository:
    def __init__(self, db: AsyncIOMotorDatabase):
        self.col = db.sources

    async def upsert_source(
        self,
        source_id: int,
        title: str,
        source_type: str = "channel",
        username: Optional[str] = None,
        description: Optional[str] = None,
        enabled: bool = True,
        added_by: Optional[int] = None,
    ) -> Dict[str, Any]:
        now = utc_now()
        await self.col.update_one(
            {"source_id": source_id},
            {
                "$set": {
                    "title": title,
                    "source_type": source_type,
                    "username": username,
                    "description": description,
                    "enabled": enabled,
                    "updated_at": now,
                },
                "$setOnInsert": {
                    "source_id": source_id,
                    "indexed_count": 0,
                    "last_synced_at": None,
                    "last_message_id": 0,
                    "added_by": added_by,
                    "created_at": now,
                },
            },
            upsert=True,
        )
        return await self.col.find_one({"source_id": source_id})

    async def get_source(self, source_id: int) -> Optional[Dict[str, Any]]:
        return await self.col.find_one({"source_id": source_id})

    async def list_sources(self, enabled_only: bool = False) -> List[Dict[str, Any]]:
        query = {"enabled": True} if enabled_only else {}
        return await self.col.find(query).sort("created_at", -1).to_list(length=500)

    async def set_enabled(self, source_id: int, enabled: bool) -> bool:
        res = await self.col.update_one(
            {"source_id": source_id},
            {"$set": {"enabled": enabled, "updated_at": utc_now()}},
        )
        return res.matched_count > 0

    async def update_sync_progress(
        self,
        source_id: int,
        last_message_id: int,
        increment_count: int = 0,
    ) -> None:
        await self.col.update_one(
            {"source_id": source_id},
            {
                "$set": {"last_synced_at": utc_now(), "last_message_id": last_message_id},
                "$inc": {"indexed_count": increment_count},
            },
        )

    async def remove_source(self, source_id: int) -> bool:
        res = await self.col.delete_one({"source_id": source_id})
        return res.deleted_count > 0

    async def get_summary(self) -> Dict[str, int]:
        total = await self.col.count_documents({})
        active = await self.col.count_documents({"enabled": True})
        return {
            "total_sources": total,
            "active_sources": active,
            "inactive_sources": total - active,
        }
