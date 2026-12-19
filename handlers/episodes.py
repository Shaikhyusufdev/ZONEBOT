"""Paginated Episode Browser and version selection handler."""

from aiogram import F, Router
from aiogram.types import CallbackQuery, InlineKeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder

from config import get_settings
from database.episodes import EpisodeRepository
from database.media import MediaRepository
from database.shows import ShowRepository
from handlers.media_details import render_media_details
from keyboards.episodes import episode_browser_keyboard
from utils.helpers import escape_html, format_file_size
from utils.pagination import compute_range_label, paginate_sequence
from utils.session import SessionManager

router = Router(name="episodes")


@router.callback_query(F.data.startswith("episodes:open:"))
async def cb_open_episodes(
    callback: CallbackQuery,
    shows_repo: ShowRepository,
    episodes_repo: EpisodeRepository,
    media_repo: MediaRepository,
    sessions: SessionManager,
) -> None:
    parts = callback.data.split(":")
    show_id = parts[2]
    season_num = int(parts[3])
    page = int(parts[4]) if len(parts) > 4 else 1

    show = await shows_repo.get_by_id(show_id)
    if not show:
        await callback.answer("Show not found.", show_alert=True)
        return

    episodes = await episodes_repo.get_episodes_for_season(show_id, season_num)
    ep_nums = sorted([e["episode_number"] for e in episodes])
    # Complete-season files have NO episode number, so they are not in `episodes`.
    season_docs = await media_repo.find_media(show_id=show_id, season_number=season_num, limit=500)
    has_pack = any(d.get("episode_number") is None for d in season_docs)
    # Episode list comes from the real files too, so it can never miss an indexed episode.
    ep_nums = sorted(set(ep_nums) | {d["episode_number"] for d in season_docs if d.get("episode_number") is not None})
    if not ep_nums and not has_pack:
        await callback.answer(f"No episodes indexed for Season {season_num}.", show_alert=True)
        return

    settings = get_settings()
    kb, cur_page, total_pages, page_nums = episode_browser_keyboard(
        show_id=show_id,
        season_number=season_num,
        episode_numbers=ep_nums,
        page=page,
        page_size=settings.default_page_size,
        has_pack=has_pack,
    )

    session = await sessions.get(callback.from_user.id)
    session.selected_show_id = show_id
    session.selected_show_title = show["canonical_title"]
    session.selected_season = season_num
    session.episode_page = cur_page
    session.push_menu(f"episodes:{show_id}:{season_num}:{cur_page}")
    await sessions.save(session)

    range_lbl = compute_range_label(page_nums, prefix="Episodes ") if page_nums else "-"
    text = (
        f"🎬 <b>{escape_html(show['canonical_title'].upper())}</b>\n"
        f"📺 <b>SEASON {season_num}</b>\n\n"
        f"Available Episodes: <b>{len(ep_nums)}</b> ({range_lbl})\n"
        f"Page {cur_page}/{total_pages}"
    )
    if has_pack:
        text += "\n📦 Complete season pack is available."
    await callback.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await callback.answer()


@router.callback_query(F.data.startswith("ep:select:"))
async def cb_select_episode(
    callback: CallbackQuery,
    shows_repo: ShowRepository,
    media_repo: MediaRepository,
    sessions: SessionManager,
) -> None:
    parts = callback.data.split(":")
    show_id = parts[2]
    season_num = int(parts[3])
    episode_num = int(parts[4])

    session = await sessions.get(callback.from_user.id)
    session.selected_show_id = show_id
    session.selected_season = season_num
    session.selected_episode = episode_num
    await sessions.save(session)

    versions = await media_repo.find_media(
        show_id=show_id,
        season_number=season_num,
        episode_number=episode_num,
        filters=session.filters,
    )
    filters_ignored = False
    if not versions and session.filters:
        # Active filters (language/quality...) hid every file: retry without them.
        versions = await media_repo.find_media(
            show_id=show_id, season_number=season_num, episode_number=episode_num,
        )
        filters_ignored = bool(versions)
    if not versions:
        await callback.answer("❌ No matching versions found for this episode.", show_alert=True)
        return

    if len(versions) == 1:
        await render_media_details(callback, versions[0], sessions)
        return

    show = await shows_repo.get_by_id(show_id)
    show_title = escape_html(show["canonical_title"].upper()) if show else "MEDIA"
    builder = InlineKeyboardBuilder()
    lines = [
        f"🎬 <b>{show_title}</b>",
        f"📺 <b>Season {season_num} • Episode {episode_num}</b>",
        f"\nFound <b>{len(versions)}</b> available version(s):\n",
    ]
    for v in versions:
        lang = v.get("language", "Unknown")
        qual = v.get("quality", "Unknown")
        size = format_file_size(v.get("file_size"))
        fmt = v.get("file_format", "Unknown")
        builder.row(
            InlineKeyboardButton(
                text=f"📥 {qual} • {lang} • {size} ({fmt})",
                callback_data=f"media:view:{v['media_id']}",
            )
        )
    builder.row(
        InlineKeyboardButton(text="🔙 Back to Episodes", callback_data=f"episodes:open:{show_id}:{season_num}:{session.episode_page}")
    )
    await callback.message.edit_text("\n".join(lines), reply_markup=builder.as_markup(), parse_mode="HTML")
    await callback.answer()


@router.callback_query(F.data.startswith("ep:pack:"))
async def cb_season_pack(
    callback: CallbackQuery,
    shows_repo: ShowRepository,
    media_repo: MediaRepository,
    sessions: SessionManager,
) -> None:
    """Complete-season files (season set, no episode number)."""
    parts = callback.data.split(":")
    show_id = parts[2]
    season_num = int(parts[3])

    docs = await media_repo.find_media(show_id=show_id, season_number=season_num, limit=500)
    packs = [d for d in docs if d.get("episode_number") is None]
    if not packs:
        await callback.answer("❌ No complete-season file found.", show_alert=True)
        return
    if len(packs) == 1:
        await render_media_details(callback, packs[0], sessions)
        return

    show = await shows_repo.get_by_id(show_id)
    title = escape_html(show["canonical_title"].upper()) if show else "MEDIA"
    builder = InlineKeyboardBuilder()
    for d in packs[:40]:
        builder.row(
            InlineKeyboardButton(
                text=f"📥 {d.get('quality', 'Unknown')} • {d.get('language', 'Unknown')} • {format_file_size(d.get('file_size'))}"[:60],
                callback_data=f"media:view:{d['media_id']}",
            )
        )
    builder.row(InlineKeyboardButton(text="🔙 Back to Episodes", callback_data=f"episodes:open:{show_id}:{season_num}:1"))
    await callback.message.edit_text(
        f"🎬 <b>{title}</b>\n📦 <b>Season {season_num} • Complete</b>\n\nSelect a file:",
        reply_markup=builder.as_markup(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data.startswith("show:media:"))
async def cb_show_media(
    callback: CallbackQuery,
    shows_repo: ShowRepository,
    media_repo: MediaRepository,
    sessions: SessionManager,
) -> None:
    parts = callback.data.split(":")
    show_id = parts[2]
    page = int(parts[3]) if len(parts) > 3 else 1

    session = await sessions.get(callback.from_user.id)
    docs = await media_repo.find_media(show_id=show_id, filters=session.filters)
    if not docs:
        await callback.answer("❌ No matching files found.", show_alert=True)
        return

    if len(docs) == 1:
        await render_media_details(callback, docs[0], sessions)
        return

    show = await shows_repo.get_by_id(show_id)
    title = escape_html(show["canonical_title"].upper()) if show else "MEDIA"
    paged = paginate_sequence(docs, page=page, page_size=10)
    builder = InlineKeyboardBuilder()
    for d in paged.items:
        qual = d.get("quality", "Unknown")
        lang = d.get("language", "Unknown")
        size = format_file_size(d.get("file_size"))
        builder.row(
            InlineKeyboardButton(
                text=f"📥 {qual} • {lang} • {size}",
                callback_data=f"media:view:{d['media_id']}",
            )
        )
    nav = []
    if paged.has_prev:
        nav.append(InlineKeyboardButton(text="⬅️ Previous", callback_data=f"show:media:{show_id}:{paged.page - 1}"))
    if paged.has_next:
        nav.append(InlineKeyboardButton(text="➡️ Next", callback_data=f"show:media:{show_id}:{paged.page + 1}"))
    if nav:
        builder.row(*nav)
    builder.row(InlineKeyboardButton(text="🔙 Back", callback_data="nav:back"))

    await callback.message.edit_text(
        f"🎬 <b>{title}</b>\n\nSelect a file version (Page {paged.page}/{paged.total_pages}):",
        reply_markup=builder.as_markup(),
        parse_mode="HTML",
    )
    await callback.answer()
