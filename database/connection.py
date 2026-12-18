"""MongoDB (Motor) and Redis async connection manager and index setup."""

from typing import Optional
from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorDatabase
from pymongo import ASCENDING, DESCENDING, TEXT
import redis.asyncio as aioredis

from config import get_settings
from utils.logger import get_logger

logger = get_logger(__name__)

COLLECTIONS = (
    "users",
    "admins",
    "media",
    "shows",
    "seasons",
    "episodes",
    "sources",
    "force_join",
    "groups",
    "downloads",
    "searches",
    "broadcasts",
    "bot_settings",
    "activity_logs",
    "indexing_jobs",
    "title_aliases",
)


class DatabaseManager:
    def __init__(self) -> None:
        self.mongo_client: Optional[AsyncIOMotorClient] = None
        self.db: Optional[AsyncIOMotorDatabase] = None
        self.redis: Optional[aioredis.Redis] = None

    async def connect(self) -> None:
        settings = get_settings()
        self.mongo_client = AsyncIOMotorClient(
            settings.mongo_uri,
            serverSelectionTimeoutMS=5000,
            maxPoolSize=50,
            minPoolSize=5,
        )
        self.db = self.mongo_client[settings.mongo_db_name]
        await self.mongo_client.admin.command("ping")
        logger.info("mongodb_connected", db=settings.mongo_db_name)

        try:
            self.redis = aioredis.from_url(
                settings.redis_url,
                encoding="utf-8",
                decode_responses=True,
            )
            await self.redis.ping()
            logger.info("redis_connected")
        except Exception as exc:
            logger.warning("redis_connection_failed", error=str(exc))
            self.redis = None

        await self.ensure_indexes()

    async def close(self) -> None:
        if self.redis is not None:
            await self.redis.aclose()
            self.redis = None
        if self.mongo_client is not None:
            self.mongo_client.close()
            self.mongo_client = None

    async def ensure_indexes(self) -> None:
        if self.db is None:
            return

        # 1. users
        await self.db.users.create_index([("user_id", ASCENDING)], unique=True)
        await self.db.users.create_index([("is_banned", ASCENDING)])
        await self.db.users.create_index([("joined_at", DESCENDING)])

        # 2. admins
        await self.db.admins.create_index([("user_id", ASCENDING)], unique=True)
        await self.db.admins.create_index([("status", ASCENDING)])

        # 3. shows
        await self.db.shows.create_index([("show_id", ASCENDING)], unique=True)
        await self.db.shows.create_index([("canonical_title", ASCENDING)])
        await self.db.shows.create_index([("normalized_title", ASCENDING)])
        await self.db.shows.create_index([("aliases", ASCENDING)])
        await self.db.shows.create_index([("category", ASCENDING)])
        await self.db.shows.create_index(
            [("canonical_title", TEXT), ("normalized_title", TEXT), ("aliases", TEXT)],
            name="shows_text_idx",
        )

        # 4. seasons
        await self.db.seasons.create_index([("season_id", ASCENDING)], unique=True)
        await self.db.seasons.create_index(
            [("show_id", ASCENDING), ("season_number", ASCENDING)],
            unique=True,
        )

        # 5. episodes
        await self.db.episodes.create_index([("episode_id", ASCENDING)], unique=True)
        await self.db.episodes.create_index(
            [("show_id", ASCENDING), ("season_number", ASCENDING), ("episode_number", ASCENDING)],
            unique=True,
            name="episodes_show_season_ep_idx",
        )

        # 6. media
        await self.db.media.create_index([("media_id", ASCENDING)], unique=True)
        await self.db.media.create_index([("title", ASCENDING)])
        await self.db.media.create_index([("normalized_title", ASCENDING)])
        await self.db.media.create_index([("show_id", ASCENDING)])
        await self.db.media.create_index([("season_number", ASCENDING)])
        await self.db.media.create_index([("episode_number", ASCENDING)])
        await self.db.media.create_index([("language", ASCENDING)])
        await self.db.media.create_index([("quality", ASCENDING)])
        await self.db.media.create_index([("year", ASCENDING)])
        await self.db.media.create_index([("category", ASCENDING)])
        await self.db.media.create_index([("file_format", ASCENDING)])
        await self.db.media.create_index([("telegram_file_id", ASCENDING)])
        await self.db.media.create_index([("telegram_file_unique_id", ASCENDING)])
        await self.db.media.create_index([("source_ids", ASCENDING)])
        await self.db.media.create_index([("availability_status", ASCENDING)])
        await self.db.media.create_index(
            [("show_id", ASCENDING), ("season_number", ASCENDING), ("episode_number", ASCENDING)],
            name="media_show_season_ep_idx",
        )
        # The text index must ignore the `language` field (values like "Hindi"
        # are not valid MongoDB text-search languages and make inserts fail).
        _media_text_opts = {"default_language": "none", "language_override": "text_lang_unused"}
        _info = await self.db.media.index_information()
        _existing = _info.get("media_text_idx")
        if _existing and _existing.get("language_override") != _media_text_opts["language_override"]:
            await self.db.media.drop_index("media_text_idx")
        await self.db.media.create_index(
            [("title", TEXT), ("normalized_title", TEXT), ("original_filename", TEXT)],
            name="media_text_idx",
            **_media_text_opts,
        )
        await self.db.media.create_index([("languages", ASCENDING)])
        # One-time backfill for older docs that only have the `language` string.
        await self.db.media.update_many(
            {"languages": {"$exists": False}},
            [
                {
                    "$set": {
                        "languages": {
                            "$cond": [
                                {"$in": [{"$ifNull": ["$language", "Unknown"]}, ["", "Unknown"]]},
                                [],
                                [{"$ifNull": ["$language", "Unknown"]}],
                            ]
                        }
                    }
                }
            ],
        )

        # 7. sources
        await self.db.sources.create_index([("source_id", ASCENDING)], unique=True)
        await self.db.sources.create_index([("enabled", ASCENDING)])

        # 8. force_join
        await self.db.force_join.create_index([("channel_id", ASCENDING)], unique=True)

        # 9. groups
        await self.db.groups.create_index([("chat_id", ASCENDING)], unique=True)

        # 10. downloads
        await self.db.downloads.create_index([("user_id", ASCENDING), ("downloaded_at", DESCENDING)])
        await self.db.downloads.create_index([("media_id", ASCENDING)])

        # 11. searches
        await self.db.searches.create_index([("searched_at", DESCENDING)])
        await self.db.searches.create_index([("normalized_query", ASCENDING)])

        # 12. broadcasts
        await self.db.broadcasts.create_index([("created_at", DESCENDING)])

        # 13. bot_settings
        await self.db.bot_settings.create_index([("key", ASCENDING)], unique=True)

        # 14. activity_logs
        await self.db.activity_logs.create_index([("created_at", DESCENDING)])
        await self.db.activity_logs.create_index([("actor_id", ASCENDING)])

        # 15. indexing_jobs
        await self.db.indexing_jobs.create_index([("job_id", ASCENDING)], unique=True)
        await self.db.indexing_jobs.create_index([("source_id", ASCENDING), ("status", ASCENDING)])

        # 16. title_aliases
        await self.db.title_aliases.create_index([("alias_normalized", ASCENDING)], unique=True)
        await self.db.title_aliases.create_index([("show_id", ASCENDING)])

        logger.info("mongodb_indexes_ensured", collections=len(COLLECTIONS))


db_manager = DatabaseManager()
