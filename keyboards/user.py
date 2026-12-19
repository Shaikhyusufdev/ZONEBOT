"""User-facing inline keyboards."""

from typing import Any, Dict, List
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder


def main_menu_keyboard(is_admin: bool = False, is_super_admin: bool = False) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="🔍 Search Media", callback_data="nav:search_prompt"),
        InlineKeyboardButton(text="🔥 Trending", callback_data="nav:trending"),
    )
    builder.row(
        InlineKeyboardButton(text="👤 My Account", callback_data="nav:account"),
        InlineKeyboardButton(text="❓ Help", callback_data="nav:help"),
    )
    if is_super_admin:
        builder.row(InlineKeyboardButton(text="🛡️ Super Admin Panel", callback_data="sa:home"))
    elif is_admin:
        builder.row(InlineKeyboardButton(text="⚙️ Admin Panel", callback_data="adm:home"))
    return builder.as_markup()


def search_results_keyboard(
    items: List[Dict[str, Any]],
    page: int,
    total_pages: int,
    has_prev: bool,
    has_next: bool,
    start_index: int = 0,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for idx, item in enumerate(items, start=start_index + 1):
        itype = item.get("item_type")
        if itype == "show":
            show_id = item["show_id"]
            seasons = item.get("available_seasons") or []
            if seasons:
                n = len(seasons)
                # Only one season -> skip the season menu and open its episodes directly.
                cb = (
                    f"episodes:open:{show_id}:{seasons[0]}:1" if n == 1 else f"seasons:open:{show_id}:1"
                )
                builder.row(
                    InlineKeyboardButton(
                        text=f"{idx}. 📺 {item['title']} • {n} Season{'s' if n > 1 else ''}"[:60],
                        callback_data=cb,
                    )
                )
            else:
                builder.row(
                    InlineKeyboardButton(
                        text=f"{idx}. 🎬 {item['title']}"[:60],
                        callback_data=f"show:media:{show_id}:1",
                    )
                )
        else:
            media_id = item["media_id"]
            label_parts = [item["title"]]
            if item.get("season_number") is not None:
                label_parts.append(f"S{item['season_number']:02d}")
            if item.get("episode_number") is not None:
                label_parts.append(f"E{item['episode_number']:02d}")
            if item.get("quality") and item.get("quality") != "Unknown":
                label_parts.append(item["quality"])
            if item.get("language") and item.get("language") != "Unknown":
                label_parts.append(item["language"])
            builder.row(
                InlineKeyboardButton(
                    text=f"{idx}. 📥 " + " • ".join(label_parts)[:55],
                    callback_data=f"media:view:{media_id}",
                )
            )

    nav_row = []
    if has_prev:
        nav_row.append(InlineKeyboardButton(text="⬅️ Previous", callback_data=f"search:page:{page - 1}"))
    if has_next:
        nav_row.append(InlineKeyboardButton(text="➡️ Next", callback_data=f"search:page:{page + 1}"))
    if nav_row:
        builder.row(*nav_row)

    builder.row(
        InlineKeyboardButton(text="🔍 New Search", callback_data="nav:search_prompt"),
        InlineKeyboardButton(text="🎛 Filters", callback_data="flt:menu"),
    )
    builder.row(InlineKeyboardButton(text="🏠 Home", callback_data="nav:home"))
    return builder.as_markup()


def media_details_keyboard(media_id: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="📥 Download / Get File", callback_data=f"deliver:{media_id}"))
    builder.row(
        InlineKeyboardButton(text="🔙 Back to Results", callback_data="nav:back"),
        InlineKeyboardButton(text="🔍 New Search", callback_data="nav:search_prompt"),
    )
    return builder.as_markup()


def force_join_keyboard(missing_channels: List[Dict[str, Any]], retry_callback: str = "fj:verify") -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for ch in missing_channels:
        title = ch.get("title", "Join Channel")
        link = ch.get("invite_link", "https://t.me")
        builder.row(InlineKeyboardButton(text=f"📢 Join {title}", url=link))
    builder.row(InlineKeyboardButton(text="✅ Verify Membership", callback_data=retry_callback))
    return builder.as_markup()


def back_home_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="🔍 Search Media", callback_data="nav:search_prompt"),
        InlineKeyboardButton(text="🏠 Home", callback_data="nav:home"),
    )
    return builder.as_markup()
