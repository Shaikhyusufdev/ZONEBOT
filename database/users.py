"""User and admin repository operations."""

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from motor.motor_asyncio import AsyncIOMotorDatabase

from utils.helpers import utc_now


class UserRepository:
    def __init__(self, db: AsyncIOMotorDatabase):
        self.col = db.users
        self.admins_col = db.admins

    async def upsert_user(
        self,
        user_id: int,
        username: Optional[str] = None,
        first_name: Optional[str] = None,
        last_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        now = utc_now()
        update = {
            "$set": {
                "username": username,
                "first_name": first_name,
                "last_name": last_name,
                "last_active_at": now,
            },
            "$setOnInsert": {
                "user_id": user_id,
                "joined_at": now,
                "is_banned": False,
                "ban_reason": None,
                "total_searches": 0,
                "total_downloads": 0,
            },
        }
        await self.col.update_one({"user_id": user_id}, update, upsert=True)
        return await self.col.find_one({"user_id": user_id})

    async def get_user(self, user_id: int) -> Optional[Dict[str, Any]]:
        return await self.col.find_one({"user_id": user_id})

    async def increment_searches(self, user_id: int) -> None:
        await self.col.update_one({"user_id": user_id}, {"$inc": {"total_searches": 1}})

    async def increment_downloads(self, user_id: int) -> None:
        await self.col.update_one({"user_id": user_id}, {"$inc": {"total_downloads": 1}})

    async def set_ban(self, user_id: int, banned: bool, reason: Optional[str] = None) -> bool:
        res = await self.col.update_one(
            {"user_id": user_id},
            {"$set": {"is_banned": banned, "ban_reason": reason if banned else None}},
        )
        return res.matched_count > 0

    async def list_users(self, skip: int = 0, limit: int = 20, banned_only: bool = False) -> List[Dict[str, Any]]:
        query = {"is_banned": True} if banned_only else {}
        cursor = self.col.find(query).sort("joined_at", -1).skip(skip).limit(limit)
        return await cursor.to_list(length=limit)

    async def get_all_active_user_ids(self) -> List[int]:
        cursor = self.col.find({"is_banned": False}, {"user_id": 1})
        docs = await cursor.to_list(length=None)
        return [d["user_id"] for d in docs]

    async def count_stats(self) -> Dict[str, int]:
        now = utc_now()
        today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        active_cutoff = now - timedelta(days=7)
        total = await self.col.count_documents({})
        banned = await self.col.count_documents({"is_banned": True})
        new_today = await self.col.count_documents({"joined_at": {"$gte": today_start}})
        active = await self.col.count_documents({"is_banned": False, "last_active_at": {"$gte": active_cutoff}})
        return {
            "total_users": total,
            "active_users": active,
            "new_today": new_today,
            "banned_users": banned,
        }

    # --- Admin management ---
    async def get_admin(self, user_id: int) -> Optional[Dict[str, Any]]:
        return await self.admins_col.find_one({"user_id": user_id})

    async def upsert_admin(
        self,
        user_id: int,
        permissions: List[str],
        added_by: int,
        status: str = "active",
    ) -> Dict[str, Any]:
        now = utc_now()
        await self.admins_col.update_one(
            {"user_id": user_id},
            {
                "$set": {
                    "permissions": sorted(set(permissions)),
                    "status": status,
                    "updated_at": now,
                },
                "$setOnInsert": {
                    "user_id": user_id,
                    "added_by": added_by,
                    "created_at": now,
                },
            },
            upsert=True,
        )
        return await self.admins_col.find_one({"user_id": user_id})

    async def remove_admin(self, user_id: int) -> bool:
        res = await self.admins_col.delete_one({"user_id": user_id})
        return res.deleted_count > 0

    async def list_admins(self) -> List[Dict[str, Any]]:
        return await self.admins_col.find({}).sort("created_at", -1).to_list(length=200)
