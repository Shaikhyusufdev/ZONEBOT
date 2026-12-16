"""Dynamic database-backed paginated filter system & combination engine."""

from typing import Any, Dict, List, Tuple
from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery, InlineKeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder

from config import get_settings
from database.media import MediaRepository
from database.shows import ShowRepository
from database.sources import SourceRepository
from database.statistics import StatisticsRepository
from database.users import UserRepository
from handlers.search import execute_search_and_reply
from keyboards.filters import filter_main_keyboard, filter_options_keyboard
from services.force_join import ForceJoinService
from services.search_engine import SearchEngine
from utils.helpers import FILE_SIZE_LABELS, escape_html, file_size_bucket, format_file_size
from utils.pagination import paginate_sequence
from utils.session import SessionManager

router = Router(name="filters")

CATEGORY_LABELS = {
    "language": "🌐 Language",
    "year": "📅 Year",
    "quality": "📺 Quality",
    "category": "🎞 Category",
    "season": "📂 Season",
    "episode": "🎬 Episode",
    "file_size": "💾 File Size",
    "file_format": "📁 Format",
    "source_id": "📡 Source",
}


def _format_active_filters(filters: Dict[str, Any]) -> str:
    if not filters:
        return "<i>None selected</i>"
    parts = []
    for k, v in filters.items():
        if v is None or v == [] or v == "":
            continue
        lbl = CATEGORY_LABELS.get(k, k)
        if k == "file_size":
            val_txt = FILE_SIZE_LABELS.get(str(v), str(v))
        elif isinstance(v, list):
            val_txt = ", ".join(str(x) for x in v)
        else:
            val_txt = str(v)
        parts.append(f"• <b>{lbl}:</b> {escape_html(val_txt)}")
    return "\n".join(parts) if parts else "<i>None selected</i>"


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


@router.callback_query(F.data == "flt:menu")
async def cb_filter_menu(callback: CallbackQuery, sessions: SessionManager) -> None:
    session = await sessions.get(callback.from_user.id)
    text = (
        "🎛 <b>ADVANCED FILTERS</b>\n\n"
        "Combine multiple filters to narrow down exact files.\n\n"
        f"<b>Active Filters:</b>\n{_format_active_filters(session.filters)}"
    )
    await callback.message.edit_text(
        text,
        reply_markup=filter_main_keyboard(session.filters),
        parse_mode="HTML",
    )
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

    selected_season = session.filters.get("season") or session.selected_season
    options = await _load_dynamic_options(
        category=category,
        media_repo=media_repo,
        sources_repo=sources_repo,
        show_id=session.selected_show_id,
        selected_season=selected_season,
    )
    if not options:
        await callback.answer("No options available in the database for this filter.", show_alert=True)
        return

    settings = get_settings()
    kb, cur_page, total_pages = filter_options_keyboard(
        category=category,
        options=options,
        selected_value=session.filters.get(category),
        page=page,
        page_size=settings.default_page_size,
    )
    cat_title = CATEGORY_LABELS.get(category, category)
    text = (
        f"🎛 <b>Filter: {cat_title}</b>\n\n"
        f"Select an option (Page {cur_page}/{total_pages}):"
    )
    await callback.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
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

    selected_season = session.filters.get("season") or session.selected_season
    options = await _load_dynamic_options(
        category=category,
        media_repo=media_repo,
        sources_repo=sources_repo,
        show_id=session.selected_show_id,
        selected_season=selected_season,
    )
    settings = get_settings()
    kb, cur_page, total_pages = filter_options_keyboard(
        category=category,
        options=options,
        selected_value=session.filters.get(category),
        page=page,
        page_size=settings.default_page_size,
    )
    cat_title = CATEGORY_LABELS.get(category, category)
    await callback.message.edit_text(
        f"🎛 <b>Filter: {cat_title}</b>\n\nSelect an option (Page {cur_page}/{total_pages}):",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await callback.answer("Filter updated")


@router.callback_query(F.data == "flt:reset")
async def cb_filter_reset(callback: CallbackQuery, sessions: SessionManager) -> None:
    session = await sessions.get(callback.from_user.id)
    session.filters = {}
    await sessions.save(session)
    await callback.message.edit_text(
        "🎛 <b>ADVANCED FILTERS</b>\n\n🔄 Filters have been reset.\n\n<b>Active Filters:</b>\n<i>None selected</i>",
        reply_markup=filter_main_keyboard(session.filters),
        parse_mode="HTML",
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
    session = await sessions.get(callback.from_user.id)

    # If a show is selected or query exists, apply combination against DB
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
        )
        await callback.answer()
        return

    docs = await media_repo.find_media(
        show_id=session.selected_show_id,
        filters=session.filters,
        limit=200,
    )
    if not docs:
        builder = InlineKeyboardBuilder()
        builder.row(
            InlineKeyboardButton(text="🔄 Reset Filters", callback_data="flt:reset"),
            InlineKeyboardButton(text="🎛 Edit Filters", callback_data="flt:menu"),
        )
        await callback.message.edit_text(
            "❌ <b>No matching files found.</b>\n\nTry changing your filters.",
            reply_markup=builder.as_markup(),
            parse_mode="HTML",
        )
        await callback.answer()
        return

    paged = paginate_sequence(docs, page=1, page_size=10)
    builder = InlineKeyboardBuilder()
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
    builder.row(
        InlineKeyboardButton(text="🎛 Filters", callback_data="flt:menu"),
        InlineKeyboardButton(text="🔄 Reset Filters", callback_data="flt:reset"),
    )
    builder.row(InlineKeyboardButton(text="🏠 Home", callback_data="nav:home"))

    await callback.message.edit_text(
        f"🔎 <b>Filtered Results</b>\n\nFound <b>{len(docs)}</b> matching file(s):\n{_format_active_filters(session.filters)}",
        reply_markup=builder.as_markup(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data == "flt:back_results")
async def cb_filter_back_results(
    callback: CallbackQuery,
    bot: Bot,
    search_engine: SearchEngine,
    sessions: SessionManager,
    force_join: ForceJoinService,
    users_repo: UserRepository,
    stats_repo: StatisticsRepository,
    shows_repo: ShowRepository,
) -> None:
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
        await callback.message.edit_text("Use /start or type a media name to search.")
    await callback.answer()
