"""Season repository operations."""

import uuid
from typing import Any, Dict, List, Optional
from motor.motor_asyncio import AsyncIOMotorDatabase

from utils.helpers import utc_now


class SeasonRepository:
    def __init__(self, db: AsyncIOMotorDatabase):
        self.col = db.seasons

    async def upsert_season(
        self,
        show_id: str,
        season_number: int,
        season_title: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        existing = await self.col.find_one({"show_id": show_id, "season_number": season_number})
        now = utc_now()
        if existing:
            return existing
        doc = {
            "season_id": f"season_{uuid.uuid4().hex[:12]}",
            "show_id": show_id,
            "season_number": season_number,
            "season_title": season_title or f"Season {season_number}",
            "available_episodes": [],
            "metadata": metadata or {},
            "created_at": now,
            "updated_at": now,
        }
        await self.col.insert_one(doc)
        return doc

    async def add_episode_to_season(self, show_id: str, season_number: int, episode_number: int) -> None:
        await self.col.update_one(
            {"show_id": show_id, "season_number": season_number},
            {"$addToSet": {"available_episodes": episode_number}, "$set": {"updated_at": utc_now()}},
        )

    async def get_seasons_for_show(self, show_id: str) -> List[Dict[str, Any]]:
        cursor = self.col.find({"show_id": show_id}).sort("season_number", 1)
        return await cursor.to_list(length=None)

    async def get_season(self, show_id: str, season_number: int) -> Optional[Dict[str, Any]]:
        return await self.col.find_one({"show_id": show_id, "season_number": season_number})

    async def count_seasons(self) -> int:
        return await self.col.count_documents({})
