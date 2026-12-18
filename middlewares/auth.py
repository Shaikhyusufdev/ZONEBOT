"""User registration, ban enforcement, and maintenance mode middleware.

Speed: this runs before EVERY update (every button tap). It used to do two
MongoDB calls each time (upsert user + read maintenance flag). Now the user
record is cached in memory for 60 s and the maintenance flag for 20 s, so a
user tapping buttons costs zero database calls here.
A ban/unban or maintenance change takes effect within that time (or at once if
something calls AuthMiddleware.invalidate(user_id)).
"""

import time
from typing import Any, Awaitable, Callable, Dict, Tuple
from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

from config import get_settings
from database.statistics import StatisticsRepository
from database.users import UserRepository

_USER_TTL = 60.0
_MAINT_TTL = 20.0
_MAX_CACHE = 20000


class AuthMiddleware(BaseMiddleware):
    def __init__(self, users_repo: UserRepository, stats_repo: StatisticsRepository):
        self.users_repo = users_repo
        self.stats_repo = stats_repo
        self._users: Dict[int, Tuple[float, Dict[str, Any]]] = {}
        self._maint_value = False
        self._maint_until = 0.0

    def invalidate(self, user_id: int) -> None:
        self._users.pop(user_id, None)

    async def _get_user(self, user: Any) -> Dict[str, Any]:
        now = time.monotonic()
        hit = self._users.get(user.id)
        if hit is not None and hit[0] > now:
            return hit[1]
        db_user = await self.users_repo.upsert_user(
            user_id=user.id,
            username=user.username,
            first_name=user.first_name,
            last_name=user.last_name,
        )
        if len(self._users) > _MAX_CACHE:
            self._users.clear()
        self._users[user.id] = (now + _USER_TTL, db_user)
        return db_user

    async def _maintenance(self) -> bool:
        now = time.monotonic()
        if self._maint_until <= now:
            self._maint_value = bool(await self.stats_repo.get_setting("maintenance_mode", False))
            self._maint_until = now + _MAINT_TTL
        return self._maint_value

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        if user is None:
            return await handler(event, data)

        settings = get_settings()
        is_super = user.id in settings.super_admin_ids
        db_user = await self._get_user(user)
        data["db_user"] = db_user
        data["is_super_admin"] = is_super

        if db_user.get("is_banned") and not is_super:
            msg = "🚫 Your account has been suspended from using ZONENOXBOT."
            if isinstance(event, Message):
                await event.answer(msg)
            elif isinstance(event, CallbackQuery):
                await event.answer(msg, show_alert=True)
            return None

        if not is_super and await self._maintenance():
            msg = "🛠️ ZONENOXBOT is currently under maintenance. Please try again shortly."
            if isinstance(event, Message):
                await event.answer(msg)
            elif isinstance(event, CallbackQuery):
                await event.answer(msg, show_alert=True)
            return None

        return await handler(event, data)
