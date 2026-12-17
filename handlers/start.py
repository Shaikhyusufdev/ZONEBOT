"""Start, Home, Help, and Back navigation handlers."""

from aiogram import F, Router
from aiogram.filters import CommandStart, Command
from aiogram.types import CallbackQuery, Message

from keyboards.user import back_home_keyboard, main_menu_keyboard
from services.permissions import PermissionService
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