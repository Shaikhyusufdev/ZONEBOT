"""Authorized file delivery callback handler."""

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery

from keyboards.user import force_join_keyboard
from services.delivery import DeliveryService
from services.force_join import ForceJoinService

router = Router(name="delivery")


@router.callback_query(F.data.startswith("deliver:"))
async def cb_deliver_file(
    callback: CallbackQuery,
    bot: Bot,
    force_join: ForceJoinService,
    delivery_service: DeliveryService,
) -> None:
    user_id = callback.from_user.id
    media_id = callback.data.split(":")[-1]

    fj = await force_join.check_user_membership(bot, user_id)
    if not fj.passed:
        await callback.message.answer(
            "🔒 <b>Join Required</b>\n\nPlease join the required channel(s) to download this file.",
            reply_markup=force_join_keyboard(fj.missing_channels, retry_callback=f"deliver:{media_id}"),
            parse_mode="HTML",
        )
        await callback.answer("Please join the required channels first.", show_alert=True)
        return

    await callback.answer("📥 Preparing your file...")
    res = await delivery_service.deliver_media(
        bot=bot,
        chat_id=callback.message.chat.id,
        user_id=user_id,
        media_id=media_id,
    )
    if not res.success:
        await callback.message.answer(res.message, parse_mode="HTML")
