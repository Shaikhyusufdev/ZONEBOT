"""Request and callback logging middleware."""

from typing import Any, Awaitable, Callable, Dict
from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

from utils.logger import get_logger

logger = get_logger(__name__)


class LoggingMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        uid = user.id if user else None
        if isinstance(event, Message) and event.text:
            logger.info("incoming_message", user_id=uid, chat_type=event.chat.type, text=event.text[:80])
        elif isinstance(event, CallbackQuery) and event.data:
            logger.info("incoming_callback", user_id=uid, data=event.data[:80])
        return await handler(event, data)
