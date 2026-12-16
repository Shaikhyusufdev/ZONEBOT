"""User registration, ban enforcement, and maintenance mode middleware."""

from typing import Any, Awaitable, Callable, Dict
from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

from config import get_settings
from database.statistics import StatisticsRepository
from database.users import UserRepository


class AuthMiddleware(BaseMiddleware):
    def __init__(self, users_repo: UserRepository, stats_repo: StatisticsRepository):
        self.users_repo = users_repo
        self.stats_repo = stats_repo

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
        db_user = await self.users_repo.upsert_user(
            user_id=user.id,
            username=user.username,
            first_name=user.first_name,
            last_name=user.last_name,
        )
        data["db_user"] = db_user
        data["is_super_admin"] = is_super

        if db_user.get("is_banned") and not is_super:
            msg = "🚫 Your account has been suspended from using ZONENOXBOT."
            if isinstance(event, Message):
                await event.answer(msg)
            elif isinstance(event, CallbackQuery):
                await event.answer(msg, show_alert=True)
            return None

        maintenance = await self.stats_repo.get_setting("maintenance_mode", False)
        if maintenance and not is_super:
            msg = "🛠️ ZONENOXBOT is currently under maintenance. Please try again shortly."
            if isinstance(event, Message):
                await event.answer(msg)
            elif isinstance(event, CallbackQuery):
                await event.answer(msg, show_alert=True)
            return None

        return await handler(event, data)
