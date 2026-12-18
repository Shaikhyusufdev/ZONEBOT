"""Anti-spam rate limiter middleware (in-memory).

Speed: it used to call Redis (INCR + EXPIRE) on every update, i.e. one or two
cross-region round trips before any handler ran. The bot runs as a single
instance, so an in-memory sliding window is enough and costs nothing.
The redis_client argument is still accepted so bot.py does not need changes.
"""

import time
from typing import Any, Awaitable, Callable, Dict, List, Optional
from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

from config import get_settings

_MAX_USERS = 20000


class RateLimitMiddleware(BaseMiddleware):
    def __init__(self, redis_client: Optional[Any] = None):
        self.redis = redis_client  # unused on purpose (see module docstring)
        self._memory: Dict[int, List[float]] = {}

    def _is_limited(self, user_id: int) -> bool:
        settings = get_settings()
        limit = settings.rate_limit_requests
        window = settings.rate_limit_window_seconds

        now = time.monotonic()
        hits = [t for t in self._memory.get(user_id, []) if now - t < window]
        hits.append(now)
        self._memory[user_id] = hits

        if len(self._memory) > _MAX_USERS:
            for uid in [u for u, h in self._memory.items() if not h or now - h[-1] >= window]:
                self._memory.pop(uid, None)
        return len(hits) > limit

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        if user and not data.get("is_super_admin", False):
            if self._is_limited(user.id):
                if isinstance(event, Message):
                    await event.answer("⏳ Too many requests. Please slow down a little.")
                elif isinstance(event, CallbackQuery):
                    await event.answer("⏳ Slow down! Please wait a moment.", show_alert=False)
                return None
        return await handler(event, data)
