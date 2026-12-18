"""Group name/mention search and inline mode handler.

In groups the bot reacts when a message STARTS with one of its names
(noxbot, zonebot, zonenox, bot, zone, nox, or its @username) followed by the
search text, e.g. "nox pushpa 2" or "@Zonenoxbot kgf".

- "@username query"  -> always replies (even "no result").
- plain-name trigger -> stays silent if nothing is found, so normal group
  chatter such as "bot kya hai" does not get a "No matching files" reply.
"""

import re
import time
from typing import Dict, Optional

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.types import (
    InlineQuery,
    InlineQueryResultArticle,
    InputTextMessageContent,
    Message,
)

from config import get_settings
from database.shows import ShowRepository
from database.statistics import StatisticsRepository
from database.users import UserRepository
from handlers.search import execute_search_and_reply
from services.force_join import ForceJoinService
from services.search_engine import SearchEngine
from utils.helpers import escape_html, format_file_size
from utils.session import SessionManager

router = Router(name="group_search")

# Edit this list to add/remove trigger names (lowercase).
_EXTRA_NAMES = ("zonenoxbot", "noxbot", "zonebot", "zonenox", "bot", "zone", "nox")
_MIN_QUERY_LEN = 2
_MAX_QUERY_LEN = 100  # longer messages are chat, not a title search
_GROUP_REG_TTL = 3600.0  # upsert the group at most once per hour

_group_seen: Dict[int, float] = {}
_pattern: Optional["re.Pattern[str]"] = None


def _build_pattern(bot_username: str) -> "re.Pattern[str]":
    names = set(_EXTRA_NAMES)
    if bot_username:
        names.add(bot_username)
    alts = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    return re.compile(rf"^@?(?:{alts})[\s,:;!\-–—]+(.+)$", re.IGNORECASE | re.DOTALL)


def _get_pattern() -> "re.Pattern[str]":
    global _pattern
    if _pattern is None:
        _pattern = _build_pattern(get_settings().bot_username.lstrip("@").lower())
    return _pattern


@router.message(F.chat.type.in_({ChatType.GROUP, ChatType.SUPERGROUP}), F.text)
async def handle_group_mention_search(
    message: Message,
    bot: Bot,
    search_engine: SearchEngine,
    sessions: SessionManager,
    force_join: ForceJoinService,
    users_repo: UserRepository,
    stats_repo: StatisticsRepository,
    shows_repo: ShowRepository,
) -> None:
    if message.from_user is None or message.from_user.is_bot:
        return

    # Register group (throttled: one DB write per group per hour, not per message)
    now = time.monotonic()
    if _group_seen.get(message.chat.id, 0.0) <= now:
        _group_seen[message.chat.id] = now + _GROUP_REG_TTL
        try:
            await stats_repo.upsert_group(message.chat.id, message.chat.title or str(message.chat.id))
        except Exception:
            pass

    text = (message.text or "").strip()
    match = _get_pattern().match(text)
    if not match:
        return

    query = " ".join(match.group(1).split())
    if len(query) < _MIN_QUERY_LEN or len(query) > _MAX_QUERY_LEN:
        return

    quiet = not text.startswith("@")

    # Fresh search: reset filters left over from an earlier search
    session = await sessions.get(message.from_user.id)
    session.filters = {}
    session.selected_season = None
    session.selected_episode = None
    await sessions.save(session)

    await execute_search_and_reply(
        bot=bot,
        chat_id=message.chat.id,
        user_id=message.from_user.id,
        query=query,
        search_engine=search_engine,
        sessions=sessions,
        force_join=force_join,
        users_repo=users_repo,
        stats_repo=stats_repo,
        shows_repo=shows_repo,
        reply_to_message=message,
        page=1,
        quiet=quiet,
    )


@router.inline_query()
async def handle_inline_search(inline_query: InlineQuery, search_engine: SearchEngine) -> None:
    query = (inline_query.query or "").strip()
    if len(query) < 2:
        await inline_query.answer([], cache_time=5, is_personal=True)
        return

    resp = await search_engine.search(query)
    results = []
    for idx, item in enumerate(resp.items[:20]):
        title = item.title
        desc_parts = []
        if item.season_number is not None:
            desc_parts.append(f"Season {item.season_number}")
        if item.episode_number is not None:
            desc_parts.append(f"Episode {item.episode_number}")
        if item.quality and item.quality != "Unknown":
            desc_parts.append(item.quality)
        if item.language and item.language != "Unknown":
            desc_parts.append(item.language)
        if item.file_size:
            desc_parts.append(format_file_size(item.file_size))
        if item.available_seasons:
            desc_parts.append(f"{len(item.available_seasons)} Seasons")

        desc = " • ".join(desc_parts) or "ZONENOXBOT Media"
        msg_text = (
            f"🎬 <b>{escape_html(title)}</b>\n"
            f"📋 {escape_html(desc)}\n\n"
            f"Search <code>{escape_html(query)}</code> in @{get_settings().bot_username} to download!"
        )
        results.append(
            InlineQueryResultArticle(
                id=f"zn_{idx}_{item.media_id or item.show_id or idx}",
                title=title,
                description=desc,
                input_message_content=InputTextMessageContent(message_text=msg_text, parse_mode="HTML"),
            )
        )

    await inline_query.answer(results, cache_time=30, is_personal=True)
