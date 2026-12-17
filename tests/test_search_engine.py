"""Tests for Query Parser, Metadata Extractor, Fuzzy Matcher, and Search Engine (Tests 1-12+)."""

import uuid
import pytest
import pytest_asyncio
from typing import Any, Dict, List, Optional

from services.metadata_extractor import extract_metadata
from services.query_parser import parse_query
from services.search_engine import SearchEngine
from services.title_normalizer import normalize_title


# --- In-memory async repository doubles for deterministic search engine tests ---
class InMemoryShowsRepo:
    def __init__(self):
        self.shows: List[Dict[str, Any]] = []

    async def upsert_show(
        self,
        canonical_title: str,
        normalized_title: str,
        category: str = "tv_show",
        aliases: Optional[List[str]] = None,
        year: Optional[int] = None,
        part_label: Optional[str] = None,
        featured: bool = False,
    ) -> Dict[str, Any]:
        for s in self.shows:
            if s["normalized_title"] == normalized_title:
                return s
        doc = {
            "show_id": f"show_{uuid.uuid4().hex[:8]}",
            "canonical_title": canonical_title,
            "normalized_title": normalized_title,
            "aliases": aliases or [],
            "category": category,
            "year": year,
            "part_label": part_label,
            "available_seasons": [],
            "search_count": 0,
        }
        self.shows.append(doc)
        return doc

    async def add_season_to_show(self, show_id: str, season_number: int) -> None:
        for s in self.shows:
            if s["show_id"] == show_id and season_number not in s["available_seasons"]:
                s["available_seasons"].append(season_number)

    async def get_by_id(self, show_id: str) -> Optional[Dict[str, Any]]:
        return next((s for s in self.shows if s["show_id"] == show_id), None)

    async def list_all_shows(self, limit: int = 2000) -> List[Dict[str, Any]]:
        return self.shows[:limit]


class InMemorySeasonsRepo:
    def __init__(self):
        self.seasons: List[Dict[str, Any]] = []

    async def upsert_season(self, show_id: str, season_number: int, season_title: Optional[str] = None) -> Dict[str, Any]:
        for s in self.seasons:
            if s["show_id"] == show_id and s["season_number"] == season_number:
                return s
        doc = {
            "season_id": f"season_{uuid.uuid4().hex[:8]}",
            "show_id": show_id,
            "season_number": season_number,
            "season_title": season_title or f"Season {season_number}",
            "available_episodes": [],
        }
        self.seasons.append(doc)
        return doc

    async def add_episode_to_season(self, show_id: str, season_number: int, episode_number: int) -> None:
        for s in self.seasons:
            if s["show_id"] == show_id and s["season_number"] == season_number:
                if episode_number not in s["available_episodes"]:
                    s["available_episodes"].append(episode_number)

    async def get_seasons_for_show(self, show_id: str) -> List[Dict[str, Any]]:
        return sorted([s for s in self.seasons if s["show_id"] == show_id], key=lambda x: x["season_number"])


class InMemoryMediaRepo:
    def __init__(self):
        self.media: List[Dict[str, Any]] = []

    async def upsert_media(self, record: Dict[str, Any]) -> tuple[Dict[str, Any], bool]:
        uid = record.get("telegram_file_unique_id")
        if uid:
            for m in self.media:
                if m.get("telegram_file_unique_id") == uid:
                    return m, False
        doc = dict(record)
        doc.setdefault("media_id", f"med_{uuid.uuid4().hex[:8]}")
        doc.setdefault("availability_status", "available")
        self.media.append(doc)
        return doc, True

    async def find_media(
        self,
        show_id: Optional[str] = None,
        season_number: Optional[int] = None,
        episode_number: Optional[int] = None,
        filters: Optional[Dict[str, Any]] = None,
        limit: int = 200,
    ) -> List[Dict[str, Any]]:
        out = []
        for m in self.media:
            if m.get("availability_status", "available") != "available":
                continue
            if show_id and m.get("show_id") != show_id:
                continue
            if season_number is not None and m.get("season_number") != season_number:
                continue
            if episode_number is not None and m.get("episode_number") != episode_number:
                continue
            if filters:
                if filters.get("language") and m.get("language") != filters["language"]:
                    continue
                if filters.get("quality") and m.get("quality") != filters["quality"]:
                    continue
                if filters.get("year") is not None and m.get("year") != int(filters["year"]):
                    continue
                if filters.get("file_format") and m.get("file_format") != filters["file_format"]:
                    continue
                if filters.get("category") and m.get("category") != filters["category"]:
                    continue
                if filters.get("season") is not None and m.get("season_number") != filters["season"]:
                    continue
                if filters.get("episode") is not None and m.get("episode_number") != filters["episode"]:
                    continue
            out.append(m)
        return out[:limit]


@pytest_asyncio.fixture
async def seeded_engine():
    shows = InMemoryShowsRepo()
    seasons = InMemorySeasonsRepo()
    media = InMemoryMediaRepo()

    async def add_entry(
        show_title: str,
        category: str,
        season_num: Optional[int],
        ep_num: Optional[int],
        quality: str = "1080p",
        language: str = "Hindi",
        year: Optional[int] = None,
        part_label: Optional[str] = None,
        aliases: Optional[List[str]] = None,
    ):
        s = await shows.upsert_show(
            canonical_title=show_title,
            normalized_title=normalize_title(show_title),
            category=category,
            aliases=aliases,
            year=year,
            part_label=part_label,
        )
        if season_num is not None:
            await seasons.upsert_season(s["show_id"], season_num)
            await shows.add_season_to_show(s["show_id"], season_num)
        if season_num is not None and ep_num is not None:
            await seasons.add_episode_to_season(s["show_id"], season_num, ep_num)
        await media.upsert_media(
            {
                "show_id": s["show_id"],
                "title": show_title,
                "normalized_title": normalize_title(show_title),
                "season_number": season_num,
                "episode_number": ep_num,
                "part_label": part_label,
                "year": year,
                "language": language,
                "quality": quality,
                "file_format": "MKV",
                "file_size": 850 * 1024 * 1024,
                "category": category,
                "telegram_file_id": f"file_{uuid.uuid4().hex[:8]}",
                "telegram_file_unique_id": f"uniq_{uuid.uuid4().hex[:8]}",
            }
        )

    # Bigg Boss Seasons 1, 2, 19, 20, 21
    await add_entry("Bigg Boss", "tv_show", 1, 1, aliases=["Big Boss", "BiggBoss"])
    await add_entry("Bigg Boss", "tv_show", 2, 1)
    await add_entry("Bigg Boss", "tv_show", 19, 1)
    await add_entry("Bigg Boss", "tv_show", 20, 1, quality="1080p", language="Hindi")
    await add_entry("Bigg Boss", "tv_show", 20, 1, quality="720p", language="Hindi")
    await add_entry("Bigg Boss", "tv_show", 20, 2, quality="1080p", language="Hindi")
    await add_entry("Bigg Boss", "tv_show", 20, 25, quality="1080p", language="Hindi")
    await add_entry("Bigg Boss", "tv_show", 21, 1, quality="1080p", language="Hindi")

    # Mirzapur
    await add_entry("Mirzapur", "tv_show", 1, 1)
    await add_entry("Mirzapur", "tv_show", 2, 1)
    await add_entry("Mirzapur", "tv_show", 2, 5)
    await add_entry("Mirzapur", "tv_show", 3, 5, quality="720p", language="Hindi")

    # Stranger Things
    await add_entry("Stranger Things", "tv_show", 4, 3, quality="1080p", language="English")
    await add_entry("Stranger Things", "tv_show", 4, 4, quality="1080p", language="English")

    # KGF Chapter 1 & Chapter 2
    await add_entry("KGF Chapter 1", "movie", None, None, year=2018, part_label="Chapter 1")
    await add_entry("KGF Chapter 2", "movie", None, None, year=2022, part_label="Chapter 2")

    return SearchEngine(shows_repo=shows, seasons_repo=seasons, media_repo=media)


@pytest.mark.asyncio
async def test_1_bigg_boss_season_20(seeded_engine: SearchEngine):
    resp = await seeded_engine.search("bigg boss season 20")
    assert resp.items
    assert all(i.season_number == 20 for i in resp.items)
    assert len({i.episode_number for i in resp.items}) == 3  # Ep 1, 2, 25


@pytest.mark.asyncio
async def test_2_big_boss_20(seeded_engine: SearchEngine):
    resp = await seeded_engine.search("big boss 20")
    assert resp.items
    assert all(i.season_number == 20 for i in resp.items)


@pytest.mark.asyncio
async def test_3_bigg_bosss_s20_typo(seeded_engine: SearchEngine):
    resp = await seeded_engine.search("bigg bosss s20")
    assert resp.items
    assert all(i.season_number == 20 for i in resp.items)


@pytest.mark.asyncio
async def test_4_bigg_boss_s20_ep1(seeded_engine: SearchEngine):
    resp = await seeded_engine.search("bigg boss s20 ep1")
    assert resp.items
    assert all(i.season_number == 20 and i.episode_number == 1 for i in resp.items)


@pytest.mark.asyncio
async def test_5_bigg_boss_season_20_episode_25(seeded_engine: SearchEngine):
    resp = await seeded_engine.search("bigg boss season 20 episode 25")
    assert len(resp.items) == 1
    assert resp.items[0].season_number == 20
    assert resp.items[0].episode_number == 25


@pytest.mark.asyncio
async def test_6_bigg_boss_displays_seasons(seeded_engine: SearchEngine):
    resp = await seeded_engine.search("bigg boss")
    assert resp.mode == "shows"
    assert resp.items
    assert set(resp.items[0].available_seasons) == {1, 2, 19, 20, 21}


@pytest.mark.asyncio
async def test_7_mirzapur_s2(seeded_engine: SearchEngine):
    resp = await seeded_engine.search("mirzapur s2")
    assert resp.items
    assert all("Mirzapur" in i.title and i.season_number == 2 for i in resp.items)


@pytest.mark.asyncio
async def test_8_stranger_things_s4_e3(seeded_engine: SearchEngine):
    resp = await seeded_engine.search("stranger things s4 e3")
    assert len(resp.items) == 1
    assert resp.items[0].season_number == 4
    assert resp.items[0].episode_number == 3


@pytest.mark.asyncio
async def test_9_kgf_chaptr_2(seeded_engine: SearchEngine):
    resp = await seeded_engine.search("kgf chaptr 2")
    assert len(resp.items) == 1
    assert "Chapter 2" in resp.items[0].title


@pytest.mark.asyncio
async def test_kgf_general_groups_parts(seeded_engine: SearchEngine):
    resp = await seeded_engine.search("kgf")
    assert resp.mode == "parts"
    titles = {i.title for i in resp.items}
    assert titles == {"KGF Chapter 1", "KGF Chapter 2"}


@pytest.mark.asyncio
async def test_10_bigg_boss_season_20_hindi_1080p(seeded_engine: SearchEngine):
    resp = await seeded_engine.search("bigg boss season 20 hindi 1080p")
    assert resp.items
    assert all(
        i.season_number == 20 and i.language == "Hindi" and i.quality == "1080p"
        for i in resp.items
    )


@pytest.mark.asyncio
async def test_11_bigg_boss_s20_not_s2_or_s21(seeded_engine: SearchEngine):
    resp = await seeded_engine.search("bigg boss s20")
    assert resp.items
    assert all(i.season_number == 20 for i in resp.items)
    assert not any(i.season_number in (2, 21) for i in resp.items)


@pytest.mark.asyncio
async def test_12_bigg_boss_s20_e01_normalized(seeded_engine: SearchEngine):
    resp = await seeded_engine.search("bigg boss s20 e01")
    assert resp.items
    assert all(i.season_number == 20 and i.episode_number == 1 for i in resp.items)


def test_query_parser_examples():
    p1 = parse_query("bigg boss season 20 episode 5 1080p hindi")
    assert p1.season == 20
    assert p1.episode == 5
    assert p1.quality == "1080p"
    assert p1.language == "Hindi"

    p2 = parse_query("kgf chapter 2 2022")
    assert p2.part_number == 2
    assert p2.year == 2022


def test_metadata_extractor():
    m1 = extract_metadata("Bigg.Boss.S20.E01.1080p.Hindi.WEB-DL.mkv")
    assert m1.normalized_title == "bigg boss"
    assert m1.season_number == 20
    assert m1.episode_number == 1
    assert m1.quality == "1080p"
    assert m1.language == "Hindi"
    assert m1.file_format == "MKV"
    assert m1.release_type == "WEB-DL"

    m2 = extract_metadata("Mirzapur.S03.E05.720p.Hindi.mkv")
    assert m2.normalized_title == "mirzapur"
    assert m2.season_number == 3
    assert m2.episode_number == 5
    assert m2.quality == "720p"
    assert m2.language == "Hindi"
    assert m2.file_format == "MKV"

    m3 = extract_metadata("Bigg.Boss.Special.Episode.mkv")
    assert m3.is_unclassified is True

    m4 = extract_metadata("RRR.2022.Hindi.Tamil.Telugu.1080p.WEB-DL.mkv")
    assert m4.language == "Hindi + Tamil + Telugu"
