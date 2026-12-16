"""ZONENOXBOT main application entry point."""

import asyncio
import os

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiohttp import web

from config import get_settings
from database.connection import db_manager
from database.episodes import EpisodeRepository
from database.media import MediaRepository
from database.seasons import SeasonRepository
from database.shows import ShowRepository
from database.sources import SourceRepository
from database.statistics import StatisticsRepository
from database.users import UserRepository
from handlers import (
    account,
    admin,
    bulk_index,
    delivery,
    episodes,
    filters,
    group_search,
    media_details,
    search,
    seasons,
    start,
    super_admin,
    trending,
)
from middlewares.auth import AuthMiddleware
from middlewares.logging import LoggingMiddleware
from middlewares.rate_limit import RateLimitMiddleware
from services.broadcast import BroadcastService
from services.delivery import DeliveryService
from services.force_join import ForceJoinService
from services.indexing import IndexingService
from services.permissions import PermissionService
from services.search_engine import SearchEngine
from services.source_manager import SourceManager
from utils.logger import get_logger, setup_logging
from utils.session import SessionManager


async def start_health_server() -> web.AppRunner:
    """Tiny HTTP server so Render's free Web Service detects an open port
    and UptimeRobot has something to ping."""

    async def health(_request: web.Request) -> web.Response:
        return web.Response(text="OK")

    app = web.Application()
    # add_get also registers HEAD automatically (UptimeRobot may use HEAD).
    app.router.add_get("/", health)
    app.router.add_get("/health", health)

    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", "10000"))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    return runner


async def main() -> None:
    settings = get_settings()
    setup_logging(settings.log_level)
    logger = get_logger("bot")

    # Start the health server FIRST so Render finds the port quickly.
    health_runner = await start_health_server()
    logger.info("health_server_started", port=int(os.environ.get("PORT", "10000")))

    if not settings.bot_token:
        raise RuntimeError("BOT_TOKEN is not set. Please configure .env before starting ZONENOXBOT.")

    await db_manager.connect()
    db = db_manager.db
    redis_client = db_manager.redis

    # Optional Pyrogram user client for historical bulk indexing
    pyro_client = None
    if settings.pyrogram_session_string:
        try:
            from pyrogram import Client as PyroClient  # imported lazily (needs a running loop)

            pyro_client = PyroClient(
                "indexer",
                api_id=int(os.environ["API_ID"]),
                api_hash=os.environ["API_HASH"],
                session_string=settings.pyrogram_session_string,
                in_memory=True,
            )
            await pyro_client.start()
            # Warm the peer cache so source channels can be resolved by ID.
            async for _ in pyro_client.get_dialogs():
                pass
            logger.info("pyrogram_indexer_started")
        except Exception as exc:
            logger.error("pyrogram_indexer_failed", error=str(exc))
            pyro_client = None

    # Repositories
    users_repo = UserRepository(db)
    shows_repo = ShowRepository(db)
    seasons_repo = SeasonRepository(db)
    episodes_repo = EpisodeRepository(db)
    media_repo = MediaRepository(db)
    sources_repo = SourceRepository(db)
    stats_repo = StatisticsRepository(db)

    # Services
    sessions = SessionManager(redis_client=redis_client, ttl_seconds=settings.session_ttl_seconds)
    permissions = PermissionService(users_repo=users_repo)
    force_join = ForceJoinService(stats_repo=stats_repo)
    search_engine = SearchEngine(
        shows_repo=shows_repo,
        seasons_repo=seasons_repo,
        media_repo=media_repo,
        redis_client=redis_client,
        cache_ttl=settings.search_cache_ttl_seconds,
    )
    delivery_service = DeliveryService(
        media_repo=media_repo,
        users_repo=users_repo,
        stats_repo=stats_repo,
        redis_client=redis_client,
    )
    source_manager = SourceManager(sources_repo=sources_repo)
    indexing_service = IndexingService(
        shows_repo=shows_repo,
        seasons_repo=seasons_repo,
        episodes_repo=episodes_repo,
        media_repo=media_repo,
        sources_repo=sources_repo,
        stats_repo=stats_repo,
    )
    broadcast_service = BroadcastService(users_repo=users_repo, stats_repo=stats_repo)

    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher()

    # Dependency injection workflow data
    dp.workflow_data.update(
        {
            "users_repo": users_repo,
            "shows_repo": shows_repo,
            "seasons_repo": seasons_repo,
            "episodes_repo": episodes_repo,
            "media_repo": media_repo,
            "sources_repo": sources_repo,
            "stats_repo": stats_repo,
            "sessions": sessions,
            "permissions": permissions,
            "force_join": force_join,
            "search_engine": search_engine,
            "delivery_service": delivery_service,
            "source_manager": source_manager,
            "indexing_service": indexing_service,
            "broadcast_service": broadcast_service,
            "pyro_client": pyro_client,
        }
    )

    # Middlewares
    dp.update.middleware(LoggingMiddleware())
    dp.update.middleware(AuthMiddleware(users_repo=users_repo, stats_repo=stats_repo))
    dp.update.middleware(RateLimitMiddleware(redis_client=redis_client))

    # Routers (order matters for text catch-alls)
    dp.include_routers(
        start.router,
        account.router,
        trending.router,
        admin.router,
        bulk_index.router,  # must be before super_admin (overrides sa:bulk_index)
        super_admin.router,
        seasons.router,
        episodes.router,
        filters.router,
        media_details.router,
        delivery.router,
        group_search.router,
        search.router,
    )

    logger.info("zonenoxbot_starting", username=settings.bot_username)
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        await bot.session.close()
        if pyro_client is not None:
            try:
                await pyro_client.stop()
            except Exception:
                pass
        await db_manager.close()
        await health_runner.cleanup()
        logger.info("zonenoxbot_stopped")


if __name__ == "__main__":
    asyncio.run(main())
