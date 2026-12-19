"""Intelligent natural-language search handler with loading feedback and pagination."""

import asyncio
import time
from dataclasses import asdict
from typing import Any, Dict, List, Optional, Set
from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, Message

from config import get_settings
from database.shows import ShowRepository
from database.statistics import StatisticsRepository
from database.users import UserRepository
from keyboards import filter_panel as fp
from keyboards.user import back_home_keyboard, force_join_keyboard, search_results_keyboard
from services.force_join import ForceJoinService
from services.search_engine import SearchEngine, SearchResponse
from utils.helpers import escape_html, format_file_size
from utils.logger import get_logger
from utils.pagination import paginate_sequence
from utils.session import SearchSession, SessionManager

router = Router(name="search")
logger = get_logger("search")

# Users who already passed force-join are not re-checked (Telegram API call)
# on every search for this many seconds.
_FJ_TTL = 300.0
_fj_ok_until: Dict[int, float] = {}

_bg_tasks: Set[asyncio.Task] = set()


def _bg(coro: Any) -> None:
    """Run a coroutine in the background; never let it raise into the handler."""

    async def _safe() -> None:
        try:
            await coro
        except Exception as exc:
            logger.warning("search_background_task_failed", error=str(exc))

    task = asyncio.create_task(_safe())
    _bg_tasks.add(task)
    task.add_done_callback(_bg_tasks.discard)


def _mark_fj_ok(user_id: int) -> None:
    now = time.monotonic()
    if len(_fj_ok_until) > 20000:
        for uid in [u for u, t in _fj_ok_until.items() if t <= now]:
            _fj_ok_until.pop(uid, None)
    _fj_ok_until[user_id] = now + _FJ_TTL


async def _send_loading(bot: Bot, chat_id: int, sticker_id: str) -> Optional[Message]:
    if sticker_id:
        try:
            return await bot.send_sticker(chat_id=chat_id, sticker=sticker_id)
        except Exception as exc:
            logger.warning("loading_sticker_failed", error=str(exc))
    try:
        return await bot.send_message(
            chat_id=chat_id, text="🔎 <i>Searching media library...</i>", parse_mode="HTML"
        )
    except Exception:
        return None


async def _delete_loading(task: "asyncio.Task[Optional[Message]]") -> None:
    try:
        msg = await task
        if msg:
            await msg.delete()
    except Exception:
        pass


async def _bookkeeping(
    users_repo: UserRepository,
    stats_repo: StatisticsRepository,
    shows_repo: ShowRepository,
    user_id: int,
    query: str,
    resp: SearchResponse,
) -> None:
    jobs = [
        users_repo.increment_searches(user_id),
        stats_repo.log_search(
            user_id=user_id,
            raw_query=query,
            normalized_query=resp.parsed.normalized_title,
            show_id=resp.matched_show["show_id"] if resp.matched_show else None,
            season_number=resp.effective_season,
            episode_number=resp.effective_episode,
            results_count=resp.total_count,
        ),
    ]
    if resp.matched_show:
        jobs.append(shows_repo.increment_search_count(resp.matched_show["show_id"]))
    await asyncio.gather(*jobs, return_exceptions=True)


def _compress_numbers(nums: List[int]) -> str:
    """[1,2,3,4,7,9,10] -> '1-4, 7, 9-10'"""
    nums = sorted(set(nums))
    if not nums:
        return ""
    ranges: List[str] = []
    start = prev = nums[0]
    for n in nums[1:]:
        if n == prev + 1:
            prev = n
            continue
        ranges.append(f"{start}-{prev}" if start != prev else f"{start}")
        start = prev = n
    ranges.append(f"{start}-{prev}" if start != prev else f"{start}")
    return ", ".join(ranges)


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
    for idx, item in enumerate(paged.items, start=paged.start_index + 1):
        lines.append("━━━━━━━━━━━━━━")
        title = escape_html(item["title"])
        new_tag = " 🆕" if item.get("is_new") else ""
        if item["item_type"] == "show":
            seasons = item.get("available_seasons") or []
            if seasons:
                lines.append(f"<b>{idx}.</b> 🎬 <b>{title.upper()}</b>{new_tag}")
                lines.append(f"📺 <b>Available Seasons:</b> {', '.join(f'S{s}' for s in seasons[:8])}")
                if item.get("episode_numbers"):
                    eps = item["episode_numbers"]
                    lines.append(f"🎞 <b>Episodes:</b> {_compress_numbers(eps)} ({len(eps)})")
                if item.get("pack_seasons"):
                    lines.append(
                        "📦 <b>Complete Season:</b> " + ", ".join(f"S{x}" for x in item["pack_seasons"][:8])
                    )
            else:
                part_str = f" – {escape_html(item['part_label'].upper())}" if item.get("part_label") else ""
                yr_str = f" ({item['year']})" if item.get("year") else ""
                lines.append(f"<b>{idx}.</b> 🎬 <b>{title.upper()}{part_str}{yr_str}</b>{new_tag}")
            if item.get("episode_count"):
                lines.append(f"📁 <b>Indexed Files:</b> {item['episode_count']}")
            if item.get("available_qualities"):
                lines.append(f"📺 <b>Qualities:</b> {', '.join(item['available_qualities'][:4])}")
            if item.get("language"):
                lines.append(f"🌐 <b>Language:</b> {escape_html(item['language'])}")
        else:
            s_num = item.get("season_number")
            e_num = item.get("episode_number")
            header = f"<b>{idx}.</b> 🎬 <b>{title.upper()}"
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
    quiet: bool = False,
    with_filter_panel: bool = False,
    panel_category: Optional[str] = None,
    panel_page: int = 1,
) -> None:
    """quiet=True: no loading message, and no reply at all when nothing is found
    (used for plain-name triggers in groups).
    with_filter_panel=True: filter rows are attached below the results. They also
    stay attached automatically when the edited message already had them."""
    if _fj_ok_until.get(user_id, 0.0) <= time.monotonic():
        fj = await force_join.check_user_membership(bot, user_id)
        if not fj.passed:
            text = "🔒 <b>Access Locked</b>\n\nPlease join the required channel(s) below and click <b>Verify Membership</b>."
            kb = force_join_keyboard(fj.missing_channels, retry_callback="fj:verify")
            if edit_message:
                await edit_message.edit_text(text, reply_markup=kb, parse_mode="HTML")
            elif reply_to_message:
                await reply_to_message.answer(text, reply_markup=kb, parse_mode="HTML")
            return
        _mark_fj_ok(user_id)

    settings = get_settings()

    # Loading sticker/text is sent while the search runs, not before it.
    loading_task: Optional["asyncio.Task[Optional[Message]]"] = None
    if not edit_message and not quiet and settings.enable_loading_message:
        loading_task = asyncio.create_task(_send_loading(bot, chat_id, settings.loading_sticker_id))

    try:
        session = await sessions.get(user_id)
        session.original_query = query
        session.result_page = page
        session.push_menu("search_results")

        resp = await search_engine.search(query, filters=session.filters)
    except Exception:
        if loading_task:
            _bg(_delete_loading(loading_task))
        raise

    if quiet and (resp.mode == "empty" or resp.total_count == 0):
        return

    session.parsed_title = resp.parsed.title
    if resp.matched_show:
        session.selected_show_id = resp.matched_show.get("show_id")
        session.selected_show_title = resp.matched_show.get("canonical_title")
    else:
        # No show matched: don't keep the show of an older search selected.
        session.selected_show_id = None
        session.selected_show_title = None
    await sessions.save(session)

    text, page_items, cur_page, total_pages, has_prev, has_next = format_search_response(
        resp, page=page, page_size=settings.search_results_page_size
    )
    kb = search_results_keyboard(
        page_items, cur_page, total_pages, has_prev, has_next,
        start_index=(cur_page - 1) * settings.search_results_page_size,
    )

    summary = fp.active_filters_lines(session.filters)
    if summary:
        text += f"\n\n🎛 <b>Active Filters:</b>\n{summary}"
    # Filter rows are ALWAYS visible under the results. If a category is open
    # (user just tapped an option), its options stay open so more can be picked.
    if panel_category:
        panel_rows, _, _ = fp.options_rows(panel_category, session.filters.get(panel_category), panel_page)
    else:
        panel_rows = fp.main_rows(session.filters)
    kb = fp.with_panel(fp.rows_of(kb), panel_rows)

    try:
        if edit_message:
            await edit_message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        elif reply_to_message:
            await reply_to_message.answer(text, reply_markup=kb, parse_mode="HTML")
        else:
            await bot.send_message(chat_id=chat_id, text=text, reply_markup=kb, parse_mode="HTML")
    except TelegramBadRequest as exc:
        if "not modified" not in str(exc).lower():
            raise
    finally:
        if loading_task:
            _bg(_delete_loading(loading_task))

    # Counters/logs after the user already has the answer.
    _bg(_bookkeeping(users_repo, stats_repo, shows_repo, user_id, query, resp))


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
    await callback.answer()  # stop the button spinner immediately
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
    _mark_fj_ok(callback.from_user.id)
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
