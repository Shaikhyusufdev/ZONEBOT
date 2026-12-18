"""Authorized file delivery service with duplicate request protection."""

import re
from dataclasses import dataclass
from typing import Any, Optional
from aiogram import Bot

from database.media import MediaRepository
from database.statistics import StatisticsRepository
from database.users import UserRepository
from utils.helpers import escape_html, format_file_size
from utils.logger import get_logger

logger = get_logger(__name__)

_URL_RE = re.compile(r"(https?://\S+|t\.me/\S+|telegram\.me/\S+|www\.\S+)", re.IGNORECASE)
_MENTION_RE = re.compile(r"@\w+")
_JOIN_TAIL_RE = re.compile(r"\b(join|by|via|powered by|uploaded by)\b\s*[-:|]*\s*$", re.IGNORECASE)

FOOTER = (
    "\n✅ <i>Delivered via ZONENOXBOT (FREE ACCESS)</i>\n"
    'BY - <a href="https://t.me/+iIDgY8sP6i9hOTQ1">NOXHUB</a> '
    'JOIN - <a href="https://t.me/+JjP7cTIcq1ZmMDA1">CHAT GROUP</a>'
)


def clean_promo_text(text: str) -> str:
    """Remove links, @mentions and trailing 'join/by' leftovers from DB text."""
    text = _URL_RE.sub(" ", text or "")
    text = _MENTION_RE.sub(" ", text)
    text = re.sub(r"\s+", " ", text).strip(" -|:•")
    text = _JOIN_TAIL_RE.sub("", text).strip(" -|:•")
    return text


@dataclass
class DeliveryResult:
    success: bool
    message: str
    media_id: str


class DeliveryService:
    def __init__(
        self,
        media_repo: MediaRepository,
        users_repo: UserRepository,
        stats_repo: StatisticsRepository,
        redis_client: Optional[Any] = None,
    ):
        self.media_repo = media_repo
        self.users_repo = users_repo
        self.stats_repo = stats_repo
        self.redis = redis_client
        self._inflight: set[str] = set()

    async def _acquire_lock(self, user_id: int, media_id: str) -> bool:
        key = f"zonenox:deliver:{user_id}:{media_id}"
        if self.redis is not None:
            try:
                acquired = await self.redis.set(key, "1", ex=5, nx=True)
                return bool(acquired)
            except Exception:
                pass
        if key in self._inflight:
            return False
        self._inflight.add(key)
        return True

    async def _release_lock(self, user_id: int, media_id: str) -> None:
        key = f"zonenox:deliver:{user_id}:{media_id}"
        if self.redis is not None:
            try:
                await self.redis.delete(key)
            except Exception:
                pass
        self._inflight.discard(key)

    def build_caption(self, media: dict) -> str:
        title = escape_html(clean_promo_text(media.get("title", "")) or "Media")
        lines = [f"🎬 <b>{title}</b>"]
        if media.get("season_number") is not None:
            lines.append(f"📺 <b>Season:</b> {media['season_number']}")
        if media.get("episode_number") is not None:
            lines.append(f"🎞 <b>Episode:</b> {media['episode_number']}")
        if media.get("language"):
            lines.append(f"🌐 <b>Language:</b> {escape_html(media['language'])}")
        if media.get("quality"):
            lines.append(f"📺 <b>Quality:</b> {escape_html(media['quality'])}")
        if media.get("file_size"):
            lines.append(f"💾 <b>Size:</b> {format_file_size(media['file_size'])}")
            lines.append(FOOTER)
        return "\n".join(lines)

    async def _send_by_file_id(self, bot: Bot, chat_id: int, file_id: str, caption: str) -> None:
        """Send using the stored Bot API file_id (works for files the BOT itself received)."""
        try:
            await bot.send_document(chat_id=chat_id, document=file_id, caption=caption, parse_mode="HTML")
        except Exception:
            # Fallback to send_video if file_id is a video type
            await bot.send_video(chat_id=chat_id, video=file_id, caption=caption, parse_mode="HTML")

    async def _copy_from_sources(self, bot: Bot, chat_id: int, media: dict, caption: str) -> bool:
        """Copy the original message from a source channel.

        Needed for files indexed by the Pyrogram USER account: their file_id is
        bound to that account and cannot be used by the bot, but the bot can copy
        the message if it is a member/admin of the source chat.

        Index 0 of source_ids/source_message_ids is always the pair written
        together on insert. Later entries are only trusted when both lists have
        the same length (they are filled by independent $addToSet operations).
        """
        src_ids = media.get("source_ids") or []
        msg_ids = media.get("source_message_ids") or []
        if not src_ids or not msg_ids:
            return False

        pairs = [(src_ids[0], msg_ids[0])]
        if len(src_ids) == len(msg_ids):
            pairs += list(zip(src_ids[1:], msg_ids[1:]))

        last_exc: Optional[Exception] = None
        for src_chat, src_msg in pairs:
            try:
                await bot.copy_message(
                    chat_id=chat_id,
                    from_chat_id=src_chat,
                    message_id=src_msg,
                    caption=caption,
                    parse_mode="HTML",
                )
                return True
            except Exception as exc:
                last_exc = exc
                logger.warning(
                    "copy_message_failed",
                    media_id=media.get("media_id"),
                    source_id=src_chat,
                    source_message_id=src_msg,
                    error=str(exc),
                )
        if last_exc is not None:
            raise last_exc
        return False

    async def deliver_media(self, bot: Bot, chat_id: int, user_id: int, media_id: str) -> DeliveryResult:
        if not await self._acquire_lock(user_id, media_id):
            return DeliveryResult(
                success=False,
                message="⏳ Your file request is already being processed. Please wait a moment.",
                media_id=media_id,
            )

        try:
            media = await self.media_repo.get_by_id(media_id)
            if not media or media.get("availability_status") != "available":
                return DeliveryResult(
                    success=False,
                    message="❌ This media file is currently unavailable.",
                    media_id=media_id,
                )

            caption = self.build_caption(media)
            file_id = media.get("telegram_file_id")
            delivered = False

            copy_exc = None
            try:
                delivered = await self._copy_from_sources(bot, chat_id, media, caption)
            except Exception as exc:
                copy_exc = exc
                logger.warning("copy_failed_trying_file_id", media_id=media_id, error=str(exc))

            if not delivered and file_id:
                await self._send_by_file_id(bot, chat_id, file_id, caption)
                delivered = True

            if not delivered and copy_exc is not None:
                raise copy_exc

            if not delivered:
                return DeliveryResult(
                    success=False,
                    message="❌ No valid Telegram file reference found for this record.",
                    media_id=media_id,
                )

            await self.media_repo.increment_downloads(media_id)
            await self.users_repo.increment_downloads(user_id)
            await self.stats_repo.log_download(
                user_id=user_id,
                media_id=media_id,
                show_id=media.get("show_id"),
                season_number=media.get("season_number"),
                episode_number=media.get("episode_number"),
                status="delivered",
            )
            return DeliveryResult(success=True, message="✅ File delivered!", media_id=media_id)
        except Exception as exc:
            logger.error("file_delivery_failed", media_id=media_id, user_id=user_id, error=str(exc))
            await self.stats_repo.log_download(
                user_id=user_id,
                media_id=media_id,
                status="failed",
            )
            return DeliveryResult(
                success=False,
                message="❌ Failed to deliver file. Please verify the bot has access or try again later.",
                media_id=media_id,
            )
        finally:
            await self._release_lock(user_id, media_id)