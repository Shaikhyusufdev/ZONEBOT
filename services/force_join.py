"""Mandatory channel/group force-join verification service."""

from dataclasses import dataclass
from typing import Any, Dict, List
from aiogram import Bot
from aiogram.enums import ChatMemberStatus

from database.statistics import StatisticsRepository
from utils.logger import get_logger

logger = get_logger(__name__)

_ALLOWED_STATUSES = {
    ChatMemberStatus.MEMBER,
    ChatMemberStatus.ADMINISTRATOR,
    ChatMemberStatus.CREATOR,
}


@dataclass
class ForceJoinResult:
    passed: bool
    missing_channels: List[Dict[str, Any]]


class ForceJoinService:
    def __init__(self, stats_repo: StatisticsRepository):
        self.stats_repo = stats_repo

    async def check_user_membership(self, bot: Bot, user_id: int) -> ForceJoinResult:
        fj_enabled = await self.stats_repo.get_setting("force_join_enabled", True)
        if not fj_enabled:
            return ForceJoinResult(passed=True, missing_channels=[])

        channels = await self.stats_repo.list_force_join_channels(enabled_only=True)
        if not channels:
            return ForceJoinResult(passed=True, missing_channels=[])

        missing: List[Dict[str, Any]] = []
        for ch in channels:
            channel_id = ch["channel_id"]
            try:
                member = await bot.get_chat_member(chat_id=channel_id, user_id=user_id)
                if member.status not in _ALLOWED_STATUSES:
                    missing.append(ch)
                else:
                    await self.stats_repo.increment_force_join_verified(channel_id)
            except Exception as exc:
                logger.warning("force_join_check_failed", channel_id=channel_id, user_id=user_id, error=str(exc))
                missing.append(ch)

        return ForceJoinResult(passed=len(missing) == 0, missing_channels=missing)
