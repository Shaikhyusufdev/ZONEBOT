from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery

from database.shows import ShowRepository
from database.statistics import StatisticsRepository
from database.users import UserRepository
from handlers.search import execute_search_and_reply
from services.force_join import ForceJoinService
from services.search_engine import SearchEngine
from utils.session import SessionManager

router = Router(name="quick_filters")
KEYS = {"l": "language", "q": "quality", "y": "year"}


@router.callback_query(F.data.startswith("qf:"))
async def cb_quick_filter(
    callback: CallbackQuery, bot: Bot, search_engine: SearchEngine, sessions: SessionManager,
    force_join: ForceJoinService, users_repo: UserRepository,
    stats_repo: StatisticsRepository, shows_repo: ShowRepository,
) -> None:
    session = await sessions.get(callback.from_user.id)
    if not session.original_query:
        await callback.answer("Session expired. Naya search karo.", show_alert=True)
        return
    parts = callback.data.split(":", 2)
    filters = dict(session.filters or {})
    if parts[1] == "clear":
        filters = {}
    else:
        key = KEYS.get(parts[1])
        if not key:
            await callback.answer()
            return
        val = int(parts[2]) if key == "year" else parts[2]
        if filters.get(key) == val:
            filters.pop(key, None)   # dobara click = filter hata do
        else:
            filters[key] = val
    session.filters = filters
    await sessions.save(session)
    await execute_search_and_reply(
        bot=bot, chat_id=callback.message.chat.id, user_id=callback.from_user.id,
        query=session.original_query, search_engine=search_engine, sessions=sessions,
        force_join=force_join, users_repo=users_repo, stats_repo=stats_repo,
        shows_repo=shows_repo, edit_message=callback.message, page=1,
    )
    await callback.answer()