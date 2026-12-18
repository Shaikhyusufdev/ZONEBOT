"""Filter handlers. The filter panel appears BELOW the results, in the same message.

Speed design:
  * Option lists are fixed (keyboards/filter_panel.py) -> no database queries.
  * While the panel is open, selections live in an in-memory "draft" -> taps on
    options / pages / categories do NO Redis or MongoDB call, only one Telegram
    call (edit keyboard) and the callback answer, both sent in parallel.
  * Redis/DB are touched only on Open (1 read) and Apply/Reset (read + write + search).

Open  : results stay as they are, filter rows are appended under them.
Apply : draft is saved, results re-rendered with the filters, panel stays below.
Reset : filters cleared, unfiltered results re-rendered, panel stays below.
Close : panel removed, '🎛 Filters' button comes back.
"""

import asyncio
from typing import Any, Dict, List, Tuple
from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from database.media import MediaRepository
from database.shows import ShowRepository
from database.sources import SourceRepository
from database.statistics import StatisticsRepository
from database.users import UserRepository
from handlers.search import execute_search_and_reply
from keyboards import filter_panel as fp
from services.force_join import ForceJoinService
from services.search_engine import SearchEngine
from utils.helpers import FILE_SIZE_LABELS, file_size_bucket, format_file_size
from utils.pagination import paginate_sequence
from utils.session import SessionManager

router = Router(name="filters")

# Kept for other modules that may import them from here.
CATEGORY_LABELS = fp.CATEGORY_LABELS

# user_id -> filters currently selected in the open panel (not yet applied)
_drafts: Dict[int, Dict[str, Any]] = {}


def _format_active_filters(filters: Dict[str, Any]) -> str:
    return fp.format_active_filters(filters)


async def _load_dynamic_options(
    category: str,
    media_repo: MediaRepository,
    sources_repo: SourceRepository,
    show_id: str | None,
    selected_season: int | None,
) -> List[Tuple[str, str]]:
    """Old database-backed option loader. No longer used by the panel (options are
    fixed now); kept only so other modules importing it do not break."""
    base_query: Dict[str, Any] = {"availability_status": "available"}
    if show_id:
        base_query["show_id"] = show_id
    if category == "file_size":
        docs = await media_repo.find_media(show_id=show_id, limit=1000)
        present = {file_size_bucket(d.get("file_size")) for d in docs}
        ordered = ["lt_300mb", "300_700mb", "700mb_1_5gb", "1_5_3gb", "gt_3gb"]
        return [(b, FILE_SIZE_LABELS[b]) for b in ordered if b in present]
    if category == "source_id":
        sources = await sources_repo.list_sources(enabled_only=False)
        return [(str(s["source_id"]), s.get("title", str(s["source_id"]))) for s in sources]
    key = {"season": "season_number", "episode": "episode_number"}.get(category, category)
    vals = await media_repo.get_distinct_values(key, base_query)
    return [(str(v), str(v)) for v in vals]


# ------------------------------------------------------------------- helpers
def _remember(user_id: int, filters: Dict[str, Any]) -> None:
    if len(_drafts) > 5000:
        _drafts.clear()
    _drafts[user_id] = filters


async def _get_draft(user_id: int, sessions: SessionManager) -> Dict[str, Any]:
    draft = _drafts.get(user_id)
    if draft is None:  # e.g. after a restart: fall back to the saved session once
        session = await sessions.get(user_id)
        draft = dict(session.filters or {})
        _remember(user_id, draft)
    return draft


async def _edit_markup(message: Any, markup: InlineKeyboardMarkup) -> None:
    try:
        await message.edit_reply_markup(reply_markup=markup)
    except TelegramBadRequest as exc:
        if "not modified" not in str(exc).lower():
            raise


async def _render_filtered_docs(
    callback: CallbackQuery,
    session: Any,
    media_repo: MediaRepository,
    page: int = 1,
) -> None:
    docs = await media_repo.find_media(
        show_id=session.selected_show_id,
        filters=session.filters,
        limit=200,
    )
    active = fp.active_filters_lines(session.filters)
    builder = InlineKeyboardBuilder()

    if not docs:
        text = "❌ <b>No matching files found.</b>\n\nTry changing or resetting your filters."
        if active:
            text += f"\n\n<b>Active Filters:</b>\n{active}"
    else:
        paged = paginate_sequence(docs, page=page, page_size=10)
        for d in paged.items:
            parts = [d.get("title", "Media")]
            if d.get("season_number") is not None:
                parts.append(f"S{d['season_number']:02d}")
            if d.get("episode_number") is not None:
                parts.append(f"E{d['episode_number']:02d}")
            if d.get("quality") and d["quality"] != "Unknown":
                parts.append(d["quality"])
            if d.get("language") and d["language"] != "Unknown":
                parts.append(d["language"])
            parts.append(format_file_size(d.get("file_size")))
            builder.row(
                InlineKeyboardButton(
                    text="📥 " + " • ".join(parts)[:60],
                    callback_data=f"media:view:{d['media_id']}",
                )
            )
        nav: List[InlineKeyboardButton] = []
        if paged.has_prev:
            nav.append(InlineKeyboardButton(text="⬅️ Previous", callback_data=f"fltp:page:{paged.page - 1}"))
        if paged.has_next:
            nav.append(InlineKeyboardButton(text="➡️ Next", callback_data=f"fltp:page:{paged.page + 1}"))
        if nav:
            builder.row(*nav)
        text = (
            f"🔎 <b>Filtered Results</b>\n\n"
            f"Found <b>{len(docs)}</b> matching file(s). (Page {paged.page}/{paged.total_pages})"
        )
        if active:
            text += f"\n\n<b>Active Filters:</b>\n{active}"

    builder.row(InlineKeyboardButton(text="🏠 Home", callback_data="nav:home"))
    kb = fp.with_panel(builder.as_markup().inline_keyboard, fp.main_rows(session.filters))
    try:
        await callback.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    except TelegramBadRequest as exc:
        if "not modified" not in str(exc).lower():
            raise


async def _apply_and_render(
    callback: CallbackQuery,
    bot: Bot,
    media_repo: MediaRepository,
    search_engine: SearchEngine,
    sessions: SessionManager,
    force_join: ForceJoinService,
    users_repo: UserRepository,
    stats_repo: StatisticsRepository,
    shows_repo: ShowRepository,
) -> None:
    session = await sessions.get(callback.from_user.id)
    if session.original_query and not session.selected_show_id:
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
            page=1,
            with_filter_panel=True,
        )
        return
    await _render_filtered_docs(callback, session, media_repo, page=1)


async def _save_draft_to_session(user_id: int, sessions: SessionManager, draft: Dict[str, Any]) -> None:
    session = await sessions.get(user_id)
    session.filters = {k: v for k, v in draft.items() if v not in (None, "", [])}
    if "season" in session.filters:
        session.selected_season = session.filters["season"]
    await sessions.save(session)


# ------------------------------------------------------------------ callbacks
@router.callback_query(F.data == "flt:noop")
async def cb_filter_noop(callback: CallbackQuery) -> None:
    await callback.answer()


@router.callback_query(F.data == "flt:menu")
async def cb_filter_menu(callback: CallbackQuery, sessions: SessionManager) -> None:
    session = await sessions.get(callback.from_user.id)  # the only Redis read of this step
    draft = dict(session.filters or {})
    _remember(callback.from_user.id, draft)
    markup = fp.with_panel(fp.rows_of(callback.message.reply_markup), fp.main_rows(draft))
    await asyncio.gather(callback.answer(), _edit_markup(callback.message, markup))


@router.callback_query(F.data.startswith("flt:cat:"))
async def cb_filter_category(callback: CallbackQuery, sessions: SessionManager) -> None:
    parts = callback.data.split(":")
    category = parts[2]
    page = int(parts[3]) if len(parts) > 3 else 1
    draft = await _get_draft(callback.from_user.id, sessions)
    panel_rows, _, _ = fp.options_rows(category, draft.get(category), page)
    markup = fp.with_panel(fp.rows_of(callback.message.reply_markup), panel_rows)
    await asyncio.gather(callback.answer(), _edit_markup(callback.message, markup))


@router.callback_query(F.data.startswith("flt:set:"))
async def cb_filter_set(callback: CallbackQuery, sessions: SessionManager) -> None:
    parts = callback.data.split(":")
    category = parts[2]
    val_str = parts[3]
    page = int(parts[4]) if len(parts) > 4 else 1

    parsed_val: Any = int(val_str) if category in ("season", "episode", "year", "source_id") else val_str
    draft = await _get_draft(callback.from_user.id, sessions)
    if draft.get(category) == parsed_val:
        draft.pop(category, None)
    else:
        draft[category] = parsed_val

    panel_rows, _, _ = fp.options_rows(category, draft.get(category), page)
    markup = fp.with_panel(fp.rows_of(callback.message.reply_markup), panel_rows)
    await asyncio.gather(callback.answer(), _edit_markup(callback.message, markup))


@router.callback_query(F.data == "flt:reset")
async def cb_filter_reset(
    callback: CallbackQuery,
    bot: Bot,
    media_repo: MediaRepository,
    search_engine: SearchEngine,
    sessions: SessionManager,
    force_join: ForceJoinService,
    users_repo: UserRepository,
    stats_repo: StatisticsRepository,
    shows_repo: ShowRepository,
) -> None:
    await callback.answer("🔄 Resetting...")
    draft: Dict[str, Any] = {}
    _remember(callback.from_user.id, draft)
    await _save_draft_to_session(callback.from_user.id, sessions, draft)
    await _apply_and_render(
        callback, bot, media_repo, search_engine, sessions, force_join, users_repo, stats_repo, shows_repo
    )


@router.callback_query(F.data == "flt:apply")
async def cb_filter_apply(
    callback: CallbackQuery,
    bot: Bot,
    media_repo: MediaRepository,
    search_engine: SearchEngine,
    sessions: SessionManager,
    force_join: ForceJoinService,
    users_repo: UserRepository,
    stats_repo: StatisticsRepository,
    shows_repo: ShowRepository,
) -> None:
    await callback.answer("⏳ Applying...")
    draft = await _get_draft(callback.from_user.id, sessions)
    await _save_draft_to_session(callback.from_user.id, sessions, draft)
    await _apply_and_render(
        callback, bot, media_repo, search_engine, sessions, force_join, users_repo, stats_repo, shows_repo
    )


@router.callback_query(F.data.startswith("fltp:page:"))
async def cb_filtered_page(
    callback: CallbackQuery,
    media_repo: MediaRepository,
    sessions: SessionManager,
) -> None:
    await callback.answer()
    page = int(callback.data.split(":")[-1])
    session = await sessions.get(callback.from_user.id)
    await _render_filtered_docs(callback, session, media_repo, page=page)


@router.callback_query(F.data == "flt:back_results")
async def cb_filter_close(callback: CallbackQuery) -> None:
    """Close the panel: results stay, '🎛 Filters' button returns."""
    _drafts.pop(callback.from_user.id, None)
    markup = fp.without_panel(fp.rows_of(callback.message.reply_markup))
    await asyncio.gather(callback.answer(), _edit_markup(callback.message, markup))
