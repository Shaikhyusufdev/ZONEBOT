"""Trending media discovery handler."""

from aiogram import F, Router
from aiogram.types import CallbackQuery, InlineKeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder

from database.statistics import StatisticsRepository
from utils.helpers import escape_html

router = Router(name="trending")


@router.callback_query(F.data == "nav:trending")
async def cb_trending(callback: CallbackQuery, stats_repo: StatisticsRepository) -> None:
    trending = await stats_repo.get_trending_shows(limit=10)
    if not trending:
        builder = InlineKeyboardBuilder()
        builder.row(InlineKeyboardButton(text="🏠 Home", callback_data="nav:home"))
        await callback.message.edit_text(
            "🔥 <b>TRENDING MEDIA</b>\n\nNo trending titles yet. Try searching for a show!",
            reply_markup=builder.as_markup(),
            parse_mode="HTML",
        )
        await callback.answer()
        return

    lines = ["🔥 <b>TRENDING ON ZONENOXBOT</b>\n"]
    builder = InlineKeyboardBuilder()
    for idx, show in enumerate(trending, start=1):
        title = escape_html(show.get("canonical_title", "Unknown"))
        cat = show.get("category", "tv_show").replace("_", " ").title()
        seasons = show.get("available_seasons", [])
        extra = f" ({len(seasons)} Seasons)" if seasons else ""
        lines.append(f"{idx}. 🎬 <b>{title}</b> — {cat}{extra}")
        if seasons:
            builder.row(
                InlineKeyboardButton(
                    text=f"🔥 {show.get('canonical_title', '')[:35]}",
                    callback_data=f"seasons:open:{show['show_id']}:1",
                )
            )
        else:
            builder.row(
                InlineKeyboardButton(
                    text=f"🔥 {show.get('canonical_title', '')[:35]}",
                    callback_data=f"show:media:{show['show_id']}:1",
                )
            )

    builder.row(InlineKeyboardButton(text="🏠 Home", callback_data="nav:home"))
    await callback.message.edit_text("\n".join(lines), reply_markup=builder.as_markup(), parse_mode="HTML")
    await callback.answer()
