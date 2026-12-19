"""Super-admin maintenance commands (work from the phone).

/fixdb          -> dry run: shows how many records would be fixed
/fixdb apply    -> fixes old records (quality, language, season/episode, merges split shows)
/recent         -> last 10 indexed files (to check that a forwarded file was indexed)
"""

import asyncio
from typing import Any, Set

from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

from database.shows import ShowRepository
from handlers import bulk_index
from services.metadata_fix import fix_all
from services.permissions import PermissionService
from utils.helpers import escape_html
from utils.logger import get_logger

router = Router(name="maintenance")
logger = get_logger("maintenance")

_tasks: Set[asyncio.Task] = set()
_running = False


async def cancel_all() -> None:
    for t in list(_tasks):
        t.cancel()
    if _tasks:
        await asyncio.gather(*list(_tasks), return_exceptions=True)


async def _run(message: Message, db: Any, shows_repo: ShowRepository, apply: bool) -> None:
    global _running
    _running = True
    try:
        async def progress(text: str) -> None:
            try:
                await message.answer(text)
            except Exception:
                pass

        res = await fix_all(db, shows_repo, apply, progress=progress)
        if apply:
            text = (
                "✅ <b>Library fixed</b>\n"
                f"Files checked: <b>{res['total']}</b>\n"
                f"Files corrected: <b>{res['changed']}</b>\n"
                f"Shows: <b>{res['shows_before']}</b> → <b>{res['shows_after']}</b> "
                f"(removed {res['shows_deleted']})\n"
                f"Seasons rebuilt: <b>{res['seasons']}</b> • Episodes rebuilt: <b>{res['episodes']}</b>"
            )
        else:
            text = (
                "🔍 <b>Dry run</b> (kuch change nahi hua)\n"
                f"Files checked: <b>{res['total']}</b>\n"
                f"Files jo fix honge: <b>{res['changed']}</b>\n"
                f"Shows abhi: <b>{res['shows_before']}</b> → fix ke baad lagbhag <b>{res['titles']}</b>\n\n"
                "Asli fix ke liye: <code>/fixdb apply</code>"
            )
        await message.answer(text, parse_mode="HTML")
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.error("fixdb_failed", error=str(exc))
        await message.answer(f"❌ fixdb failed: <code>{escape_html(str(exc))}</code>", parse_mode="HTML")
    finally:
        _running = False


@router.message(Command("fixdb"))
async def cmd_fixdb(
    message: Message,
    command: CommandObject,
    permissions: PermissionService,
    shows_repo: ShowRepository,
    db,
) -> None:
    if not permissions.is_super_admin(message.from_user.id):
        return
    if _running:
        await message.answer("⏳ fixdb pehle se chal raha hai, thoda ruko.")
        return
    args = (command.args or "").lower().split()
    apply = "apply" in args
    if apply and bulk_index._running and "force" not in args:
        await message.answer(
            "⚠️ Bulk indexing chal rahi hai. Usko khatam hone do ya ye likho: <code>/fixdb apply force</code>",
            parse_mode="HTML",
        )
        return
    await message.answer("🔧 Shuru ho gaya..." if apply else "🔍 Dry run shuru...")
    task = asyncio.create_task(_run(message, db, shows_repo, apply))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


@router.message(Command("recent"))
async def cmd_recent(message: Message, permissions: PermissionService, db) -> None:
    uid = message.from_user.id
    if not (permissions.is_super_admin(uid) or await permissions.is_admin(uid)):
        return
    docs = await db.media.find({}).sort("date_added", -1).limit(10).to_list(length=10)
    if not docs:
        await message.answer("Abhi koi file index nahi hui.")
        return
    lines = ["🕒 <b>Last indexed files</b>\n"]
    for d in docs:
        s, e = d.get("season_number"), d.get("episode_number")
        se = (f"S{s}" if s is not None else "") + (f"E{e}" if e is not None else "")
        added = d.get("date_added")
        when = added.strftime("%d %b %H:%M") if hasattr(added, "strftime") else "-"
        lines.append(
            f"• <b>{escape_html(d.get('title', '?'))}</b> {se} • {escape_html(str(d.get('quality')))} • "
            f"{escape_html(str(d.get('language')))}\n"
            f"  <code>{escape_html((d.get('original_filename') or '')[:60])}</code>\n  {when} UTC"
        )
    await message.answer("\n".join(lines), parse_mode="HTML")
