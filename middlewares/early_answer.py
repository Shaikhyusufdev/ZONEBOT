"""Answer every button tap IMMEDIATELY so the loading spinner stops at once.

Before: handlers answered the callback at the END (after database work), so the button
kept spinning and users tapped again (2-4 taps). Now the answer is sent first, in the
background. A later `callback.answer(...)` inside a handler is turned into a harmless
no-op, except alerts (show_alert=True) which are sent as a normal message instead.
"""

import asyncio
from typing import Any, Awaitable, Callable, Dict

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, TelegramObject

from utils.logger import get_logger

logger = get_logger(__name__)


class EarlyAnswerMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        if not isinstance(event, CallbackQuery):
            return await handler(event, data)

        original_answer = event.answer

        async def _early() -> None:
            try:
                await original_answer()
            except Exception as exc:  # query too old etc. - never break the handler
                logger.debug("early_answer_failed", error=str(exc))

        asyncio.create_task(_early())

        async def _late_answer(text: str | None = None, show_alert: bool | None = None, **_: Any) -> bool:
            if text and show_alert and event.message is not None:
                try:
                    await event.message.answer(text)
                except Exception:
                    pass
            return True

        object.__setattr__(event, "answer", _late_answer)
        return await handler(event, data)
