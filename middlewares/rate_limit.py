"""Redis-backed anti-spam rate limiter middleware."""

import time
from typing import Any, Awaitable, Callable, Dict, Optional
from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

from config import get_settings


class RateLimitMiddleware(BaseMiddleware):
    def __init__(self, redis_client: Optional[Any] = None):
        self.redis = redis_client
        self._memory: Dict[int, list[float]] = {}

    async def _is_limited(self, user_id: int) -> bool:
        settings = get_settings()
        limit = settings.rate_limit_requests
        window = settings.rate_limit_window_seconds

        if self.redis is not None:
            try:
                key = f"zonenox:rl:{user_id}"
                count = await self.redis.incr(key)
                if count == 1:
                    await self.redis.expire(key, window)
                return count > limit
            except Exception:
                pass

        now = time.time()
        hits = [t for t in self._memory.get(user_id, []) if now - t < window]
        hits.append(now)
        self._memory[user_id] = hits
        return len(hits) > limit

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        if user and not data.get("is_super_admin", False):
            if await self._is_limited(user.id):
                if isinstance(event, Message):
                    await event.answer("⏳ Too many requests. Please slow down a little.")
                elif isinstance(event, CallbackQuery):
                    await event.answer("⏳ Slow down! Please wait a moment.", show_alert=False)
                return None
        return await handler(event, data)
