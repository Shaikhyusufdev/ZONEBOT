"""Super-admin trigger for historical (bulk) indexing via Pyrogram.

Registered BEFORE handlers.super_admin in bot.py so that the "sa:bulk_index"
callback is handled here instead of by the info-only handler.

Crash-safe: every finished batch is checkpointed in `indexing_jobs`
(`oldest_message_id`). After a restart, `auto_resume_all()` continues each
unfinished source from that checkpoint.
"""

import asyncio
import os
from typing import Any, Dict, List, Optional, Set

from aiogram import F, Bot, Router
from aiogram.types import CallbackQuery, InlineKeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder

from database.sources import SourceRepository
from database.statistics import StatisticsRepository
from services.indexing import IndexingService
from services.permissions import PermissionService
from utils.logger import get_logger

router = Router(name="bulk_index")
logger = get_logger("bulk_index")

_running: Set[int] = set()
_tasks: Set[asyncio.Task] = set()
_task_by_source: Dict[int, asyncio.Task] = {}


def _admin_ids() -> List[int]:
    raw = os.environ.get("SUPER_ADMIN_IDS", "")
    for ch in "[]\"' ":
        raw = raw.replace(ch, "")
    ids: List[int] = []
    for part in raw.replace(";", ",").split(","):
        if part.lstrip("-").isdigit():
            ids.append(int(part))
    return ids


async def _run_bulk(
    bot: Bot,
    notify_ids: List[int],
    indexing_service: IndexingService,
    pyro_client: Any,
    source_id: int,
    title: str,
    offset_id: int,
) -> None:
    text = ""
    try:
        result = await indexing_service.bulk_index_with_pyrogram(
            pyro_client, source_id, offset_id=offset_id
        )
        text = (
            "📚 <b>Bulk indexing finished</b>\n"
            f"Source: <b>{title}</b>\n"
            f"Processed: <b>{result['processed']}</b>\n"
            f"Indexed (new): <b>{result['indexed']}</b>\n"
            f"Duplicates: <b>{result['duplicates']}</b>\n"
            f"Errors: <b>{result['errors']}</b>\n"
            f"Last checkpoint: message <code>{result['resume_offset_id']}</code>\n\n"
            "If the run was interrupted, it resumes from the checkpoint automatically "
            "after restart (or tap Resume in the Bulk menu)."
        )
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # defensive: service already catches most errors
        logger.error("bulk_run_failed", source_id=source_id, error=str(exc))
        text = f"❌ Bulk indexing failed for <b>{title}</b>: <code>{exc}</code>"
    finally:
        _running.discard(source_id)

    for chat_id in notify_ids:
        try:
            await bot.send_message(chat_id, text)
        except Exception as exc:
            logger.warning("bulk_notify_failed", chat_id=chat_id, error=str(exc))


def launch(
    bot: Bot,
    notify_ids: List[int],
    indexing_service: IndexingService,
    pyro_client: Any,
    source_id: int,
    title: str,
    offset_id: int = 0,
) -> bool:
    """Start a background bulk run. Returns False if one is already running."""
    if source_id in _running:
        return False
    _running.add(source_id)
    task = asyncio.create_task(
        _run_bulk(bot, notify_ids, indexing_service, pyro_client, source_id, title, offset_id)
    )
    _tasks.add(task)
    _task_by_source[source_id] = task
    task.add_done_callback(_tasks.discard)
    task.add_done_callback(lambda t, sid=source_id: _task_by_source.pop(sid, None) if _task_by_source.get(sid) is t else None)
    return True


async def cancel_all_bulk() -> None:
    """Call on shutdown BEFORE closing MongoDB / Pyrogram.

    Without this, a running bulk task keeps using the DB after it is closed
    and every item fails with 'Cannot use MongoClient after close'.
    The checkpoint is saved after every batch, so auto_resume_all() continues
    from there after the restart."""
    tasks = list(_tasks)
    for t in tasks:
        t.cancel()
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)
    _running.clear()


async def auto_resume_all(
    bot: Bot,
    indexing_service: IndexingService,
    pyro_client: Any,
    sources_repo: SourceRepository,
    stats_repo: StatisticsRepository,
) -> int:
    """Call once at startup: continue every unfinished bulk job from its checkpoint."""
    if pyro_client is None:
        return 0
    started = 0
    try:
        await stats_repo.mark_stale_running_jobs()
        for src in await sources_repo.list_sources(enabled_only=True):
            sid = src["source_id"]
            job = await stats_repo.get_resumable_bulk_job(sid)
            if not job or job.get("status") == "paused":
                continue  # paused by the admin: only the Resume button restarts it
            offset = int(job.get("oldest_message_id") or 0)
            title = str(src.get("title") or sid)
            if launch(bot, _admin_ids(), indexing_service, pyro_client, sid, title, offset):
                started += 1
                logger.info("bulk_auto_resume", source_id=sid, offset_id=offset)
    except Exception as exc:
        logger.error("bulk_auto_resume_failed", error=str(exc))
    return started


@router.callback_query(F.data == "sa:bulk_index")
async def cb_bulk_menu(
    callback: CallbackQuery,
    permissions: PermissionService,
    sources_repo: SourceRepository,
    stats_repo: StatisticsRepository,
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
            "• Tap a source to index its full history (background, resumable).\n"
            "• ▶️ = an unfinished run exists and will continue from its checkpoint.\n"
            "• The indexing account must be a member of that source."
        )
        for src in sources:
            sid = src["source_id"]
            title = str(src.get("title") or sid)
            if sid in _running:
                builder.row(
                    InlineKeyboardButton(text=f"⏳ {title} • Pause/Stop"[:60], callback_data=f"sa:bulk_ctl:{sid}")
                )
                continue
            job = await stats_repo.get_resumable_bulk_job(sid)
            if job and job.get("status") == "paused":
                label = f"⏸ Paused – Resume: {title}"
            else:
                label = f"▶️ Resume: {title}" if job else f"📥 {title}"
            builder.row(
                InlineKeyboardButton(text=label[:60], callback_data=f"sa:bulk_run:{sid}")
            )

    builder.row(InlineKeyboardButton(text="🔙 Back", callback_data="sa:sources"))
    await callback.message.edit_text(text, reply_markup=builder.as_markup(), parse_mode="HTML")
    await callback.answer()


@router.callback_query(F.data.startswith("sa:bulk_run:"))
async def cb_bulk_run(
    callback: CallbackQuery,
    permissions: PermissionService,
    sources_repo: SourceRepository,
    stats_repo: StatisticsRepository,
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
        await _show_ctl(callback, source_id)
        return

    title = str(source_id)
    for src in await sources_repo.list_sources(enabled_only=False):
        if src.get("source_id") == source_id:
            title = str(src.get("title") or source_id)
            break

    job = await stats_repo.get_resumable_bulk_job(source_id)
    offset = int(job.get("oldest_message_id") or 0) if job else 0

    launch(
        callback.bot,
        [callback.from_user.id],
        indexing_service,
        pyro_client,
        source_id,
        title,
        offset,
    )
    msg = "Resuming from checkpoint in background." if offset else "Bulk indexing started in background."
    await callback.answer(msg, show_alert=True)


async def _show_ctl(callback: CallbackQuery, source_id: int) -> None:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="⏸ Pause", callback_data=f"sa:bulk_pause:{source_id}"),
        InlineKeyboardButton(text="⏹ Stop", callback_data=f"sa:bulk_stop:{source_id}"),
    )
    builder.row(InlineKeyboardButton(text="🔙 Back", callback_data="sa:bulk_index"))
    text = (
        "⏳ <b>Bulk indexing is running</b>\n\n"
        "⏸ <b>Pause</b>: roka jayega, checkpoint save rahega. Bulk menu se Resume kar sakte ho "
        "(restart par apne aap resume NAHI hoga).\n"
        "⏹ <b>Stop</b>: poori tarah band, checkpoint bhi hat jayega (agli baar shuru se, duplicates skip honge)."
    )
    await callback.message.edit_text(text, reply_markup=builder.as_markup(), parse_mode="HTML")
    await callback.answer()


@router.callback_query(F.data.startswith("sa:bulk_ctl:"))
async def cb_bulk_ctl(callback: CallbackQuery, permissions: PermissionService) -> None:
    if not permissions.is_super_admin(callback.from_user.id):
        await callback.answer("⛔ Restricted.", show_alert=True)
        return
    source_id = int(callback.data.split(":")[-1])
    if source_id not in _running:
        await callback.answer("Ye source abhi chal nahi raha.", show_alert=True)
        return
    await _show_ctl(callback, source_id)


async def _halt(callback: CallbackQuery, stats_repo: StatisticsRepository, status: str) -> None:
    if not callback.from_user:
        return
    source_id = int(callback.data.split(":")[-1])
    task = _task_by_source.get(source_id)
    if task is not None:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    _running.discard(source_id)
    # cancel path saved status "interrupted" + checkpoint; now mark the admin's choice.
    await stats_repo.set_latest_bulk_status(source_id, status)
    if status == "stopped":
        await stats_repo.db.indexing_jobs.update_many(
            {"source_id": source_id, "job_type": "bulk"}, {"$set": {"oldest_message_id": 0}}
        )
    word = "⏸ Paused. Bulk menu se Resume kar sakte ho." if status == "paused" else "⏹ Stopped."
    await callback.message.edit_text(
        f"{word}\n\n/superadmin kholkar Bulk Index menu dekho.", parse_mode="HTML"
    )
    await callback.answer()


@router.callback_query(F.data.startswith("sa:bulk_pause:"))
async def cb_bulk_pause(
    callback: CallbackQuery, permissions: PermissionService, stats_repo: StatisticsRepository
) -> None:
    if not permissions.is_super_admin(callback.from_user.id):
        await callback.answer("⛔ Restricted.", show_alert=True)
        return
    await _halt(callback, stats_repo, "paused")


@router.callback_query(F.data.startswith("sa:bulk_stop:"))
async def cb_bulk_stop(
    callback: CallbackQuery, permissions: PermissionService, stats_repo: StatisticsRepository
) -> None:
    if not permissions.is_super_admin(callback.from_user.id):
        await callback.answer("⛔ Restricted.", show_alert=True)
        return
    await _halt(callback, stats_repo, "stopped")
