"""Super-admin trigger for historical (bulk) indexing via Pyrogram.

Registered BEFORE handlers.super_admin in bot.py so that the "sa:bulk_index"
callback is handled here instead of by the info-only handler.
"""

import asyncio
from typing import Any, Optional, Set

from aiogram import F, Bot, Router
from aiogram.types import CallbackQuery, InlineKeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder

from database.sources import SourceRepository
from services.indexing import IndexingService
from services.permissions import PermissionService
from utils.logger import get_logger

router = Router(name="bulk_index")
logger = get_logger("bulk_index")

_running: Set[int] = set()
_tasks: Set[asyncio.Task] = set()


async def _run_bulk(
    bot: Bot,
    chat_id: int,
    indexing_service: IndexingService,
    pyro_client: Any,
    source_id: int,
    title: str,
) -> None:
    try:
        result = await indexing_service.bulk_index_with_pyrogram(pyro_client, source_id)
        text = (
            f"📚 <b>Bulk indexing finished</b>\n"
            f"Source: <b>{title}</b>\n"
            f"Processed: <b>{result['processed']}</b>\n"
            f"Indexed (new): <b>{result['indexed']}</b>\n"
            f"Duplicates: <b>{result['duplicates']}</b>\n"
            f"Errors: <b>{result['errors']}</b>\n\n"
            "If Processed is 0, the indexing account is probably not a member "
            "of this source, or the run was interrupted (check logs)."
        )
    except Exception as exc:  # defensive: service already catches most errors
        logger.error("bulk_run_failed", source_id=source_id, error=str(exc))
        text = f"❌ Bulk indexing failed for <b>{title}</b>: <code>{exc}</code>"
    finally:
        _running.discard(source_id)

    try:
        await bot.send_message(chat_id, text)
    except Exception as exc:
        logger.warning("bulk_notify_failed", error=str(exc))


@router.callback_query(F.data == "sa:bulk_index")
async def cb_bulk_menu(
    callback: CallbackQuery,
    permissions: PermissionService,
    sources_repo: SourceRepository,
    pyro_client: Optional[Any] = None,
) -> None:
    if not permissions.is_super_admin(callback.from_user.id):
        await callback.answer("⛔ Restricted.", show_alert=True)
        return

    sources = await sources_repo.list_sources(enabled_only=True)
    builder = InlineKeyboardBuilder()

    if pyro_client is None:
        text = (
            "📚 <b>BULK &amp; AUTOMATIC INDEXING</b>\n\n"
            f"Active Sources: <b>{len(sources)}</b>\n"
            "• Live channel posts are indexed automatically as they arrive.\n"
            "• Historical bulk indexing is <b>not active</b>: set "
            "<code>PYROGRAM_SESSION_STRING</code> (and API_ID / API_HASH) and redeploy."
        )
    else:
        text = (
            "📚 <b>BULK &amp; AUTOMATIC INDEXING</b>\n\n"
            f"Active Sources: <b>{len(sources)}</b>\n"
            "• Live channel posts are indexed automatically as they arrive.\n"
            "• Tap a source below to index its full history (runs in background).\n"
            "• The indexing account must be a member of that source."
        )
        for src in sources:
            sid = src["source_id"]
            title = str(src.get("title") or sid)
            mark = " ⏳" if sid in _running else ""
            builder.row(
                InlineKeyboardButton(
                    text=f"📥 {title}{mark}"[:60],
                    callback_data=f"sa:bulk_run:{sid}",
                )
            )

    builder.row(InlineKeyboardButton(text="🔙 Back", callback_data="sa:sources"))
    await callback.message.edit_text(text, reply_markup=builder.as_markup(), parse_mode="HTML")
    await callback.answer()


@router.callback_query(F.data.startswith("sa:bulk_run:"))
async def cb_bulk_run(
    callback: CallbackQuery,
    permissions: PermissionService,
    sources_repo: SourceRepository,
    indexing_service: IndexingService,
    pyro_client: Optional[Any] = None,
) -> None:
    if not permissions.is_super_admin(callback.from_user.id):
        await callback.answer("⛔ Restricted.", show_alert=True)
        return
    if pyro_client is None:
        await callback.answer("Pyrogram session is not configured.", show_alert=True)
        return

    source_id = int(callback.data.split(":")[-1])
    if source_id in _running:
        await callback.answer("Already running for this source.", show_alert=True)
        return

    title = str(source_id)
    for src in await sources_repo.list_sources(enabled_only=False):
        if src.get("source_id") == source_id:
            title = str(src.get("title") or source_id)
            break

    _running.add(source_id)
    task = asyncio.create_task(
        _run_bulk(callback.bot, callback.from_user.id, indexing_service, pyro_client, source_id, title)
    )
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)

    await callback.answer("Bulk indexing started in background.", show_alert=True)
