"""Role-based access control and granular admin permission enforcement."""

from typing import List
from config import get_settings
from database.users import UserRepository

ALL_PERMISSIONS: List[str] = [
    "manage_users",
    "ban_users",
    "manage_media",
    "manage_sources",
    "manage_indexing",
    "manage_force_join",
    "broadcast",
    "view_statistics",
    "manage_trending",
    "manage_groups",
    "view_activity_logs",
]


class PermissionService:
    def __init__(self, users_repo: UserRepository):
        self.users_repo = users_repo

    def is_super_admin(self, user_id: int) -> bool:
        settings = get_settings()
        return user_id in settings.super_admin_ids

    async def is_admin(self, user_id: int) -> bool:
        if self.is_super_admin(user_id):
            return True
        admin = await self.users_repo.get_admin(user_id)
        return bool(admin and admin.get("status") == "active")

    async def has_permission(self, user_id: int, permission: str) -> bool:
        if self.is_super_admin(user_id):
            return True
        admin = await self.users_repo.get_admin(user_id)
        if not admin or admin.get("status") != "active":
            return False
        return permission in admin.get("permissions", [])

    async def get_permissions(self, user_id: int) -> List[str]:
        if self.is_super_admin(user_id):
            return list(ALL_PERMISSIONS)
        admin = await self.users_repo.get_admin(user_id)
        if not admin or admin.get("status") != "active":
            return []
        return list(admin.get("permissions", []))
