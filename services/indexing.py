"""Automatic and bulk media indexing service with composite episodic identity."""

import asyncio
from typing import Any, Dict, Optional
from database.episodes import EpisodeRepository
from database.media import MediaRepository
from database.seasons import SeasonRepository
from database.shows import ShowRepository
from database.sources import SourceRepository
from database.statistics import StatisticsRepository
from services.metadata_extractor import extract_metadata
from utils.logger import get_logger

logger = get_logger(__name__)


class IndexingService:
    def __init__(
        self,
        shows_repo: ShowRepository,
        seasons_repo: SeasonRepository,
        episodes_repo: EpisodeRepository,
        media_repo: MediaRepository,
        sources_repo: SourceRepository,
        stats_repo: StatisticsRepository,
    ):
        self.shows_repo = shows_repo
        self.seasons_repo = seasons_repo
        self.episodes_repo = episodes_repo
        self.media_repo = media_repo
        self.sources_repo = sources_repo
        self.stats_repo = stats_repo

    async def index_media_payload(
        self,
        filename: str,
        telegram_file_id: str,
        telegram_file_unique_id: Optional[str] = None,
        file_size: int = 0,
        source_id: Optional[int] = None,
        source_message_id: Optional[int] = None,
        caption: Optional[str] = None,
    ) -> tuple[Dict[str, Any], bool]:
        """Extract metadata, classify show/season/episode, and store media record."""
        meta = extract_metadata(filename, caption=caption)

        show = await self.shows_repo.upsert_show(
            canonical_title=meta.title,
            normalized_title=meta.normalized_title,
            category=meta.category,
            year=meta.year,
            part_label=meta.part_label,
        )
        show_id = show["show_id"]

        season_id: Optional[str] = None
        if meta.season_number is not None:
            season = await self.seasons_repo.upsert_season(
                show_id=show_id,
                season_number=meta.season_number,
            )
            season_id = season["season_id"]
            await self.shows_repo.add_season_to_show(show_id, meta.season_number)

        media_doc, created = await self.media_repo.upsert_media(
            {
                "show_id": show_id,
                "season_number": meta.season_number,
                "episode_number": meta.episode_number,
                "part_label": meta.part_label,
                "part_number": meta.part_number,
                "title": meta.title,
                "normalized_title": meta.normalized_title,
                "original_filename": filename,
                "category": meta.category,
                "year": meta.year,
                "language": meta.language,
                "quality": meta.quality,
                "release_type": meta.release_type,
                "file_size": file_size,
                "file_format": meta.file_format,
                "telegram_file_id": telegram_file_id,
                "telegram_file_unique_id": telegram_file_unique_id,
                "source_id": source_id,
                "source_message_id": source_message_id,
                "metadata_confidence": meta.metadata_confidence,
                "is_unclassified": meta.is_unclassified,
            }
        )

        if meta.season_number is not None and meta.episode_number is not None and season_id is not None:
            await self.seasons_repo.add_episode_to_season(show_id, meta.season_number, meta.episode_number)
            await self.episodes_repo.upsert_episode(
                show_id=show_id,
                season_id=season_id,
                season_number=meta.season_number,
                episode_number=meta.episode_number,
                media_id=media_doc["media_id"],
            )

        return media_doc, created

    async def bulk_index_with_pyrogram(
        self,
        pyrogram_client: Any,
        source_id: int,
        resume_from_msg_id: int = 0,
    ) -> Dict[str, Any]:
        """Bulk-index historical media messages from an authorized source via Pyrogram."""
        job = await self.stats_repo.create_indexing_job(source_id=source_id, job_type="bulk")
        processed = 0
        indexed = 0
        duplicates = 0
        errors = 0
        last_msg_id = resume_from_msg_id

        try:
            async for msg in pyrogram_client.get_chat_history(source_id):
                if resume_from_msg_id and msg.id <= resume_from_msg_id:
                    continue
                media_obj = msg.document or msg.video
                if not media_obj:
                    continue
                processed += 1
                last_msg_id = max(last_msg_id, msg.id)
                filename = getattr(media_obj, "file_name", None) or f"media_{msg.id}.mkv"
                try:
                    _, created = await self.index_media_payload(
                        filename=filename,
                        telegram_file_id=media_obj.file_id,
                        telegram_file_unique_id=media_obj.file_unique_id,
                        file_size=getattr(media_obj, "file_size", 0) or 0,
                        source_id=source_id,
                        source_message_id=msg.id,
                        caption=msg.caption,
                    )
                    if created:
                        indexed += 1
                    else:
                        duplicates += 1
                except Exception as exc:
                    errors += 1
                    logger.warning("bulk_index_item_error", msg_id=msg.id, error=str(exc))

                if processed % 25 == 0:
                    await self.stats_repo.update_indexing_job(
                        job["job_id"],
                        {
                            "processed": processed,
                            "indexed": indexed,
                            "duplicates": duplicates,
                            "errors": errors,
                            "last_message_id": last_msg_id,
                        },
                    )
                    await asyncio.sleep(0.05)

            await self.sources_repo.update_sync_progress(source_id, last_msg_id, increment_count=indexed)
            await self.stats_repo.update_indexing_job(
                job["job_id"],
                {
                    "status": "completed",
                    "processed": processed,
                    "indexed": indexed,
                    "duplicates": duplicates,
                    "errors": errors,
                    "last_message_id": last_msg_id,
                },
            )
        except Exception as exc:
            logger.error("bulk_index_failed", source_id=source_id, error=str(exc))
            await self.stats_repo.update_indexing_job(
                job["job_id"],
                {"status": "interrupted", "processed": processed, "indexed": indexed, "errors": errors + 1},
            )

        return {
            "job_id": job["job_id"],
            "processed": processed,
            "indexed": indexed,
            "duplicates": duplicates,
            "errors": errors,
        }
