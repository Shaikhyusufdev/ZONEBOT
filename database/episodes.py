"""Episode repository operations."""

import uuid
from typing import Any, Dict, List, Optional
from motor.motor_asyncio import AsyncIOMotorDatabase

from utils.helpers import utc_now


class EpisodeRepository:
    def __init__(self, db: AsyncIOMotorDatabase):
        self.col = db.episodes

    async def upsert_episode(
        self,
        show_id: str,
        season_id: str,
        season_number: int,
        episode_number: int,
        episode_title: Optional[str] = None,
        release_date: Optional[str] = None,
        media_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        existing = await self.col.find_one(
            {"show_id": show_id, "season_number": season_number, "episode_number": episode_number}
        )
        now = utc_now()
        if existing:
            if media_id:
                await self.col.update_one(
                    {"episode_id": existing["episode_id"]},
                    {"$addToSet": {"media_versions": media_id}, "$set": {"updated_at": now}},
                )
            return await self.col.find_one({"episode_id": existing["episode_id"]})

        doc = {
            "episode_id": f"ep_{uuid.uuid4().hex[:12]}",
            "show_id": show_id,
            "season_id": season_id,
            "season_number": season_number,
            "episode_number": episode_number,
            "episode_title": episode_title or f"Episode {episode_number}",
            "release_date": release_date,
            "media_versions": [media_id] if media_id else [],
            "created_at": now,
            "updated_at": now,
        }
        await self.col.insert_one(doc)
        return doc

    async def get_episodes_for_season(self, show_id: str, season_number: int) -> List[Dict[str, Any]]:
        cursor = self.col.find({"show_id": show_id, "season_number": season_number}).sort("episode_number", 1)
        return await cursor.to_list(length=None)

    async def get_episode(
        self, show_id: str, season_number: int, episode_number: int
    ) -> Optional[Dict[str, Any]]:
        return await self.col.find_one(
            {"show_id": show_id, "season_number": season_number, "episode_number": episode_number}
        )

    async def count_episodes(self) -> int:
        return await self.col.count_documents({})
