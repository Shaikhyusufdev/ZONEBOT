"""Authorized source channel & group management service."""

from typing import Any, Dict, List, Optional
from aiogram import Bot

from database.sources import SourceRepository
from utils.logger import get_logger

logger = get_logger(__name__)


class SourceManager:
    def __init__(self, sources_repo: SourceRepository):
        self.sources_repo = sources_repo

    async def verify_and_add_source(
        self,
        bot: Bot,
        chat_identifier: str | int,
        source_type: str = "channel",
        display_name: Optional[str] = None,
        description: Optional[str] = None,
        enabled: bool = True,
        added_by: Optional[int] = None,
    ) -> tuple[bool, str, Optional[Dict[str, Any]]]:
        """Verify bot access to a Telegram channel/group and register it as a source."""
        try:
            chat = await bot.get_chat(chat_identifier)
            source_doc = await self.sources_repo.upsert_source(
                source_id=chat.id,
                title=display_name or chat.title or str(chat.id),
                source_type=source_type or str(chat.type),
                username=chat.username,
                description=description,
                enabled=enabled,
                added_by=added_by,
            )
            return True, f"✅ Source <b>{source_doc['title']}</b> ({chat.id}) added successfully.", source_doc
        except Exception as exc:
            logger.warning("source_verification_failed", target=str(chat_identifier), error=str(exc))
            return (
                False,
                f"❌ Could not access <code>{chat_identifier}</code>. Ensure the bot is added as an authorized member/admin.",
                None,
            )

    async def list_sources(self, enabled_only: bool = False) -> List[Dict[str, Any]]:
        return await self.sources_repo.list_sources(enabled_only=enabled_only)

    async def get_summary(self) -> Dict[str, int]:
        return await self.sources_repo.get_summary()
