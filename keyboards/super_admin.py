"""Super Admin panel inline keyboards."""

from typing import Any, Dict, List
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder


def super_admin_dashboard_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="📊 Statistics", callback_data="sa:stats"),
        InlineKeyboardButton(text="📢 Broadcast", callback_data="sa:broadcast"),
    )
    builder.row(
        InlineKeyboardButton(text="👥 Users", callback_data="sa:users"),
        InlineKeyboardButton(text="🛡️ Manage Admins", callback_data="sa:admins"),
    )
    builder.row(
        InlineKeyboardButton(text="🎬 Media Management", callback_data="sa:media"),
        InlineKeyboardButton(text="📚 Bulk Index", callback_data="sa:bulk_index"),
    )
    builder.row(
        InlineKeyboardButton(text="📡 Source Management", callback_data="sa:sources"),
        InlineKeyboardButton(text="🔒 Force Join", callback_data="sa:force_join"),
    )
    builder.row(
        InlineKeyboardButton(text="🔥 Trending", callback_data="sa:trending"),
        InlineKeyboardButton(text="⚙️ Bot Settings", callback_data="sa:settings"),
    )
    builder.row(
        InlineKeyboardButton(text="📋 Activity Logs", callback_data="sa:logs"),
        InlineKeyboardButton(text="🛠️ System Health", callback_data="sa:health"),
    )
    builder.row(InlineKeyboardButton(text="✏️ Welcome Message", callback_data="sa:welcome"))
    builder.row(InlineKeyboardButton(text="🏠 Home", callback_data="nav:home"))
    return builder.as_markup()


def source_management_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="➕ Add Source", callback_data="sa:src_add"),
        InlineKeyboardButton(text="📋 Manage Sources", callback_data="sa:src_list"),
    )
    builder.row(
        InlineKeyboardButton(text="🔄 Refresh Sources", callback_data="sa:src_refresh"),
        InlineKeyboardButton(text="📚 Bulk Index", callback_data="sa:bulk_index"),
    )
    builder.row(
        InlineKeyboardButton(text="📊 Source Statistics", callback_data="sa:src_stats"),
        InlineKeyboardButton(text="🔙 Back", callback_data="sa:home"),
    )
    return builder.as_markup()


def manage_single_source_keyboard(source_id: int, enabled: bool) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    toggle_text = "⏸ Disable Source" if enabled else "▶️ Enable Source"
    builder.row(
        InlineKeyboardButton(text=toggle_text, callback_data=f"sa:src_toggle:{source_id}"),
        InlineKeyboardButton(text="📚 Start Indexing", callback_data=f"sa:src_index:{source_id}"),
    )
    builder.row(
        InlineKeyboardButton(text="🗑️ Remove Source", callback_data=f"sa:src_remove:{source_id}"),
        InlineKeyboardButton(text="🔙 Back", callback_data="sa:src_list"),
    )
    return builder.as_markup()


def force_join_admin_keyboard(channels: List[Dict[str, Any]], enabled: bool) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    toggle_txt = "🔴 Disable Force Join" if enabled else "🟢 Enable Force Join"
    builder.row(
        InlineKeyboardButton(text=toggle_txt, callback_data="sa:fj_toggle"),
        InlineKeyboardButton(text="➕ Add Channel", callback_data="sa:fj_add"),
    )
    for ch in channels:
        builder.row(
            InlineKeyboardButton(
                text=f"❌ Remove {ch.get('title', ch['channel_id'])}",
                callback_data=f"sa:fj_del:{ch['channel_id']}",
            )
        )
    builder.row(InlineKeyboardButton(text="🔙 Back", callback_data="sa:home"))
    return builder.as_markup()


def admin_permissions_keyboard(target_user_id: int, current_perms: List[str], all_perms: List[str]) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for perm in all_perms:
        mark = "✅" if perm in current_perms else "⬜"
        builder.row(
            InlineKeyboardButton(
                text=f"{mark} {perm}",
                callback_data=f"sa:adm_perm:{target_user_id}:{perm}",
            )
        )
    builder.row(
        InlineKeyboardButton(text="🗑️ Remove Admin", callback_data=f"sa:adm_del:{target_user_id}"),
        InlineKeyboardButton(text="🔙 Back", callback_data="sa:admins"),
    )
    return builder.as_markup()
