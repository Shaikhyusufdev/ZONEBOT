"""Media details view and Back navigation restoration handler."""

from typing import Any, Dict
from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery

from config import get_settings
from database.episodes import EpisodeRepository
from database.media import MediaRepository
from database.seasons import SeasonRepository
from database.shows import ShowRepository
from database.statistics import StatisticsRepository
from database.users import UserRepository
from keyboards.episodes import episode_browser_keyboard
from keyboards.seasons import season_browser_keyboard
from keyboards.user import main_menu_keyboard, media_details_keyboard
from services.force_join import ForceJoinService
from services.permissions import PermissionService
from services.search_engine import SearchEngine
from utils.helpers import escape_html, format_file_size
from utils.session import SessionManager

router = Router(name="media_details")


def format_media_details_text(media: Dict[str, Any]) -> str:
    title = escape_html(media.get("title", "Unknown").upper())
    is_episodic = media.get("season_number") is not None or media.get("episode_number") is not None
    lines = [f"🎬 <b>{title}</b>\n"]

    if is_episodic:
        if media.get("season_number") is not None:
            lines.append(f"📺 <b>Season:</b> {media['season_number']}")
        if media.get("episode_number") is not None:
            lines.append(f"🎞 <b>Episode:</b> {media['episode_number']}")
        if media.get("release_date"):
            lines.append(f"📅 <b>Release Date:</b> {escape_html(media['release_date'])}")
    else:
        if media.get("year"):
            lines.append(f"📅 <b>Year:</b> {media['year']}")
        if media.get("part_label"):
            lines.append(f"🎞 <b>Part:</b> {escape_html(media['part_label'])}")

    lines.append(f"🌐 <b>Language:</b> {escape_html(media.get('language', 'Unknown'))}")
    lines.append(f"📺 <b>Quality:</b> {escape_html(media.get('quality', 'Unknown'))}")
    lines.append(f"💾 <b>Size:</b> {format_file_size(media.get('file_size'))}")
    lines.append(f"📁 <b>Format:</b> {escape_html(media.get('file_format', 'Unknown'))}")
    lines.append("📡 <b>Source:</b> Media Library")
    lines.append("\n━━━━━━━━━━━━━━\n&lt;FREE ACCESS&gt;")
    return "\n".join(lines)


async def render_media_details(
    callback: CallbackQuery,
    media: Dict[str, Any],
    sessions: SessionManager,
) -> None:
    session = await sessions.get(callback.from_user.id)
    session.selected_media_id = media["media_id"]
    session.push_menu(f"media:{media['media_id']}")
    await sessions.save(session)

    await callback.message.edit_text(
        format_media_details_text(media),
        reply_markup=media_details_keyboard(media["media_id"]),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data.startswith("media:view:"))
async def cb_media_view(
    callback: CallbackQuery,
    media_repo: MediaRepository,
    sessions: SessionManager,
) -> None:
    media_id = callback.data.split(":")[-1]
    media = await media_repo.get_by_id(media_id)
    if not media:
        await callback.answer("❌ Media record not found.", show_alert=True)
        return
    await render_media_details(callback, media, sessions)


@router.callback_query(F.data == "nav:back")
async def cb_nav_back(
    callback: CallbackQuery,
    bot: Bot,
    sessions: SessionManager,
    search_engine: SearchEngine,
    force_join: ForceJoinService,
    users_repo: UserRepository,
    stats_repo: StatisticsRepository,
    shows_repo: ShowRepository,
    seasons_repo: SeasonRepository,
    episodes_repo: EpisodeRepository,
    permissions: PermissionService,
    media_repo: MediaRepository,
) -> None:
    from handlers.search import execute_search_and_reply

    user_id = callback.from_user.id
    session = await sessions.get(user_id)
    target = session.pop_menu(default="home")
    await sessions.save(session)

    if target.startswith("episodes:"):
        _, show_id, s_num, page = target.split(":")
        episodes = await episodes_repo.get_episodes_for_season(show_id, int(s_num))
        ep_nums = sorted([e["episode_number"] for e in episodes])
        show = await shows_repo.get_by_id(show_id)
        settings = get_settings()
        season_docs = await media_repo.find_media(show_id=show_id, season_number=int(s_num), limit=500)
        has_pack = any(d.get("episode_number") is None for d in season_docs)
        ep_nums = sorted(set(ep_nums) | {d["episode_number"] for d in season_docs if d.get("episode_number") is not None})
        kb, cur_p, tot_p, _ = episode_browser_keyboard(
            show_id, int(s_num), ep_nums, int(page), settings.default_page_size, has_pack=has_pack
        )
        title = escape_html(show["canonical_title"].upper()) if show else "SHOW"
        await callback.message.edit_text(
            f"🎬 <b>{title}</b>\n📺 <b>SEASON {s_num}</b>\n\nAvailable Episodes: <b>{len(ep_nums)}</b> (Page {cur_p}/{tot_p})",
            reply_markup=kb,
            parse_mode="HTML",
        )
        await callback.answer()
        return

    if target.startswith("seasons:"):
        _, show_id, page = target.split(":")
        seasons = await seasons_repo.get_seasons_for_show(show_id)
        s_nums = sorted([s["season_number"] for s in seasons])
        show = await shows_repo.get_by_id(show_id)
        settings = get_settings()
        kb, cur_p, tot_p, _ = season_browser_keyboard(show_id, s_nums, int(page), settings.default_page_size)
        title = escape_html(show["canonical_title"].upper()) if show else "SHOW"
        await callback.message.edit_text(
            f"🎬 <b>{title}</b>\n\n📂 <b>SELECT SEASON</b> (Page {cur_p}/{tot_p})",
            reply_markup=kb,
            parse_mode="HTML",
        )
        await callback.answer()
        return

    if target == "search_results" and session.original_query:
        await execute_search_and_reply(
            bot=bot,
            chat_id=callback.message.chat.id,
            user_id=user_id,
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
        await callback.answer()
        return

    is_super = permissions.is_super_admin(user_id)
    is_adm = await permissions.is_admin(user_id)
    await callback.message.edit_text(
        "🎬 <b>WELCOME TO ZONENOXBOT</b>\n\nUse the buttons below or type a title to search.",
        reply_markup=main_menu_keyboard(is_admin=is_adm, is_super_admin=is_super),
        parse_mode="HTML",
    )
    await callback.answer()
