"""Group mention search and inline mode handler."""

import re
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
    settings = get_settings()
    bot_username = settings.bot_username.lstrip("@").lower()
    text = (message.text or "").strip()

    # Register group
    await stats_repo.upsert_group(message.chat.id, message.chat.title or str(message.chat.id))

    pattern = rf"^@{re.escape(bot_username)}\s+(.+)$"
    match = re.match(pattern, text, flags=re.IGNORECASE)
    if not match:
        return

    query = match.group(1).strip()
    if not query:
        return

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
