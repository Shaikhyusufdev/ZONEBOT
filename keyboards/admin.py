"""Admin panel inline keyboards."""

from typing import Set
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder


def admin_dashboard_keyboard(perms: Set[str]) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    row1 = []
    if "view_statistics" in perms:
        row1.append(InlineKeyboardButton(text="📊 Statistics", callback_data="adm:stats"))
    if "manage_users" in perms or "ban_users" in perms:
        row1.append(InlineKeyboardButton(text="👥 Users", callback_data="adm:users"))
    if row1:
        builder.row(*row1)

    row2 = []
    if "manage_media" in perms:
        row2.append(InlineKeyboardButton(text="🎬 Media Management", callback_data="adm:media"))
    if "manage_sources" in perms:
        row2.append(InlineKeyboardButton(text="📡 Source Management", callback_data="adm:sources"))
    if row2:
        builder.row(*row2)

    row3 = []
    if "broadcast" in perms:
        row3.append(InlineKeyboardButton(text="📢 Broadcast", callback_data="adm:broadcast"))
    if "ban_users" in perms:
        row3.append(InlineKeyboardButton(text="🚫 Ban Management", callback_data="adm:bans"))
    if row3:
        builder.row(*row3)

    row4 = []
    if "view_activity_logs" in perms:
        row4.append(InlineKeyboardButton(text="📈 Activity Logs", callback_data="adm:logs"))
    row4.append(InlineKeyboardButton(text="🏠 Home", callback_data="nav:home"))
    builder.row(*row4)
    return builder.as_markup()
