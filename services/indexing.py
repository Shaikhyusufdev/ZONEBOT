"""Automatic and bulk media indexing service with composite episodic identity.

Bulk indexing is fast (parallel workers), crash-safe (checkpoint after every
batch) and resumable (pass offset_id to continue where the last run stopped).
"""

import asyncio
import zlib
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

_LOCK_STRIPES = 256
import re as _re_mod

_GENERIC_NAME = _re_mod.compile(r"^media_\d+\.\w+$", _re_mod.IGNORECASE)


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
        # Same show -> same lock -> no duplicate-key races between parallel workers.
        self._locks = [asyncio.Lock() for _ in range(_LOCK_STRIPES)]
        # LIVE files (forwarded / posted to a source channel) have priority:
        # while any live file is being indexed, the bulk indexer waits.
        self._live_active = 0

    @staticmethod
    def _filename_from_caption(filename: str, caption: Optional[str]) -> str:
        """Videos often have NO file name (we then get 'media_123.mkv'). The caption usually
        holds the real name, so use its first line instead."""
        import re as _re

        if not _GENERIC_NAME.match(filename or "") or not caption:
            return filename
        first = next((ln.strip() for ln in caption.splitlines() if ln.strip()), "")
        first = _re.sub(r"[^\w\s\-\.\+\[\]\(\)&']", " ", first, flags=_re.UNICODE)
        first = _re.sub(r"\s+", " ", first).strip()
        if len(first) < 3:
            return filename
        ext = filename.rsplit(".", 1)[-1] if "." in filename else "mkv"
        return f"{first}.{ext}"

    def _lock_for(self, normalized_title: str) -> asyncio.Lock:
        key = zlib.crc32((normalized_title or "").encode("utf-8")) % _LOCK_STRIPES
        return self._locks[key]

    async def index_media_payload(
        self,
        filename: str,
        telegram_file_id: str,
        telegram_file_unique_id: Optional[str] = None,
        file_size: int = 0,
        source_id: Optional[int] = None,
        source_message_id: Optional[int] = None,
        caption: Optional[str] = None,
        _bulk: bool = False,
    ) -> tuple[Dict[str, Any], bool]:
        """Extract metadata, classify show/season/episode, and store media record.

        _bulk=True is used only by the bulk indexer. Everything else is a LIVE file
        (new forward/post) and goes first."""
        if _bulk:
            while self._live_active > 0:
                await asyncio.sleep(0.3)
            return await self._index_payload(
                filename, telegram_file_id, telegram_file_unique_id, file_size,
                source_id, source_message_id, caption,
            )
        self._live_active += 1
        try:
            return await self._index_payload(
                filename, telegram_file_id, telegram_file_unique_id, file_size,
                source_id, source_message_id, caption,
            )
        finally:
            self._live_active -= 1

    async def _index_payload(
        self,
        filename: str,
        telegram_file_id: str,
        telegram_file_unique_id: Optional[str],
        file_size: int,
        source_id: Optional[int],
        source_message_id: Optional[int],
        caption: Optional[str],
    ) -> tuple[Dict[str, Any], bool]:
        filename = self._filename_from_caption(filename, caption)
        meta = extract_metadata(filename, caption=caption)

        async with self._lock_for(meta.normalized_title):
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

            if (
                meta.season_number is not None
                and meta.episode_number is not None
                and season_id is not None
            ):
                await self.seasons_repo.add_episode_to_season(
                    show_id, meta.season_number, meta.episode_number
                )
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
        offset_id: int = 0,
        concurrency: int = 6,
        batch_size: int = 100,
    ) -> Dict[str, Any]:
        """Bulk-index a source channel, newest -> oldest.

        offset_id: resume point. Only messages OLDER than this id are read.
        The job document stores `oldest_message_id` after every batch; pass that
        value back as offset_id to continue after a restart.
        """
        from pyrogram.errors import FloodWait  # lazy: pyrogram is optional

        job = await self.stats_repo.create_indexing_job(source_id=source_id, job_type="bulk")
        counts = {"processed": 0, "indexed": 0, "duplicates": 0, "errors": 0}
        newest_seen = 0
        offset = offset_id
        sem = asyncio.Semaphore(concurrency)

        async def handle(msg: Any) -> str:
            media_obj = msg.document or msg.video
            if not media_obj:
                return "skip"
            filename = getattr(media_obj, "file_name", None) or f"media_{msg.id}.mkv"
            async with sem:
                try:
                    _, created = await self.index_media_payload(
                        filename=filename,
                        telegram_file_id=media_obj.file_id,
                        telegram_file_unique_id=media_obj.file_unique_id,
                        file_size=getattr(media_obj, "file_size", 0) or 0,
                        source_id=source_id,
                        source_message_id=msg.id,
                        caption=msg.caption,
                        _bulk=True,
                    )
                    return "indexed" if created else "duplicate"
                except Exception as exc:
                    logger.warning("bulk_index_item_error", msg_id=msg.id, error=str(exc))
                    return "error"

        try:
            while True:
                batch = []
                try:
                    async for msg in pyrogram_client.get_chat_history(
                        source_id, limit=batch_size, offset_id=offset
                    ):
                        batch.append(msg)
                except FloodWait as fw:
                    wait = int(getattr(fw, "value", 5)) + 1
                    logger.warning("bulk_index_floodwait", seconds=wait)
                    await asyncio.sleep(wait)
                    continue  # retry the same offset

                if not batch:
                    break

                results = await asyncio.gather(*(handle(m) for m in batch))
                for r in results:
                    if r == "skip":
                        continue
                    counts["processed"] += 1
                    if r == "indexed":
                        counts["indexed"] += 1
                    elif r == "duplicate":
                        counts["duplicates"] += 1
                    else:
                        counts["errors"] += 1

                newest_seen = max(newest_seen, max(m.id for m in batch))
                offset = min(m.id for m in batch)

                logger.info(
                    "bulk_progress", source_id=source_id, at_message=offset, **counts
                )
                # Checkpoint after every finished batch.
                await self.stats_repo.update_indexing_job(
                    job["job_id"],
                    {
                        **counts,
                        "status": "running",
                        "oldest_message_id": offset,
                        "last_message_id": newest_seen,
                    },
                )

            await self.sources_repo.update_sync_progress(
                source_id, newest_seen, increment_count=counts["indexed"]
            )
            await self.stats_repo.update_indexing_job(
                job["job_id"],
                {**counts, "status": "completed", "oldest_message_id": offset,
                 "last_message_id": newest_seen},
            )
        except asyncio.CancelledError:
            await self.stats_repo.update_indexing_job(
                job["job_id"],
                {**counts, "status": "interrupted", "oldest_message_id": offset,
                 "last_message_id": newest_seen},
            )
            raise
        except Exception as exc:
            logger.error("bulk_index_failed", source_id=source_id, error=str(exc))
            await self.stats_repo.update_indexing_job(
                job["job_id"],
                {**counts, "status": "interrupted", "errors": counts["errors"] + 1,
                 "oldest_message_id": offset, "last_message_id": newest_seen},
            )

        return {"job_id": job["job_id"], **counts, "resume_offset_id": offset}
