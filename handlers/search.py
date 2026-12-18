"""Intelligent natural-language search handler with loading feedback and pagination."""

from dataclasses import asdict
from typing import Any, Dict, List, Optional
from aiogram import Bot, F, Router
from aiogram.enums import ChatAction, ChatType
from aiogram.types import CallbackQuery, Message

from config import get_settings
from database.shows import ShowRepository
from database.statistics import StatisticsRepository
from database.users import UserRepository
from keyboards.user import back_home_keyboard, force_join_keyboard, search_results_keyboard
from services.force_join import ForceJoinService
from services.search_engine import SearchEngine, SearchResponse
from utils.helpers import escape_html, format_file_size
from utils.pagination import paginate_sequence
from utils.session import SearchSession, SessionManager

router = Router(name="search")


def format_search_response(resp: SearchResponse, page: int, page_size: int) -> tuple[str, List[Dict[str, Any]], int, int, bool, bool]:
    raw_items = [asdict(i) for i in resp.items]
    paged = paginate_sequence(raw_items, page=page, page_size=page_size)
    query_display = escape_html(resp.parsed.raw_query.upper())

    if resp.mode == "empty" or not paged.items:
        text = (
            f"🔎 <b>Search Results: {query_display}</b>\n\n"
            "❌ <b>No matching files found.</b>\n"
            "Try checking your spelling or changing your filters."
        )
        return text, [], 1, 1, False, False

    lines = [
        f"🔎 <b>Search Results: {query_display}</b>",
        f"Found <b>{resp.total_count}</b> matching result(s). (Page {paged.page}/{paged.total_pages})\n",
    ]
    for item in paged.items:
        lines.append("━━━━━━━━━━━━━━")
        title = escape_html(item["title"])
        if item["item_type"] == "show":
            seasons = item.get("available_seasons") or []
            if seasons:
                lines.append(f"🎬 <b>{title.upper()}</b>")
                lines.append(f"📺 <b>Available Seasons:</b> {', '.join(f'S{s}' for s in seasons[:8])}")
            else:
                part_str = f" – {escape_html(item['part_label'].upper())}" if item.get("part_label") else ""
                yr_str = f" ({item['year']})" if item.get("year") else ""
                lines.append(f"🎬 <b>{title.upper()}{part_str}{yr_str}</b>")
            if item.get("episode_count"):
                lines.append(f"📁 <b>Indexed Files:</b> {item['episode_count']}")
            if item.get("available_qualities"):
                lines.append(f"📺 <b>Qualities:</b> {', '.join(item['available_qualities'][:4])}")
            if item.get("language"):
                lines.append(f"🌐 <b>Language:</b> {escape_html(item['language'])}")
        else:
            s_num = item.get("season_number")
            e_num = item.get("episode_number")
            header = f"🎬 <b>{title.upper()}"
            if s_num is not None:
                header += f" – SEASON {s_num}"
            if e_num is not None:
                header += f" – EPISODE {e_num}"
            header += "</b>"
            lines.append(header)
            meta_bits = []
            if item.get("language") and item["language"] != "Unknown":
                meta_bits.append(f"🌐 {escape_html(item['language'])}")
            if item.get("quality") and item["quality"] != "Unknown":
                meta_bits.append(f"📺 {escape_html(item['quality'])}")
            if item.get("file_size"):
                meta_bits.append(f"💾 {format_file_size(item['file_size'])}")
            if meta_bits:
                lines.append(" | ".join(meta_bits))

    return "\n".join(lines), paged.items, paged.page, paged.total_pages, paged.has_prev, paged.has_next


async def execute_search_and_reply(
    bot: Bot,
    chat_id: int,
    user_id: int,
    query: str,
    search_engine: SearchEngine,
    sessions: SessionManager,
    force_join: ForceJoinService,
    users_repo: UserRepository,
    stats_repo: StatisticsRepository,
    shows_repo: ShowRepository,
    reply_to_message: Optional[Message] = None,
    edit_message: Optional[Message] = None,
    page: int = 1,
) -> None:
    fj = await force_join.check_user_membership(bot, user_id)
    if not fj.passed:
        text = "🔒 <b>Access Locked</b>\n\nPlease join the required channel(s) below and click <b>Verify Membership</b>."
        kb = force_join_keyboard(fj.missing_channels, retry_callback="fj:verify")
        if edit_message:
            await edit_message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        elif reply_to_message:
            await reply_to_message.answer(text, reply_markup=kb, parse_mode="HTML")
        return

    settings = get_settings()
    loading_msg = None
    if not edit_message and settings.enable_loading_message:
        if settings.loading_sticker_id:
            try:
                loading_msg = await bot.send_sticker(chat_id=chat_id, sticker=settings.loading_sticker_id)
            except Exception:
                loading_msg = None
        if loading_msg is None:
            try:
                loading_msg = await bot.send_message(chat_id=chat_id, text="🔎 <i>Searching media library...</i>", parse_mode="HTML")
            except Exception:
                loading_msg = None

    session = await sessions.get(user_id)
    session.original_query = query
    session.result_page = page
    session.push_menu("search_results")

    resp = await search_engine.search(query, filters=session.filters)
    session.parsed_title = resp.parsed.title
    if resp.matched_show:
        session.selected_show_id = resp.matched_show.get("show_id")
        session.selected_show_title = resp.matched_show.get("canonical_title")
        await shows_repo.increment_search_count(resp.matched_show["show_id"])
    await sessions.save(session)

    await users_repo.increment_searches(user_id)
    await stats_repo.log_search(
        user_id=user_id,
        raw_query=query,
        normalized_query=resp.parsed.normalized_title,
        show_id=resp.matched_show["show_id"] if resp.matched_show else None,
        season_number=resp.effective_season,
        episode_number=resp.effective_episode,
        results_count=resp.total_count,
    )

    text, page_items, cur_page, total_pages, has_prev, has_next = format_search_response(
        resp, page=page, page_size=settings.search_results_page_size
    )
    kb = search_results_keyboard(page_items, cur_page, total_pages, has_prev, has_next)

    if loading_msg:
        try:
            await loading_msg.delete()
        except Exception:
            pass

    if edit_message:
        await edit_message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    elif reply_to_message:
        await reply_to_message.answer(text, reply_markup=kb, parse_mode="HTML")
    else:
        await bot.send_message(chat_id=chat_id, text=text, reply_markup=kb, parse_mode="HTML")


@router.message(F.chat.type == ChatType.PRIVATE, F.text, ~F.text.startswith("/"))
async def handle_private_search(
    message: Message,
    bot: Bot,
    search_engine: SearchEngine,
    sessions: SessionManager,
    force_join: ForceJoinService,
    users_repo: UserRepository,
    stats_repo: StatisticsRepository,
    shows_repo: ShowRepository,
) -> None:
    session = await sessions.get(message.from_user.id)
    if session.awaiting_input:
        # Let admin/super_admin input handler process this
        return

    query = message.text.strip()
    if not query:
        return

    # Fresh search resets show/season/episode/filters unless user explicitly applies filters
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
    )


@router.callback_query(F.data.startswith("search:page:"))
async def cb_search_page(
    callback: CallbackQuery,
    bot: Bot,
    search_engine: SearchEngine,
    sessions: SessionManager,
    force_join: ForceJoinService,
    users_repo: UserRepository,
    stats_repo: StatisticsRepository,
    shows_repo: ShowRepository,
) -> None:
    page = int(callback.data.split(":")[-1])
    session = await sessions.get(callback.from_user.id)
    query = session.original_query
    if not query:
        await callback.answer("Session expired. Please send a new search.", show_alert=True)
        return
    await execute_search_and_reply(
        bot=bot,
        chat_id=callback.message.chat.id,
        user_id=callback.from_user.id,
        query=query,
        search_engine=search_engine,
        sessions=sessions,
        force_join=force_join,
        users_repo=users_repo,
        stats_repo=stats_repo,
        shows_repo=shows_repo,
        edit_message=callback.message,
        page=page,
    )
    await callback.answer()


@router.callback_query(F.data == "fj:verify")
async def cb_verify_force_join(
    callback: CallbackQuery,
    bot: Bot,
    force_join: ForceJoinService,
    sessions: SessionManager,
    search_engine: SearchEngine,
    users_repo: UserRepository,
    stats_repo: StatisticsRepository,
    shows_repo: ShowRepository,
) -> None:
    fj = await force_join.check_user_membership(bot, callback.from_user.id)
    if not fj.passed:
        await callback.answer("❌ You haven't joined all required channels yet.", show_alert=True)
        return
    await callback.answer("✅ Membership verified!")
    session = await sessions.get(callback.from_user.id)
    if session.original_query:
        await execute_search_and_reply(
            bot=bot,
            chat_id=callback.message.chat.id,
            user_id=callback.from_user.id,
            query=session.original_query,
            search_engine=search_engine,
            sessions=sessions,
            force_join=force_join,
            users_repo=users_repo,
            stats_repo=stats_repo,
            shows_repo=shows_repo,
            edit_message=callback.message,
            page=session.result_page,
        )
    else:
        await callback.message.edit_text(
            "✅ <b>Verified!</b> You can now search any show, season, episode or movie.",
            reply_markup=back_home_keyboard(),
            parse_mode="HTML",
        )
