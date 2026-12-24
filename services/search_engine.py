"""Intelligent hierarchical search engine for ZONENOXBOT."""

import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from database.media import MediaRepository
from database.seasons import SeasonRepository
from database.shows import ShowRepository
from services.fuzzy_matcher import MatchScore, score_title_match
from services.query_parser import ParsedQuery, parse_query
from services.title_normalizer import compact_title, normalize_title


@dataclass
class SearchItem:
    item_type: str  # "media" | "season" | "show"
    title: str
    show_id: Optional[str] = None
    season_number: Optional[int] = None
    episode_number: Optional[int] = None
    part_label: Optional[str] = None
    year: Optional[int] = None
    language: Optional[str] = None
    quality: Optional[str] = None
    file_size: Optional[int] = None
    file_format: Optional[str] = None
    category: Optional[str] = None
    media_id: Optional[str] = None
    episode_count: int = 0
    available_seasons: List[int] = field(default_factory=list)
    available_qualities: List[str] = field(default_factory=list)
    episode_numbers: List[int] = field(default_factory=list)  # episodes indexed (all seasons)
    pack_seasons: List[int] = field(default_factory=list)  # seasons with a complete-season file
    is_new: bool = False  # a file was indexed in the last few minutes
    score: float = 0.0
    raw: Dict[str, Any] = field(default_factory=dict)


@dataclass
class SearchResponse:
    parsed: ParsedQuery
    mode: str  # "episodes" | "season_episodes" | "shows" | "parts" | "empty"
    items: List[SearchItem] = field(default_factory=list)
    total_count: int = 0
    effective_season: Optional[int] = None
    effective_episode: Optional[int] = None
    matched_show: Optional[Dict[str, Any]] = None


_NEW_WINDOW = timedelta(minutes=30)


def _naive_utc(dt: Any) -> Optional[datetime]:
    if not isinstance(dt, datetime):
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _freshness(docs: List[Dict[str, Any]]) -> bool:
    """True if any file of this show was indexed in the last 30 minutes."""
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    for d in docs:
        added = _naive_utc(d.get("date_added"))
        if added is not None and now - added <= _NEW_WINDOW:
            return True
    return False


_RELEASE_TAIL = re.compile(r" (?:hdtc|hdts|hdcam|camrip|predvd|predvdrip)\b.*$")


def _rank_tier(query: str, show: Dict[str, Any]) -> int:
    """0 exact title, 1 title starts with query, 2 query inside title, 3 fuzzy only."""
    q = normalize_title(query)
    names = [show.get("normalized_title") or normalize_title(show.get("canonical_title", ""))]
    names += [normalize_title(a) for a in show.get("aliases", [])]
    best = 3
    for name in names:
        # "king hdtc cinevood" ranks as "king": drop the release tag and what follows
        name = _RELEASE_TAIL.sub("", name)
        if not q or not name:
            continue
        if name == q or compact_title(name) == compact_title(q):
            return 0
        if name.startswith(q + " "):
            best = min(best, 1)
        elif f" {q} " in f" {name} ":
            best = min(best, 2)
    return best


def _is_part(show: Dict[str, Any], base: str, number: int) -> bool:
    """True for "Base Chapter N", "Base Part N" or "Base N"."""
    title = normalize_title(show.get("canonical_title", ""))
    label = normalize_title(show.get("part_label") or "")
    marker = rf"\b(?:chapter|part) {number}\b"
    if re.search(marker, title) or re.search(marker, label):
        return True
    q = normalize_title(base)
    return bool(q) and f"{title} ".startswith(f"{q} {number} ")


class SearchEngine:
    """Combines query parsing, alias resolution, fuzzy matching, and strict constraint filtering."""

    def __init__(
        self,
        shows_repo: ShowRepository,
        seasons_repo: SeasonRepository,
        media_repo: MediaRepository,
        redis_client: Optional[Any] = None,
        cache_ttl: int = 300,
    ):
        self.shows_repo = shows_repo
        self.seasons_repo = seasons_repo
        self.media_repo = media_repo
        self.redis = redis_client
        self.cache_ttl = cache_ttl

    def _cache_key(self, raw_query: str, filters: Optional[Dict[str, Any]]) -> str:
        payload = json.dumps({"q": raw_query.lower().strip(), "f": filters or {}}, sort_keys=True)
        digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]
        return f"zonenox:search:{digest}"

    async def search(
        self,
        raw_query: str,
        filters: Optional[Dict[str, Any]] = None,
        min_fuzzy_threshold: float = 62.0,
    ) -> SearchResponse:
        parsed = parse_query(raw_query)
        merged_filters = dict(filters or {})

        # Merge parsed constraints into filters (explicit UI filters take precedence if set)
        if parsed.language and "language" not in merged_filters:
            merged_filters["language"] = parsed.language
        if parsed.quality and "quality" not in merged_filters:
            merged_filters["quality"] = parsed.quality
        if parsed.year and "year" not in merged_filters:
            merged_filters["year"] = parsed.year
        if parsed.file_format and "file_format" not in merged_filters:
            merged_filters["file_format"] = parsed.file_format
        if parsed.category and "category" not in merged_filters:
            merged_filters["category"] = parsed.category

        # Load candidate shows
        all_shows = await self.shows_repo.find_candidates(parsed.title or raw_query)

        # Resolve ambiguous trailing number (e.g., "big boss 20")
        effective_season = merged_filters.get("season", parsed.season)
        effective_episode = merged_filters.get("episode", parsed.episode)

        query_title_for_match = parsed.title
        part_number = parsed.part_number
        number = part_number if part_number is not None else parsed.ambiguous_number
        if number is not None and effective_season is None and effective_episode is None:
            # A series with this season wins over a movie part ("mirzapur 2")
            has_season = part_number is None and any(
                compact_title(s.get("normalized_title", "")) == compact_title(parsed.title)
                and number in (s.get("available_seasons") or [])
                for s in all_shows
            )
            if not has_season:
                response = await self._part_search(parsed, number, all_shows, merged_filters)
                if response:
                    return response

        if effective_season is None and parsed.ambiguous_number is not None:
            full_norm = normalize_title(raw_query)
            if any(s.get("normalized_title") == full_norm for s in all_shows):
                query_title_for_match = raw_query  # e.g. "Big Hero 6"
            else:
                effective_season = parsed.ambiguous_number

        # Score all shows
        scored_shows: List[tuple[Dict[str, Any], MatchScore]] = []
        for show in all_shows:
            if part_number is not None and not _is_part(show, query_title_for_match, part_number):
                continue

            ms = score_title_match(
                query_title=query_title_for_match,
                candidate_title=show.get("canonical_title", ""),
                candidate_normalized=show.get("normalized_title"),
                aliases=show.get("aliases", []),
            )
            if (
                ms.exact_match or ms.normalized_match or ms.alias_match
                or ms.fuzzy_score >= min_fuzzy_threshold or ms.token_score >= 95.0
            ):
                scored_shows.append((show, ms))

        scored_shows.sort(
            key=lambda pair: (
                _rank_tier(query_title_for_match, pair[0]),
                parsed.year is not None and pair[0].get("year") != parsed.year,
                -pair[1].combined_score,
                -pair[0].get("search_count", 0),
            )
        )

        # If no show matched, also search media directly (e.g., standalone unclassified or movie files)
        if not scored_shows:
            return await self._fallback_media_search(
                parsed, query_title_for_match, effective_season, effective_episode, merged_filters, min_fuzzy_threshold
            )

        top_show, top_score = scored_shows[0]

        # Check if multiple parts of same franchise exist (e.g. KGF Chapter 1 & KGF Chapter 2)
        if (
            effective_season is None
            and effective_episode is None
            and len(scored_shows) > 1
            and top_show.get("category") == "movie"
        ):
            # Group movies/parts that strongly match the base title
            strong_parts = [
                (s, ms) for s, ms in scored_shows
                if ms.normalized_match or ms.token_score >= 85.0 or ms.fuzzy_score >= 78.0
            ]
            if len(strong_parts) > 1:
                items = []
                for s, ms in strong_parts:
                    media_docs = await self.media_repo.find_media(show_id=s["show_id"], filters=merged_filters)
                    if not media_docs and merged_filters:
                        continue
                    s_seasons = await self.seasons_repo.get_seasons_for_show(s["show_id"])
                    qualities = sorted({m.get("quality", "Unknown") for m in media_docs if m.get("quality")})
                    langs = sorted({m.get("language", "Unknown") for m in media_docs if m.get("language")})
                    items.append(
                        SearchItem(
                            item_type="show",
                            title=s.get("canonical_title", ""),
                            show_id=s["show_id"],
                            part_label=s.get("part_label"),
                            available_seasons=sorted((sn["season_number"] for sn in s_seasons), reverse=True),
                            year=s.get("year"),
                            language=", ".join(langs[:2]) if langs else None,
                            category=s.get("category", "movie"),
                            available_qualities=qualities,
                            episode_count=len(media_docs),
                            score=ms.combined_score,
                            raw=s,
                        )
                    )
                if items:
                    return SearchResponse(
                        parsed=parsed,
                        mode="parts",
                        items=items,
                        total_count=len(items),
                        matched_show=top_show,
                    )

        # Case A: Specific Episode requested (with or without season)
        if effective_episode is not None:
            media_docs = await self.media_repo.find_media(
                show_id=top_show["show_id"],
                season_number=effective_season,
                episode_number=effective_episode,
                filters=merged_filters,
            )
            items = self._media_docs_to_items(media_docs, base_score=top_score.combined_score + 500.0)
            return SearchResponse(
                parsed=parsed,
                mode="episodes" if items else "empty",
                items=items,
                total_count=len(items),
                effective_season=effective_season,
                effective_episode=effective_episode,
                matched_show=top_show,
            )

        # Case B: Specific Season requested without episode -> show all indexed episodes in that season
        if effective_season is not None:
            media_docs = await self.media_repo.find_media(
                show_id=top_show["show_id"],
                season_number=effective_season,
                filters=merged_filters,
            )
            items = self._media_docs_to_items(media_docs, base_score=top_score.combined_score + 300.0)
            return SearchResponse(
                parsed=parsed,
                mode="season_episodes" if items else "empty",
                items=items,
                total_count=len(items),
                effective_season=effective_season,
                matched_show=top_show,
            )

        # Case C: General title search without season or episode
        # If top show has seasons (TV series), return show + available seasons
        seasons = await self.seasons_repo.get_seasons_for_show(top_show["show_id"])
        if seasons:
            items = []
            for s, ms in scored_shows[:8]:
                if not (ms.normalized_match or ms.alias_match or ms.fuzzy_score >= 75.0 or ms.token_score >= 95.0):
                    continue
                s_seasons = await self.seasons_repo.get_seasons_for_show(s["show_id"])
                media_docs = await self.media_repo.find_media(show_id=s["show_id"], filters=merged_filters, limit=500)
                s_nums = sorted(
                    {sn["season_number"] for sn in s_seasons}
                    | {m["season_number"] for m in media_docs if m.get("season_number") is not None},
                    reverse=True,
                )
                if merged_filters and not media_docs:
                    continue
                qualities = sorted({m.get("quality", "Unknown") for m in media_docs if m.get("quality") and m.get("quality") != "Unknown"})
                langs = sorted({m.get("language", "Unknown") for m in media_docs if m.get("language") and m.get("language") != "Unknown"})
                ep_nums = sorted({m["episode_number"] for m in media_docs if m.get("episode_number") is not None})
                pack_seasons = sorted(
                    {m["season_number"] for m in media_docs
                     if m.get("season_number") is not None and m.get("episode_number") is None}
                )
                items.append(
                    SearchItem(
                        item_type="show",
                        title=s.get("canonical_title", ""),
                        show_id=s["show_id"],
                        year=s.get("year"),
                        category=s.get("category", "tv_show"),
                        available_seasons=s_nums,
                        available_qualities=qualities,
                        episode_numbers=ep_nums,
                        pack_seasons=pack_seasons,
                        is_new=_freshness(media_docs),
                        language=", ".join(langs[:2]) if langs else None,
                        episode_count=len(media_docs),
                        score=ms.combined_score,
                        raw=s,
                    )
                )
            # Within the same rank, shows that just received a new file come first.
            items.sort(key=lambda it: (_rank_tier(query_title_for_match, it.raw), not it.is_new))
            return SearchResponse(
                parsed=parsed,
                mode="shows" if items else "empty",
                items=items,
                total_count=len(items),
                matched_show=top_show,
            )

        # Movie / single-part content
        media_docs = await self.media_repo.find_media(
            show_id=top_show["show_id"],
            filters=merged_filters,
        )
        items = self._media_docs_to_items(media_docs, base_score=top_score.combined_score)
        return SearchResponse(
            parsed=parsed,
            mode="episodes" if items else "empty",
            items=items,
            total_count=len(items),
            matched_show=top_show,
        )

    async def _part_search(
        self,
        parsed: ParsedQuery,
        number: int,
        shows: List[Dict[str, Any]],
        filters: Dict[str, Any],
    ) -> Optional[SearchResponse]:
        """Find "KGF Chapter 2" files. The indexer drops "Chapter 2" from the show
        name, so every chapter sits under one show and only the files can tell."""
        base = compact_title(parsed.title)
        base_norm = normalize_title(parsed.title)
        if not base:
            return None
        matching = [
            s for s in shows
            if compact_title(s.get("normalized_title", "")) in (base, f"{base}{number}")
            or s.get("normalized_title", "").startswith(f"{base_norm} ")
        ]
        marker = re.compile(rf"\b(?:chapter|chaptr|ch|part|pt) ?0?{number}\b|^{re.escape(base_norm)} {number}\b")
        found: Dict[str, Dict[str, Any]] = {}
        matched_show = None
        for show in matching:
            docs = await self.media_repo.find_media(show_id=show["show_id"], filters=filters, limit=500)
            for m in docs:
                if m.get("season_number") is not None or m.get("episode_number") is not None:
                    continue
                if m.get("part_number") == number or any(
                    marker.search(normalize_title(m.get(key) or "")) for key in ("title", "original_filename")
                ):
                    found[m["media_id"]] = m
                    matched_show = matched_show or show
        if not found:
            return None
        items = self._media_docs_to_items(list(found.values()), base_score=1000.0)
        return SearchResponse(
            parsed=parsed,
            mode="episodes",
            items=items,
            total_count=len(items),
            matched_show=matched_show,
        )

    async def _fallback_media_search(
        self,
        parsed: ParsedQuery,
        query_title: str,
        effective_season: Optional[int],
        effective_episode: Optional[int],
        filters: Dict[str, Any],
        min_fuzzy_threshold: float,
    ) -> SearchResponse:
        all_media = await self.media_repo.find_media(
            season_number=effective_season,
            episode_number=effective_episode,
            filters=filters,
            limit=500,
        )
        matched: List[tuple[Dict[str, Any], float]] = []
        for m in all_media:
            if parsed.part_number is not None:
                part_lbl = (m.get("part_label") or "").lower()
                if str(parsed.part_number) not in part_lbl and str(parsed.part_number) not in m.get("title", "").lower():
                    continue
            ms = score_title_match(query_title, m.get("title", ""), m.get("normalized_title"))
            if ms.exact_match or ms.normalized_match or ms.fuzzy_score >= min_fuzzy_threshold:
                matched.append((m, ms.combined_score))

        matched.sort(key=lambda pair: (pair[1], pair[0].get("season_number") or 0, pair[0].get("episode_number") or 0), reverse=True)
        items = [self._doc_to_item(m, score) for m, score in matched]
        return SearchResponse(
            parsed=parsed,
            mode="episodes" if items else "empty",
            items=items,
            total_count=len(items),
            effective_season=effective_season,
            effective_episode=effective_episode,
        )

    def _media_docs_to_items(self, docs: List[Dict[str, Any]], base_score: float) -> List[SearchItem]:
        # Sort numerically by season, episode, then quality preference
        sorted_docs = sorted(
            docs,
            key=lambda d: (
                d.get("season_number") if d.get("season_number") is not None else 0,
                d.get("episode_number") if d.get("episode_number") is not None else 0,
                d.get("quality", ""),
            ),
        )
        return [self._doc_to_item(d, base_score) for d in sorted_docs]

    def _doc_to_item(self, doc: Dict[str, Any], score: float) -> SearchItem:
        return SearchItem(
            item_type="media",
            title=doc.get("title", "Unknown"),
            show_id=doc.get("show_id"),
            season_number=doc.get("season_number"),
            episode_number=doc.get("episode_number"),
            part_label=doc.get("part_label"),
            year=doc.get("year"),
            language=doc.get("language"),
            quality=doc.get("quality"),
            file_size=doc.get("file_size"),
            file_format=doc.get("file_format"),
            category=doc.get("category"),
            media_id=doc.get("media_id"),
            score=score,
            raw=doc,
        )
