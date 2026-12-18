"""Filter handlers. The filter panel appears BELOW the results, in the same message.

Open  : results stay as they are, filter rows are appended under them.
Select: only the keyboard changes (cheap), option buttons get a checkmark.
Apply : results are re-rendered with the filters, panel stays below.
Reset : filters cleared, unfiltered results re-rendered, panel stays below.
Close : panel removed, '🎛 Filters' button comes back.
"""

from typing import Any, Dict, List, Tuple
from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from config import get_settings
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


def _format_active_filters(filters: Dict[str, Any]) -> str:
    return fp.format_active_filters(filters)


async def _load_dynamic_options(
    category: str,
    media_repo: MediaRepository,
    sources_repo: SourceRepository,
    show_id: str | None,
    selected_season: int | None,
) -> List[Tuple[str, str]]:
    base_query: Dict[str, Any] = {"availability_status": "available"}
    if show_id:
        base_query["show_id"] = show_id

    if category == "season":
        vals = await media_repo.get_distinct_values("season_number", base_query)
        return [(str(v), f"Season {v}") for v in sorted(int(x) for x in vals)]

    if category == "episode":
        ep_query = dict(base_query)
        if selected_season is not None:
            ep_query["season_number"] = selected_season
        vals = await media_repo.get_distinct_values("episode_number", ep_query)
        return [(str(v), f"Episode {v}") for v in sorted(int(x) for x in vals)]

    if category == "year":
        vals = await media_repo.get_distinct_values("year", base_query)
        return [(str(v), str(v)) for v in sorted((int(x) for x in vals), reverse=True)]

    if category == "language":
        vals = await media_repo.get_distinct_values("language", base_query)
        return [(str(v), str(v)) for v in vals]

    if category == "quality":
        vals = await media_repo.get_distinct_values("quality", base_query)
        return [(str(v), str(v)) for v in vals]

    if category == "category":
        vals = await media_repo.get_distinct_values("category", base_query)
        return [(str(v), str(v).replace("_", " ").title()) for v in vals]

    if category == "file_format":
        vals = await media_repo.get_distinct_values("file_format", base_query)
        return [(str(v), str(v)) for v in vals]

    if category == "file_size":
        docs = await media_repo.find_media(show_id=show_id, limit=1000)
        present_buckets = {file_size_bucket(d.get("file_size")) for d in docs}
        ordered = ["lt_300mb", "300_700mb", "700mb_1_5gb", "1_5_3gb", "gt_3gb"]
        return [(b, FILE_SIZE_LABELS[b]) for b in ordered if b in present_buckets]

    if category == "source_id":
        sources = await sources_repo.list_sources(enabled_only=False)
        return [(str(s["source_id"]), s.get("title", str(s["source_id"]))) for s in sources]

    return []


async def _edit_markup(message: Any, markup: InlineKeyboardMarkup) -> None:
    try:
        await message.edit_reply_markup(reply_markup=markup)
    except TelegramBadRequest as exc:
        if "not modified" not in str(exc).lower():
            raise


async def _render_options(
    callback: CallbackQuery,
    category: str,
    page: int,
    media_repo: MediaRepository,
    sources_repo: SourceRepository,
    sessions: SessionManager,
    alert_if_empty: bool = False,
) -> bool:
    session = await sessions.get(callback.from_user.id)
    selected_season = session.filters.get("season") or session.selected_season
    options = await _load_dynamic_options(
        category=category,
        media_repo=media_repo,
        sources_repo=sources_repo,
        show_id=session.selected_show_id,
        selected_season=selected_season,
    )
    if not options:
        if alert_if_empty:
            await callback.answer("No options available in the database for this filter.", show_alert=True)
        return False

    page_size = min(get_settings().default_page_size, 8)
    panel_rows, _, _ = fp.options_rows(
        category=category,
        options=options,
        selected_value=session.filters.get(category),
        page=page,
        page_size=page_size,
    )
    markup = fp.with_panel(fp.rows_of(callback.message.reply_markup), panel_rows)
    await _edit_markup(callback.message, markup)
    return True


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


# ------------------------------------------------------------------ callbacks
@router.callback_query(F.data == "flt:noop")
async def cb_filter_noop(callback: CallbackQuery) -> None:
    await callback.answer()


@router.callback_query(F.data == "flt:menu")
async def cb_filter_menu(callback: CallbackQuery, sessions: SessionManager) -> None:
    session = await sessions.get(callback.from_user.id)
    markup = fp.with_panel(fp.rows_of(callback.message.reply_markup), fp.main_rows(session.filters))
    await _edit_markup(callback.message, markup)
    await callback.answer()


@router.callback_query(F.data.startswith("flt:cat:"))
async def cb_filter_category(
    callback: CallbackQuery,
    media_repo: MediaRepository,
    sources_repo: SourceRepository,
    sessions: SessionManager,
) -> None:
    parts = callback.data.split(":")
    category = parts[2]
    page = int(parts[3]) if len(parts) > 3 else 1

    session = await sessions.get(callback.from_user.id)
    session.active_filter_category = category
    session.filter_pages[category] = page
    await sessions.save(session)

    ok = await _render_options(
        callback, category, page, media_repo, sources_repo, sessions, alert_if_empty=True
    )
    if ok:
        await callback.answer()


@router.callback_query(F.data.startswith("flt:set:"))
async def cb_filter_set(
    callback: CallbackQuery,
    media_repo: MediaRepository,
    sources_repo: SourceRepository,
    sessions: SessionManager,
) -> None:
    parts = callback.data.split(":")
    category = parts[2]
    val_str = parts[3]
    page = int(parts[4]) if len(parts) > 4 else 1

    session = await sessions.get(callback.from_user.id)
    if category in ("season", "episode", "year", "source_id"):
        parsed_val: Any = int(val_str)
    else:
        parsed_val = val_str

    if session.filters.get(category) == parsed_val:
        session.filters.pop(category, None)
    else:
        session.filters[category] = parsed_val
        if category == "season":
            session.selected_season = parsed_val
            session.filters.pop("episode", None)
    await sessions.save(session)

    await _render_options(callback, category, page, media_repo, sources_repo, sessions)
    await callback.answer("Filter updated")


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
    session = await sessions.get(callback.from_user.id)
    session.filters = {}
    await sessions.save(session)
    await _apply_and_render(
        callback, bot, media_repo, search_engine, sessions, force_join, users_repo, stats_repo, shows_repo
    )
    await callback.answer("Filters reset")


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
    await _apply_and_render(
        callback, bot, media_repo, search_engine, sessions, force_join, users_repo, stats_repo, shows_repo
    )
    await callback.answer()


@router.callback_query(F.data.startswith("fltp:page:"))
async def cb_filtered_page(
    callback: CallbackQuery,
    media_repo: MediaRepository,
    sessions: SessionManager,
) -> None:
    page = int(callback.data.split(":")[-1])
    session = await sessions.get(callback.from_user.id)
    await _render_filtered_docs(callback, session, media_repo, page=page)
    await callback.answer()


@router.callback_query(F.data == "flt:back_results")
async def cb_filter_close(callback: CallbackQuery) -> None:
    """Close the panel: results stay, '🎛 Filters' button returns."""
    markup = fp.without_panel(fp.rows_of(callback.message.reply_markup))
    await _edit_markup(callback.message, markup)
    await callback.answer()
