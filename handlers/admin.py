"""Admin Panel handlers with granular backend permission enforcement."""

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from database.media import MediaRepository
from database.sources import SourceRepository
from database.statistics import StatisticsRepository
from database.users import UserRepository
from keyboards.admin import admin_dashboard_keyboard
from services.permissions import PermissionService
from utils.helpers import escape_html, format_datetime
from utils.session import SessionManager

router = Router(name="admin")


@router.message(Command("admin"))
async def cmd_admin(message: Message, permissions: PermissionService) -> None:
    user_id = message.from_user.id
    if not await permissions.is_admin(user_id):
        await message.answer("⛔ You do not have permission to access the Admin Panel.")
        return
    perms = set(await permissions.get_permissions(user_id))
    await message.answer(
        "⚙️ <b>ZONENOXBOT ADMIN PANEL</b>\n\nSelect a management section below:",
        reply_markup=admin_dashboard_keyboard(perms),
        parse_mode="HTML",
    )


@router.callback_query(F.data == "adm:home")
async def cb_admin_home(callback: CallbackQuery, permissions: PermissionService) -> None:
    user_id = callback.from_user.id
    if not await permissions.is_admin(user_id):
        await callback.answer("⛔ Access denied.", show_alert=True)
        return
    perms = set(await permissions.get_permissions(user_id))
    await callback.message.edit_text(
        "⚙️ <b>ZONENOXBOT ADMIN PANEL</b>\n\nSelect a management section below:",
        reply_markup=admin_dashboard_keyboard(perms),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data == "adm:stats")
async def cb_admin_stats(
    callback: CallbackQuery,
    permissions: PermissionService,
    users_repo: UserRepository,
    media_repo: MediaRepository,
    stats_repo: StatisticsRepository,
) -> None:
    if not await permissions.has_permission(callback.from_user.id, "view_statistics"):
        await callback.answer("⛔ Missing permission: view_statistics", show_alert=True)
        return
    u = await users_repo.count_stats()
    m_count = await media_repo.count_media()
    d = await stats_repo.get_dashboard_counts()
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="🔙 Back", callback_data="adm:home"))
    await callback.message.edit_text(
        "📊 <b>BOT STATISTICS</b>\n\n"
        f"👥 Total Users: <b>{u['total_users']}</b>\n"
        f"🟢 Active Users: <b>{u['active_users']}</b>\n"
        f"🆕 New Today: <b>{u['new_today']}</b>\n"
        f"🚫 Banned Users: <b>{u['banned_users']}</b>\n"
        f"🎬 Total Media: <b>{m_count}</b>\n"
        f"📥 Total Deliveries: <b>{d['total_deliveries']}</b>\n"
        f"🔍 Total Searches: <b>{d['total_searches']}</b>",
        reply_markup=builder.as_markup(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data == "adm:users")
async def cb_admin_users(
    callback: CallbackQuery,
    permissions: PermissionService,
    users_repo: UserRepository,
) -> None:
    if not await permissions.has_permission(callback.from_user.id, "manage_users"):
        await callback.answer("⛔ Missing permission: manage_users", show_alert=True)
        return
    users = await users_repo.list_users(limit=15)
    lines = ["👥 <b>RECENT USERS</b>\n"]
    for u in users:
        uname = f"@{u['username']}" if u.get("username") else "No username"
        status = "🚫" if u.get("is_banned") else "🟢"
        lines.append(f"{status} <code>{u['user_id']}</code> ({escape_html(uname)})")
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="🔙 Back", callback_data="adm:home"))
    await callback.message.edit_text("\n".join(lines), reply_markup=builder.as_markup(), parse_mode="HTML")
    await callback.answer()


@router.callback_query(F.data == "adm:bans")
async def cb_admin_bans(
    callback: CallbackQuery,
    permissions: PermissionService,
    sessions: SessionManager,
) -> None:
    if not await permissions.has_permission(callback.from_user.id, "ban_users"):
        await callback.answer("⛔ Missing permission: ban_users", show_alert=True)
        return
    session = await sessions.get(callback.from_user.id)
    session.awaiting_input = "adm_ban_toggle"
    await sessions.save(session)
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="🔙 Cancel", callback_data="adm:home"))
    await callback.message.edit_text(
        "🚫 <b>BAN MANAGEMENT</b>\n\nSend <code>ban &lt;user_id&gt;</code> or <code>unban &lt;user_id&gt;</code>.",
        reply_markup=builder.as_markup(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data == "adm:media")
async def cb_admin_media(
    callback: CallbackQuery,
    permissions: PermissionService,
    media_repo: MediaRepository,
) -> None:
    if not await permissions.has_permission(callback.from_user.id, "manage_media"):
        await callback.answer("⛔ Missing permission: manage_media", show_alert=True)
        return
    unclassified = await media_repo.list_unclassified(limit=10)
    total = await media_repo.count_media()
    lines = [
        "🎬 <b>MEDIA MANAGEMENT</b>\n",
        f"Total Indexed Media: <b>{total}</b>",
        f"Unclassified Items: <b>{len(unclassified)}</b>\n",
    ]
    for item in unclassified[:5]:
        lines.append(f"• <code>{item['media_id']}</code>: {escape_html(item.get('original_filename', ''))[:40]}")
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="🔙 Back", callback_data="adm:home"))
    await callback.message.edit_text("\n".join(lines), reply_markup=builder.as_markup(), parse_mode="HTML")
    await callback.answer()


@router.callback_query(F.data == "adm:sources")
async def cb_admin_sources(
    callback: CallbackQuery,
    permissions: PermissionService,
    sources_repo: SourceRepository,
) -> None:
    if not await permissions.has_permission(callback.from_user.id, "manage_sources"):
        await callback.answer("⛔ Missing permission: manage_sources", show_alert=True)
        return
    sources = await sources_repo.list_sources()
    lines = ["📡 <b>CONNECTED SOURCES</b>\n"]
    for s in sources[:15]:
        st = "🟢" if s.get("enabled") else "⏸"
        lines.append(f"{st} <b>{escape_html(s.get('title', ''))}</b> (<code>{s['source_id']}</code>) — {s.get('indexed_count', 0)} files")
    if len(lines) == 1:
        lines.append("No sources configured yet.")
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="🔙 Back", callback_data="adm:home"))
    await callback.message.edit_text("\n".join(lines), reply_markup=builder.as_markup(), parse_mode="HTML")
    await callback.answer()


@router.callback_query(F.data == "adm:broadcast")
async def cb_admin_broadcast(
    callback: CallbackQuery,
    permissions: PermissionService,
    sessions: SessionManager,
) -> None:
    if not await permissions.has_permission(callback.from_user.id, "broadcast"):
        await callback.answer("⛔ Missing permission: broadcast", show_alert=True)
        return
    session = await sessions.get(callback.from_user.id)
    session.awaiting_input = "broadcast_text"
    await sessions.save(session)
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="🔙 Cancel", callback_data="adm:home"))
    await callback.message.edit_text(
        "📢 <b>BROADCAST MESSAGE</b>\n\nSend the HTML-formatted message to broadcast to all active users.",
        reply_markup=builder.as_markup(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data == "adm:logs")
async def cb_admin_logs(
    callback: CallbackQuery,
    permissions: PermissionService,
    stats_repo: StatisticsRepository,
) -> None:
    if not await permissions.has_permission(callback.from_user.id, "view_activity_logs"):
        await callback.answer("⛔ Missing permission: view_activity_logs", show_alert=True)
        return
    logs = await stats_repo.get_recent_logs(limit=12)
    lines = ["📈 <b>RECENT ACTIVITY LOGS</b>\n"]
    for lg in logs:
        lines.append(f"• [{format_datetime(lg.get('created_at'))}] <code>{lg.get('actor_id')}</code>: {escape_html(lg.get('action', ''))}")
    if len(lines) == 1:
        lines.append("No activity logs recorded yet.")
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="🔙 Back", callback_data="adm:home"))
    await callback.message.edit_text("\n".join(lines), reply_markup=builder.as_markup(), parse_mode="HTML")
    await callback.answer()
