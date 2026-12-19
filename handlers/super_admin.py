"""Super Admin Panel, Source Management, Force Join, Admin RBAC, and Channel Auto-Indexing."""

from aiogram import Bot, F, Router
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.enums import ChatType
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from config import get_settings
from database.connection import db_manager
from database.episodes import EpisodeRepository
from database.media import MediaRepository
from database.seasons import SeasonRepository
from database.shows import ShowRepository
from database.sources import SourceRepository
from database.statistics import StatisticsRepository
from database.users import UserRepository
from keyboards.super_admin import (
    admin_permissions_keyboard,
    force_join_admin_keyboard,
    manage_single_source_keyboard,
    source_management_keyboard,
    super_admin_dashboard_keyboard,
)
from services.broadcast import BroadcastService
from services.indexing import IndexingService
from services.permissions import ALL_PERMISSIONS, PermissionService
from services.source_manager import SourceManager
from utils.helpers import escape_html, format_datetime
from utils.logger import get_logger
from utils.session import SessionManager

router = Router(name="super_admin")


async def _build_sa_dashboard_text(
    users_repo: UserRepository,
    media_repo: MediaRepository,
    shows_repo: ShowRepository,
    seasons_repo: SeasonRepository,
    episodes_repo: EpisodeRepository,
    sources_repo: SourceRepository,
    stats_repo: StatisticsRepository,
) -> str:
    u = await users_repo.count_stats()
    m_cnt = await media_repo.count_media()
    sh_cnt = await shows_repo.count_shows()
    se_cnt = await seasons_repo.count_seasons()
    ep_cnt = await episodes_repo.count_episodes()
    src = await sources_repo.get_summary()
    d = await stats_repo.get_dashboard_counts()

    return (
        "🛡️ <b>ZONENOXBOT SUPER ADMIN</b>\n\n"
        f"👥 Total Users: <b>{u['total_users']}</b>\n"
        f"🟢 Active Users: <b>{u['active_users']}</b>\n"
        f"🆕 New Today: <b>{u['new_today']}</b>\n"
        f"🚫 Banned Users: <b>{u['banned_users']}</b>\n"
        f"🎬 Total Media: <b>{m_cnt}</b>\n"
        f"📥 Total Deliveries: <b>{d['total_deliveries']}</b>\n"
        f"📡 Connected Sources: <b>{src['total_sources']}</b>\n"
        f"📺 Total Shows: <b>{sh_cnt}</b>\n"
        f"🎞 Total Seasons: <b>{se_cnt}</b>\n"
        f"🎬 Total Episodes: <b>{ep_cnt}</b>"
    )


@router.message(Command("superadmin"))
async def cmd_superadmin(
    message: Message,
    permissions: PermissionService,
    users_repo: UserRepository,
    media_repo: MediaRepository,
    shows_repo: ShowRepository,
    seasons_repo: SeasonRepository,
    episodes_repo: EpisodeRepository,
    sources_repo: SourceRepository,
    stats_repo: StatisticsRepository,
) -> None:
    if not permissions.is_super_admin(message.from_user.id):
        await message.answer("⛔ Restricted to Super Admins.")
        return
    txt = await _build_sa_dashboard_text(
        users_repo, media_repo, shows_repo, seasons_repo, episodes_repo, sources_repo, stats_repo
    )
    await message.answer(txt, reply_markup=super_admin_dashboard_keyboard(), parse_mode="HTML")


@router.callback_query(F.data == "sa:home")
async def cb_sa_home(
    callback: CallbackQuery,
    permissions: PermissionService,
    sessions: SessionManager,
    users_repo: UserRepository,
    media_repo: MediaRepository,
    shows_repo: ShowRepository,
    seasons_repo: SeasonRepository,
    episodes_repo: EpisodeRepository,
    sources_repo: SourceRepository,
    stats_repo: StatisticsRepository,
) -> None:
    if not permissions.is_super_admin(callback.from_user.id):
        await callback.answer("⛔ Restricted to Super Admins.", show_alert=True)
        return
    session = await sessions.get(callback.from_user.id)
    session.awaiting_input = None
    await sessions.save(session)
    txt = await _build_sa_dashboard_text(
        users_repo, media_repo, shows_repo, seasons_repo, episodes_repo, sources_repo, stats_repo
    )
    await callback.message.edit_text(txt, reply_markup=super_admin_dashboard_keyboard(), parse_mode="HTML")
    await callback.answer()


# --- Source Management ---
@router.callback_query(F.data == "sa:sources")
async def cb_sa_sources(
    callback: CallbackQuery,
    permissions: PermissionService,
    sources_repo: SourceRepository,
    media_repo: MediaRepository,
) -> None:
    if not permissions.is_super_admin(callback.from_user.id):
        await callback.answer("⛔ Restricted.", show_alert=True)
        return
    s = await sources_repo.get_summary()
    m_cnt = await media_repo.count_media()
    await callback.message.edit_text(
        "📡 <b>SOURCE MANAGEMENT</b>\n\n"
        f"Total Sources: <b>{s['total_sources']}</b>\n"
        f"Active Sources: <b>{s['active_sources']}</b>\n"
        f"Inactive Sources: <b>{s['inactive_sources']}</b>\n"
        f"Total Indexed Media: <b>{m_cnt}</b>",
        reply_markup=source_management_keyboard(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data == "sa:src_add")
async def cb_sa_src_add(callback: CallbackQuery, permissions: PermissionService, sessions: SessionManager) -> None:
    if not permissions.is_super_admin(callback.from_user.id):
        await callback.answer("⛔ Restricted.", show_alert=True)
        return
    session = await sessions.get(callback.from_user.id)
    session.awaiting_input = "sa_add_source"
    await sessions.save(session)
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="🔙 Cancel", callback_data="sa:sources"))
    await callback.message.edit_text(
        "➕ <b>ADD SOURCE CHANNEL / GROUP</b>\n\n"
        "Send the Telegram channel/group ID or <code>@username</code>.\n"
        "Optional format: <code>-1001234567890 | Display Name | channel</code>",
        reply_markup=builder.as_markup(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data == "sa:src_list")
async def cb_sa_src_list(callback: CallbackQuery, permissions: PermissionService, sources_repo: SourceRepository) -> None:
    if not permissions.is_super_admin(callback.from_user.id):
        await callback.answer("⛔ Restricted.", show_alert=True)
        return
    sources = await sources_repo.list_sources()
    builder = InlineKeyboardBuilder()
    for src in sources:
        icon = "🟢" if src.get("enabled") else "⏸"
        builder.row(
            InlineKeyboardButton(
                text=f"{icon} {src.get('title', src['source_id'])} ({src.get('indexed_count', 0)})",
                callback_data=f"sa:src_view:{src['source_id']}",
            )
        )
    builder.row(InlineKeyboardButton(text="🔙 Back", callback_data="sa:sources"))
    await callback.message.edit_text(
        "📋 <b>MANAGE SOURCES</b>\n\nSelect a source to configure:",
        reply_markup=builder.as_markup(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data.startswith("sa:src_view:"))
async def cb_sa_src_view(callback: CallbackQuery, permissions: PermissionService, sources_repo: SourceRepository) -> None:
    if not permissions.is_super_admin(callback.from_user.id):
        await callback.answer("⛔ Restricted.", show_alert=True)
        return
    source_id = int(callback.data.split(":")[-1])
    src = await sources_repo.get_source(source_id)
    if not src:
        await callback.answer("Source not found.", show_alert=True)
        return
    status = "Enabled" if src.get("enabled") else "Disabled"
    await callback.message.edit_text(
        f"📡 <b>{escape_html(src.get('title', ''))}</b>\n\n"
        f"🆔 Source ID: <code>{src['source_id']}</code>\n"
        f"📂 Type: {escape_html(src.get('source_type', 'channel'))}\n"
        f"🔄 Status: <b>{status}</b>\n"
        f"🎬 Indexed Media: <b>{src.get('indexed_count', 0)}</b>\n"
        f"🕒 Last Sync: {format_datetime(src.get('last_synced_at'))}",
        reply_markup=manage_single_source_keyboard(source_id, bool(src.get("enabled"))),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data.startswith("sa:src_toggle:"))
async def cb_sa_src_toggle(
    callback: CallbackQuery,
    permissions: PermissionService,
    sources_repo: SourceRepository,
    stats_repo: StatisticsRepository,
) -> None:
    if not permissions.is_super_admin(callback.from_user.id):
        await callback.answer("⛔ Restricted.", show_alert=True)
        return
    source_id = int(callback.data.split(":")[-1])
    src = await sources_repo.get_source(source_id)
    if src:
        new_state = not bool(src.get("enabled"))
        await sources_repo.set_enabled(source_id, new_state)
        await stats_repo.log_activity(callback.from_user.id, "toggle_source", str(source_id), {"enabled": new_state})
    await cb_sa_src_view(callback, permissions, sources_repo)


@router.callback_query(F.data.startswith("sa:src_remove:"))
async def cb_sa_src_remove(
    callback: CallbackQuery,
    permissions: PermissionService,
    sources_repo: SourceRepository,
    stats_repo: StatisticsRepository,
) -> None:
    if not permissions.is_super_admin(callback.from_user.id):
        await callback.answer("⛔ Restricted.", show_alert=True)
        return
    source_id = int(callback.data.split(":")[-1])
    await sources_repo.remove_source(source_id)
    await stats_repo.log_activity(callback.from_user.id, "remove_source", str(source_id))
    await callback.answer("🗑️ Source removed (indexed media preserved).")
    await cb_sa_src_list(callback, permissions, sources_repo)


@router.callback_query(F.data.in_({"sa:bulk_index", "sa:src_refresh", "sa:src_stats"}))
async def cb_sa_bulk_info(callback: CallbackQuery, permissions: PermissionService, sources_repo: SourceRepository) -> None:
    if not permissions.is_super_admin(callback.from_user.id):
        await callback.answer("⛔ Restricted.", show_alert=True)
        return
    sources = await sources_repo.list_sources(enabled_only=True)
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="🔙 Back", callback_data="sa:sources"))
    await callback.message.edit_text(
        f"📚 <b>BULK &amp; AUTOMATIC INDEXING</b>\n\n"
        f"Active Sources: <b>{len(sources)}</b>\n"
        "• Live channel posts are indexed automatically as they arrive.\n"
        "• Historical bulk indexing runs via Pyrogram when <code>PYROGRAM_SESSION_STRING</code> is configured.",
        reply_markup=builder.as_markup(),
        parse_mode="HTML",
    )
    await callback.answer()


# --- Force Join Management ---
@router.callback_query(F.data == "sa:force_join")
async def cb_sa_force_join(callback: CallbackQuery, permissions: PermissionService, stats_repo: StatisticsRepository) -> None:
    if not permissions.is_super_admin(callback.from_user.id):
        await callback.answer("⛔ Restricted.", show_alert=True)
        return
    enabled = await stats_repo.get_setting("force_join_enabled", True)
    channels = await stats_repo.list_force_join_channels(enabled_only=False)
    await callback.message.edit_text(
        f"🔒 <b>FORCE JOIN MANAGEMENT</b>\n\n"
        f"Status: <b>{'Enabled' if enabled else 'Disabled'}</b>\n"
        f"Configured Channels: <b>{len(channels)}</b>",
        reply_markup=force_join_admin_keyboard(channels, bool(enabled)),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data == "sa:fj_toggle")
async def cb_sa_fj_toggle(callback: CallbackQuery, permissions: PermissionService, stats_repo: StatisticsRepository) -> None:
    if not permissions.is_super_admin(callback.from_user.id):
        await callback.answer("⛔ Restricted.", show_alert=True)
        return
    cur = bool(await stats_repo.get_setting("force_join_enabled", True))
    await stats_repo.set_setting("force_join_enabled", not cur)
    await cb_sa_force_join(callback, permissions, stats_repo)


@router.callback_query(F.data == "sa:fj_add")
async def cb_sa_fj_add(callback: CallbackQuery, permissions: PermissionService, sessions: SessionManager) -> None:
    if not permissions.is_super_admin(callback.from_user.id):
        await callback.answer("⛔ Restricted.", show_alert=True)
        return
    session = await sessions.get(callback.from_user.id)
    session.awaiting_input = "sa_add_fj"
    await sessions.save(session)
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="🔙 Cancel", callback_data="sa:force_join"))
    await callback.message.edit_text(
        "➕ <b>ADD FORCE JOIN CHANNEL</b>\n\nSend: <code>channel_id | Title | https://t.me/invite_link</code>",
        reply_markup=builder.as_markup(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data.startswith("sa:fj_del:"))
async def cb_sa_fj_del(callback: CallbackQuery, permissions: PermissionService, stats_repo: StatisticsRepository) -> None:
    if not permissions.is_super_admin(callback.from_user.id):
        await callback.answer("⛔ Restricted.", show_alert=True)
        return
    cid = int(callback.data.split(":")[-1])
    await stats_repo.remove_force_join_channel(cid)
    await cb_sa_force_join(callback, permissions, stats_repo)


# --- Admin RBAC Management ---
@router.callback_query(F.data == "sa:admins")
async def cb_sa_admins(callback: CallbackQuery, permissions: PermissionService, users_repo: UserRepository, sessions: SessionManager) -> None:
    if not permissions.is_super_admin(callback.from_user.id):
        await callback.answer("⛔ Restricted.", show_alert=True)
        return
    admins = await users_repo.list_admins()
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="➕ Add / Edit Admin", callback_data="sa:adm_add"))
    for a in admins:
        builder.row(
            InlineKeyboardButton(
                text=f"🛡️ {a['user_id']} ({len(a.get('permissions', []))} perms)",
                callback_data=f"sa:adm_edit:{a['user_id']}",
            )
        )
    builder.row(InlineKeyboardButton(text="🔙 Back", callback_data="sa:home"))
    await callback.message.edit_text(
        f"🛡️ <b>MANAGE ADMINS</b>\n\nTotal Delegated Admins: <b>{len(admins)}</b>",
        reply_markup=builder.as_markup(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data == "sa:adm_add")
async def cb_sa_adm_add(callback: CallbackQuery, permissions: PermissionService, sessions: SessionManager) -> None:
    if not permissions.is_super_admin(callback.from_user.id):
        await callback.answer("⛔ Restricted.", show_alert=True)
        return
    session = await sessions.get(callback.from_user.id)
    session.awaiting_input = "sa_add_admin"
    await sessions.save(session)
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="🔙 Cancel", callback_data="sa:admins"))
    await callback.message.edit_text(
        "➕ <b>ADD ADMIN</b>\n\nSend the Telegram User ID to grant admin access.",
        reply_markup=builder.as_markup(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data.startswith("sa:adm_edit:"))
async def cb_sa_adm_edit(callback: CallbackQuery, permissions: PermissionService, users_repo: UserRepository) -> None:
    if not permissions.is_super_admin(callback.from_user.id):
        await callback.answer("⛔ Restricted.", show_alert=True)
        return
    uid = int(callback.data.split(":")[-1])
    adm = await users_repo.get_admin(uid)
    cur_perms = adm.get("permissions", []) if adm else []
    await callback.message.edit_text(
        f"🛡️ <b>ADMIN PERMISSIONS</b>\n\nUser ID: <code>{uid}</code>",
        reply_markup=admin_permissions_keyboard(uid, cur_perms, ALL_PERMISSIONS),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data.startswith("sa:adm_perm:"))
async def cb_sa_adm_perm(callback: CallbackQuery, permissions: PermissionService, users_repo: UserRepository) -> None:
    if not permissions.is_super_admin(callback.from_user.id):
        await callback.answer("⛔ Restricted.", show_alert=True)
        return
    _, _, uid_s, perm = callback.data.split(":")
    uid = int(uid_s)
    adm = await users_repo.get_admin(uid)
    cur_perms = list(adm.get("permissions", [])) if adm else []
    if perm in cur_perms:
        cur_perms.remove(perm)
    else:
        cur_perms.append(perm)
    await users_repo.upsert_admin(uid, cur_perms, added_by=callback.from_user.id)
    await callback.message.edit_reply_markup(
        reply_markup=admin_permissions_keyboard(uid, cur_perms, ALL_PERMISSIONS)
    )
    await callback.answer("Permission updated")


@router.callback_query(F.data.startswith("sa:adm_del:"))
async def cb_sa_adm_del(callback: CallbackQuery, permissions: PermissionService, users_repo: UserRepository, sessions: SessionManager) -> None:
    if not permissions.is_super_admin(callback.from_user.id):
        await callback.answer("⛔ Restricted.", show_alert=True)
        return
    uid = int(callback.data.split(":")[-1])
    await users_repo.remove_admin(uid)
    await callback.answer("Admin removed")
    await cb_sa_admins(callback, permissions, users_repo, sessions)


# --- Bot Settings, Maintenance, Health, Broadcast ---
@router.callback_query(F.data == "sa:settings")
async def cb_sa_settings(callback: CallbackQuery, permissions: PermissionService, stats_repo: StatisticsRepository) -> None:
    if not permissions.is_super_admin(callback.from_user.id):
        await callback.answer("⛔ Restricted.", show_alert=True)
        return
    maint = bool(await stats_repo.get_setting("maintenance_mode", False))
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="🟢 Disable Maintenance" if maint else "🛠️ Enable Maintenance",
            callback_data="sa:toggle_maint",
        )
    )
    builder.row(InlineKeyboardButton(text="🔙 Back", callback_data="sa:home"))
    await callback.message.edit_text(
        f"⚙️ <b>BOT SETTINGS</b>\n\nMaintenance Mode: <b>{'ON' if maint else 'OFF'}</b>",
        reply_markup=builder.as_markup(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data == "sa:toggle_maint")
async def cb_sa_toggle_maint(callback: CallbackQuery, permissions: PermissionService, stats_repo: StatisticsRepository) -> None:
    if not permissions.is_super_admin(callback.from_user.id):
        await callback.answer("⛔ Restricted.", show_alert=True)
        return
    maint = bool(await stats_repo.get_setting("maintenance_mode", False))
    await stats_repo.set_setting("maintenance_mode", not maint)
    await cb_sa_settings(callback, permissions, stats_repo)


@router.callback_query(F.data == "sa:health")
async def cb_sa_health(callback: CallbackQuery, permissions: PermissionService) -> None:
    if not permissions.is_super_admin(callback.from_user.id):
        await callback.answer("⛔ Restricted.", show_alert=True)
        return
    mongo_ok = db_manager.db is not None
    redis_ok = False
    if db_manager.redis is not None:
        try:
            await db_manager.redis.ping()
            redis_ok = True
        except Exception:
            redis_ok = False
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="🔙 Back", callback_data="sa:home"))
    await callback.message.edit_text(
        "🛠️ <b>SYSTEM HEALTH</b>\n\n"
        f"🍃 MongoDB: <b>{'Connected' if mongo_ok else 'Disconnected'}</b>\n"
        f"⚡ Redis Cache: <b>{'Connected' if redis_ok else 'Fallback (In-Memory)'}</b>",
        reply_markup=builder.as_markup(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data.in_({"sa:stats", "sa:users", "sa:media", "sa:broadcast", "sa:logs", "sa:trending"}))
async def cb_sa_shortcuts(
    callback: CallbackQuery,
    permissions: PermissionService,
    users_repo: UserRepository,
    media_repo: MediaRepository,
    stats_repo: StatisticsRepository,
    sessions: SessionManager,
) -> None:
    from handlers import admin as admin_handlers

    action = callback.data.split(":")[1]
    if action == "stats":
        await admin_handlers.cb_admin_stats(callback, permissions, users_repo, media_repo, stats_repo)
    elif action == "users":
        await admin_handlers.cb_admin_users(callback, permissions, users_repo)
    elif action == "media":
        await admin_handlers.cb_admin_media(callback, permissions, media_repo)
    elif action == "broadcast":
        await admin_handlers.cb_admin_broadcast(callback, permissions, sessions)
    elif action == "logs":
        await admin_handlers.cb_admin_logs(callback, permissions, stats_repo)
    elif action == "trending":
        trending = await stats_repo.get_trending_shows(limit=10)
        lines = ["🔥 <b>TRENDING MANAGEMENT</b>\n"]
        for i, s in enumerate(trending, 1):
            lines.append(f"{i}. {escape_html(s.get('canonical_title', ''))}")
        builder = InlineKeyboardBuilder()
        builder.row(InlineKeyboardButton(text="🔙 Back", callback_data="sa:home"))
        await callback.message.edit_text("\n".join(lines), reply_markup=builder.as_markup(), parse_mode="HTML")
        await callback.answer()


# --- Interactive Admin / Super Admin Text Input Handler ---
@router.message(F.chat.type == ChatType.PRIVATE, F.text, ~F.text.startswith("/"))
async def handle_admin_inputs(
    message: Message,
    bot: Bot,
    sessions: SessionManager,
    permissions: PermissionService,
    source_manager: SourceManager,
    stats_repo: StatisticsRepository,
    users_repo: UserRepository,
    broadcast_service: BroadcastService,
) -> None:
    session = await sessions.get(message.from_user.id)
    mode = session.awaiting_input
    if not mode:
        raise SkipHandler()

    session.awaiting_input = None
    await sessions.save(session)
    text = message.text.strip()

    if mode == "sa_add_source" and permissions.is_super_admin(message.from_user.id):
        parts = [p.strip() for p in text.split("|")]
        target: str | int = int(parts[0]) if parts[0].lstrip("-").isdigit() else parts[0]
        display_name = parts[1] if len(parts) > 1 else None
        src_type = parts[2] if len(parts) > 2 else "channel"
        ok, msg, _ = await source_manager.verify_and_add_source(
            bot=bot,
            chat_identifier=target,
            source_type=src_type,
            display_name=display_name,
            added_by=message.from_user.id,
        )
        await message.answer(msg, parse_mode="HTML")
        return

    if mode == "sa_add_fj" and permissions.is_super_admin(message.from_user.id):
        parts = [p.strip() for p in text.split("|")]
        if len(parts) < 3:
            await message.answer("❌ Format: <code>channel_id | Title | https://t.me/link</code>", parse_mode="HTML")
            return
        cid = int(parts[0])
        await stats_repo.add_force_join_channel(cid, parts[1], parts[2])
        await message.answer(f"✅ Force-join channel <b>{escape_html(parts[1])}</b> added.", parse_mode="HTML")
        return

    if mode == "sa_add_admin" and permissions.is_super_admin(message.from_user.id):
        if not text.isdigit():
            await message.answer("❌ Please send a valid numeric Telegram User ID.")
            return
        uid = int(text)
        await users_repo.upsert_admin(uid, ["view_statistics", "manage_media"], added_by=message.from_user.id)
        await message.answer(f"✅ User <code>{uid}</code> added as Admin.", parse_mode="HTML")
        return

    if mode == "adm_ban_toggle" and await permissions.has_permission(message.from_user.id, "ban_users"):
        parts = text.split()
        if len(parts) == 2 and parts[0].lower() in ("ban", "unban") and parts[1].isdigit():
            banned = parts[0].lower() == "ban"
            await users_repo.set_ban(int(parts[1]), banned)
            await message.answer(f"✅ User <code>{parts[1]}</code> {'banned' if banned else 'unbanned'}.", parse_mode="HTML")
        else:
            await message.answer("❌ Use: <code>ban 123456</code> or <code>unban 123456</code>", parse_mode="HTML")
        return

    if mode == "broadcast_text" and await permissions.has_permission(message.from_user.id, "broadcast"):
        await message.answer("📢 Broadcasting message...")
        res = await broadcast_service.broadcast_text(bot, text, include_groups=False)
        await message.answer(
            f"✅ Broadcast complete!\nTotal: {res.total} • Sent: {res.sent} • Failed: {res.failed}"
        )


# --- Automatic Channel Post Indexing ---
_warned_chats: dict = {}


async def _notify_admins(bot: Bot, text: str) -> None:
    for admin_id in get_settings().super_admin_ids:
        try:
            await bot.send_message(admin_id, text, parse_mode="HTML")
        except Exception:
            pass


@router.channel_post(F.document | F.video)
async def handle_channel_post_indexing(
    message: Message,
    bot: Bot,
    sources_repo: SourceRepository,
    indexing_service: IndexingService,
) -> None:
    import time as _time

    logger = get_logger("channel_index")
    source = await sources_repo.get_source(message.chat.id)
    if not source or not source.get("enabled"):
        # Tell the admin (at most once per hour per chat) why a forwarded file was ignored.
        now = _time.time()
        if now - _warned_chats.get(message.chat.id, 0) > 3600:
            _warned_chats[message.chat.id] = now
            logger.warning("channel_post_ignored", chat_id=message.chat.id)
            await _notify_admins(
                bot,
                f"⚠️ File aayi par index nahi hui: channel <code>{message.chat.id}</code> "
                f"({escape_html(message.chat.title or '')}) Sources me add/enabled nahi hai.",
            )
        return

    media_obj = message.document or message.video
    if not media_obj:
        return

    filename = getattr(media_obj, "file_name", None) or f"media_{message.message_id}.mkv"
    try:
        doc, created = await indexing_service.index_media_payload(
            filename=filename,
            telegram_file_id=media_obj.file_id,
            telegram_file_unique_id=media_obj.file_unique_id,
            file_size=getattr(media_obj, "file_size", 0) or 0,
            source_id=message.chat.id,
            source_message_id=message.message_id,
            caption=message.caption,
        )
    except Exception as exc:
        logger.error("live_index_failed", chat_id=message.chat.id, msg_id=message.message_id, error=str(exc))
        await _notify_admins(
            bot,
            f"❌ Live index fail: <code>{escape_html(filename[:80])}</code>\n<code>{escape_html(str(exc)[:200])}</code>",
        )
        return
    logger.info("live_indexed", title=doc.get("title"), season=doc.get("season_number"),
                episode=doc.get("episode_number"), new=created)
    if created:
        await sources_repo.update_sync_progress(message.chat.id, message.message_id, increment_count=1)
