"""Paginated Season Browser handler."""

from aiogram import F, Router
from aiogram.types import CallbackQuery

from config import get_settings
from database.media import MediaRepository
from database.seasons import SeasonRepository
from database.shows import ShowRepository
from keyboards.seasons import season_browser_keyboard
from utils.helpers import escape_html
from utils.pagination import compute_range_label
from utils.session import SessionManager

router = Router(name="seasons")


@router.callback_query(F.data.startswith("seasons:open:"))
async def cb_open_seasons(
    callback: CallbackQuery,
    shows_repo: ShowRepository,
    seasons_repo: SeasonRepository,
    media_repo: MediaRepository,
    sessions: SessionManager,
) -> None:
    parts = callback.data.split(":")
    show_id = parts[2]
    page = int(parts[3]) if len(parts) > 3 else 1

    show = await shows_repo.get_by_id(show_id)
    if not show:
        await callback.answer("Show not found.", show_alert=True)
        return

    seasons = await seasons_repo.get_seasons_for_show(show_id)
    season_nums = sorted([s["season_number"] for s in seasons])
    # Also take seasons from the real files, so a freshly forwarded season is never missing.
    file_seasons = await media_repo.get_distinct_values("season_number", {"show_id": show_id, "availability_status": "available"})
    season_nums = sorted(set(season_nums) | {int(x) for x in file_seasons if x is not None})
    if not season_nums:
        await callback.answer("No seasons indexed for this show yet.", show_alert=True)
        return

    settings = get_settings()
    kb, cur_page, total_pages, page_nums = season_browser_keyboard(
        show_id=show_id,
        season_numbers=season_nums,
        page=page,
        page_size=settings.default_page_size,
    )

    session = await sessions.get(callback.from_user.id)
    session.selected_show_id = show_id
    session.selected_show_title = show["canonical_title"]
    session.season_page = cur_page
    session.push_menu(f"seasons:{show_id}:{cur_page}")
    await sessions.save(session)

    range_lbl = compute_range_label(page_nums, prefix="Season ")
    text = (
        f"🎬 <b>{escape_html(show['canonical_title'].upper())}</b>\n\n"
        f"📂 <b>SELECT SEASON</b> ({range_lbl})\n"
        f"Total Seasons: <b>{len(season_nums)}</b> • Page {cur_page}/{total_pages}"
    )
    await callback.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await callback.answer()
