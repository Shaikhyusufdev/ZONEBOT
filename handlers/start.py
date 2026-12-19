"""Start, Home, Help, and Back navigation handlers."""

import base64
import binascii

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import CallbackQuery, Message

from config import get_settings
from database.shows import ShowRepository
from database.statistics import StatisticsRepository
from database.users import UserRepository
from handlers.search import execute_search_and_reply
from keyboards.user import back_home_keyboard, main_menu_keyboard
from services.force_join import ForceJoinService
from services.permissions import PermissionService
from services.search_engine import SearchEngine
from utils.session import SessionManager

router = Router(name="start")

WELCOME_TEXT = (
    "🎬 <b>WELCOME TO ZONENOXBOT</b>\n\n"
    "Your intelligent media search assistant!\n\n"
    "Search your favorite shows, seasons, episodes and movies from our indexed media library.\n\n"
    "💡 <i>Tip: Just type any show, season, or episode name like:</i>\n"
    "• <code>bigg boss season 20</code>\n"
    "• <code>bigg boss s20 ep1</code>\n"
    "• <code>mirzapur s2</code>\n"
    "• <code>kgf chapter 2</code>"
)


async def get_welcome_text(db) -> str:
    try:
        doc = await db.bot_texts.find_one({"_id": "welcome"})
        if doc and doc.get("text"):
            return doc["text"]
    except Exception:
        pass
    return WELCOME_TEXT


HELP_TEXT = (
    "❓ <b>ZONENOXBOT HELP GUIDE</b>\n\n"
    "🔍 <b>Natural Search:</b>\n"
    "Send any title, season, or episode directly in chat.\n"
    "Examples:\n"
    "• <code>bigg boss</code> → Browse all seasons\n"
    "• <code>bigg boss season 20</code> → All Season 20 episodes\n"
    "• <code>bigg boss s20 e01</code> → Exact Episode 1\n"
    "• <code>stranger things s4 e3 1080p</code> → Filtered version\n\n"
    "🎛 <b>Filters:</b>\n"
    "Combine Language, Year, Quality, Season, Episode, File Size, Format & Source.\n\n"
    "💎 <b>100% FREE:</b>\n"
    "All searches and downloads are completely free and unlimited."
)


def encode_query(text: str) -> str:
    """Search text -> deep-link payload (A-Z a-z 0-9 _ - only, max 64 chars)."""
    raw = base64.urlsafe_b64encode(text.strip().encode("utf-8")).decode("ascii").rstrip("=")
    return "s_" + raw


def decode_payload(payload: str) -> str:
    """Deep-link payload -> search text. 's_<base64>' or a plain slug like 'call_me_bae'."""
    payload = (payload or "").strip()
    if payload.startswith("s_"):
        body = payload[2:]
        try:
            return base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)).decode("utf-8").strip()
        except (binascii.Error, UnicodeDecodeError, ValueError):
            return ""
    return payload.replace("_", " ").replace("-", " ").strip()


@router.message(CommandStart(deep_link=True))
async def cmd_start_deeplink(
    message: Message,
    command: CommandObject,
    bot: Bot,
    sessions: SessionManager,
    search_engine: SearchEngine,
    force_join: ForceJoinService,
    users_repo: UserRepository,
    stats_repo: StatisticsRepository,
    shows_repo: ShowRepository,
    permissions: PermissionService,
    db,
) -> None:
    """t.me/<bot>?start=<payload>  -> run that search automatically."""
    query = decode_payload(command.args or "")
    if not query:
        await cmd_start(message, permissions, sessions, db)
        return

    session = await sessions.get(message.from_user.id)
    session.filters = {}
    session.selected_season = None
    session.selected_episode = None
    session.awaiting_input = None
    await sessions.save(session)

    await execute_search_and_reply(
        bot=bot,
        chat_id=message.chat.id,
        user_id=message.from_user.id,
        query=query,
        search_engine=search_engine,
        sessions=sessions,
        force_join=force_join,
        users_repo=users_repo,
        stats_repo=stats_repo,
        shows_repo=shows_repo,
        reply_to_message=message,
        page=1,
    )


@router.message(Command("link"))
async def cmd_link(message: Message, command: CommandObject, permissions: PermissionService) -> None:
    """Admin helper: /link call me bae  ->  shareable auto-search link."""
    uid = message.from_user.id
    if not (permissions.is_super_admin(uid) or await permissions.is_admin(uid)):
        return
    text = (command.args or "").strip()
    if not text:
        await message.answer("Use: <code>/link call me bae</code>", parse_mode="HTML")
        return
    payload = encode_query(text)
    if len(payload) > 64:
        await message.answer("❌ Text bahut lamba hai, chhota naam likho.")
        return
    username = get_settings().bot_username.lstrip("@")
    await message.answer(
        f"🔗 <b>Link for:</b> {text}\n\n<code>https://t.me/{username}?start={payload}</code>",
        parse_mode="HTML",
        disable_web_page_preview=True,
    )


@router.message(CommandStart())
async def cmd_start(
    message: Message,
    permissions: PermissionService,
    sessions: SessionManager,
    db,
) -> None:
    user_id = message.from_user.id
    session = await sessions.get(user_id)
    session.current_menu = "home"
    session.previous_menus.clear()
    session.awaiting_input = None
    await sessions.save(session)

    is_super = permissions.is_super_admin(user_id)
    is_adm = await permissions.is_admin(user_id)
    await message.answer(
        await get_welcome_text(db),
        reply_markup=main_menu_keyboard(is_admin=is_adm, is_super_admin=is_super),
        parse_mode="HTML",
    )


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    await message.answer(HELP_TEXT, reply_markup=back_home_keyboard(), parse_mode="HTML")


@router.callback_query(F.data == "nav:home")
async def cb_home(
    callback: CallbackQuery,
    permissions: PermissionService,
    sessions: SessionManager,
    db,
) -> None:
    user_id = callback.from_user.id
    session = await sessions.get(user_id)
    session.current_menu = "home"
    session.awaiting_input = None
    await sessions.save(session)

    is_super = permissions.is_super_admin(user_id)
    is_adm = await permissions.is_admin(user_id)
    await callback.message.edit_text(
        await get_welcome_text(db),
        reply_markup=main_menu_keyboard(is_admin=is_adm, is_super_admin=is_super),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data == "nav:help")
async def cb_help(callback: CallbackQuery) -> None:
    await callback.message.edit_text(HELP_TEXT, reply_markup=back_home_keyboard(), parse_mode="HTML")
    await callback.answer()


@router.callback_query(F.data == "nav:search_prompt")
async def cb_search_prompt(callback: CallbackQuery, sessions: SessionManager) -> None:
    session = await sessions.get(callback.from_user.id)
    session.awaiting_input = None
    await sessions.save(session)
    await callback.message.edit_text(
        "🔍 <b>Search Media</b>\n\n"
        "Send the name of a TV show, season, episode, or movie.\n\n"
        "Examples:\n"
        "• <code>bigg boss season 20</code>\n"
        "• <code>bigg boss s20 ep1</code>\n"
        "• <code>mirzapur s2</code>\n"
        "• <code>kgf chapter 2</code>",
        reply_markup=back_home_keyboard(),
        parse_mode="HTML",
    )
    await callback.answer()