"""Super admin: edit the /start welcome message from the bot."""

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from services.permissions import PermissionService
from utils.helpers import utc_now

router = Router(name="welcome_admin")


class WelcomeEdit(StatesGroup):
    waiting = State()


def _kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="♻️ Default message par wapas", callback_data="sa:welcome_reset")],
            [InlineKeyboardButton(text="🔙 Back", callback_data="sa:home")],
        ]
    )


@router.callback_query(F.data == "sa:welcome")
async def cb_welcome(callback: CallbackQuery, permissions: PermissionService, state: FSMContext) -> None:
    if not permissions.is_super_admin(callback.from_user.id):
        await callback.answer("Only super admin.", show_alert=True)
        return
    await state.set_state(WelcomeEdit.waiting)
    await callback.message.edit_text(
        "✏️ <b>Welcome Message Edit</b>\n\n"
        "Ab naya welcome message bhejo. Formatting (bold, italic, code) jo Telegram mein "
        "select karke lagaoge woh save ho jayegi.\n\n/cancel se band karo.",
        reply_markup=_kb(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data == "sa:welcome_reset")
async def cb_welcome_reset(callback: CallbackQuery, permissions: PermissionService, state: FSMContext, db) -> None:
    if not permissions.is_super_admin(callback.from_user.id):
        await callback.answer("Only super admin.", show_alert=True)
        return
    await db.bot_texts.delete_one({"_id": "welcome"})
    await state.clear()
    await callback.answer("Default welcome message wapas laga diya.", show_alert=True)


@router.message(WelcomeEdit.waiting, F.text)
async def msg_welcome_save(message: Message, permissions: PermissionService, state: FSMContext, db) -> None:
    if not permissions.is_super_admin(message.from_user.id):
        await state.clear()
        return
    if message.text.startswith("/"):
        await state.clear()
        await message.answer("Cancel ho gaya.")
        return
    await db.bot_texts.update_one(
        {"_id": "welcome"},
        {"$set": {"text": message.html_text, "updated_at": utc_now()}},
        upsert=True,
    )
    await state.clear()
    await message.answer("✅ Welcome message save ho gaya. Preview:")
    await message.answer(message.html_text, parse_mode="HTML")