"""Rate-limited broadcast service for users and groups."""

import asyncio
from dataclasses import dataclass
from typing import List
from aiogram import Bot

from database.statistics import StatisticsRepository
from database.users import UserRepository
from utils.helpers import utc_now


@dataclass
class BroadcastStats:
    total: int
    sent: int
    failed: int


class BroadcastService:
    def __init__(self, users_repo: UserRepository, stats_repo: StatisticsRepository):
        self.users_repo = users_repo
        self.stats_repo = stats_repo

    async def broadcast_text(self, bot: Bot, text: str, include_groups: bool = False) -> BroadcastStats:
        user_ids: List[int] = await self.users_repo.get_all_active_user_ids()
        targets = list(user_ids)
        if include_groups:
            groups = await self.stats_repo.list_groups()
            targets.extend([g["chat_id"] for g in groups if g.get("enabled", True)])

        sent = 0
        failed = 0
        for chat_id in targets:
            try:
                await bot.send_message(chat_id=chat_id, text=text, parse_mode="HTML")
                sent += 1
            except Exception:
                failed += 1
            await asyncio.sleep(0.04)  # Respect Telegram ~25-30 msg/sec limit

        await self.stats_repo.db.broadcasts.insert_one(
            {
                "text": text,
                "total": len(targets),
                "sent": sent,
                "failed": failed,
                "created_at": utc_now(),
            }
        )
        return BroadcastStats(total=len(targets), sent=sent, failed=failed)
