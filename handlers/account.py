"""Free user account handler."""

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

from database.users import UserRepository
from keyboards.user import back_home_keyboard
from utils.helpers import format_date

router = Router(name="account")


def _format_account(user_id: int, db_user: dict | None) -> str:
    joined = format_date(db_user.get("joined_at")) if db_user else "Today"
    status = "Banned" if (db_user and db_user.get("is_banned")) else "Active"
    status_icon = "🔴" if status == "Banned" else "🟢"
    return (
        "👤 <b>MY ACCOUNT</b>\n\n"
        f"🆔 <b>User ID:</b> <code>{user_id}</code>\n"
        f"📅 <b>Joined:</b> {joined}\n"
        "💎 <b>Account Type:</b> FREE\n"
        "📥 <b>Downloads:</b> Unlimited\n"
        "🔍 <b>Searches:</b> Unlimited\n"
        f"{status_icon} <b>Status:</b> {status}"
    )


@router.message(Command("account"))
async def cmd_account(message: Message, users_repo: UserRepository) -> None:
    db_user = await users_repo.get_user(message.from_user.id)
    await message.answer(
        _format_account(message.from_user.id, db_user),
        reply_markup=back_home_keyboard(),
        parse_mode="HTML",
    )


@router.callback_query(F.data == "nav:account")
async def cb_account(callback: CallbackQuery, users_repo: UserRepository) -> None:
    db_user = await users_repo.get_user(callback.from_user.id)
    await callback.message.edit_text(
        _format_account(callback.from_user.id, db_user),
        reply_markup=back_home_keyboard(),
        parse_mode="HTML",
    )
    await callback.answer()
