"""Tests for pagination, session back-navigation, RBAC permissions, and indexing."""

import pytest

from keyboards.episodes import episode_browser_keyboard
from keyboards.seasons import season_browser_keyboard
from services.indexing import IndexingService
from services.permissions import ALL_PERMISSIONS, PermissionService
from tests.test_search_engine import InMemoryMediaRepo, InMemorySeasonsRepo, InMemoryShowsRepo
from utils.pagination import paginate_sequence
from utils.session import SessionManager


def test_dynamic_season_pagination_45_seasons():
    seasons = list(range(1, 46))
    kb1, p1, tot1, items1 = season_browser_keyboard("show_1", seasons, page=1, page_size=20)
    assert p1 == 1 and tot1 == 3 and items1 == list(range(1, 21))

    kb3, p3, tot3, items3 = season_browser_keyboard("show_1", seasons, page=3, page_size=20)
    assert p3 == 3 and tot3 == 3 and items3 == list(range(41, 46))


def test_episode_pagination_numeric_sort_and_missing_gaps():
    # Episode 25 missing, Episode 10 should sort after 2, not before
    eps = [10, 1, 2, 26, 3]
    _, p1, tot1, items1 = episode_browser_keyboard("show_1", 20, eps, page=1, page_size=20)
    assert items1 == [1, 2, 3, 10, 26]
    assert 25 not in items1


@pytest.mark.asyncio
async def test_session_back_navigation():
    mgr = SessionManager(redis_client=None, ttl_seconds=60)
    s = await mgr.get(1001)
    s.original_query = "bigg boss"
    s.push_menu("search_results")
    s.push_menu("seasons:show_1:1")
    s.push_menu("episodes:show_1:20:1")
    await mgr.save(s)

    loaded = await mgr.get(1001)
    assert loaded.pop_menu() == "seasons:show_1:1"
    assert loaded.pop_menu() == "search_results"


class _DummyUsersRepo:
    def __init__(self):
        self.admins = {
            222: {"user_id": 222, "status": "active", "permissions": ["manage_media", "view_statistics"]},
            333: {"user_id": 333, "status": "suspended", "permissions": ["manage_media"]},
        }

    async def get_admin(self, user_id: int):
        return self.admins.get(user_id)


@pytest.mark.asyncio
async def test_rbac_permissions(monkeypatch):
    monkeypatch.setenv("SUPER_ADMIN_IDS", "111")
    from config import get_settings
    get_settings.cache_clear()

    svc = PermissionService(_DummyUsersRepo())
    assert svc.is_super_admin(111) is True
    assert await svc.has_permission(111, "manage_sources") is True
    assert await svc.get_permissions(111) == ALL_PERMISSIONS

    assert await svc.is_admin(222) is True
    assert await svc.has_permission(222, "manage_media") is True
    assert await svc.has_permission(222, "ban_users") is False

    # Suspended admin has no permissions
    assert await svc.is_admin(333) is False
    assert await svc.has_permission(333, "manage_media") is False


@pytest.mark.asyncio
async def test_indexing_composite_identity_and_dedup():
    shows = InMemoryShowsRepo()
    seasons = InMemorySeasonsRepo()
    media = InMemoryMediaRepo()

    class _DummyEpRepo:
        async def upsert_episode(self, **kwargs):
            return kwargs

    class _DummySrcRepo:
        pass

    class _DummyStatsRepo:
        pass

    idx = IndexingService(shows, seasons, _DummyEpRepo(), media, _DummySrcRepo(), _DummyStatsRepo())

    # Season 19 Ep 1 vs Season 20 Ep 1 (1080p) vs Season 20 Ep 1 (720p)
    _, c1 = await idx.index_media_payload("Bigg.Boss.S19.E01.1080p.Hindi.mkv", "f1", "u1", 800)
    _, c2 = await idx.index_media_payload("Bigg.Boss.S20.E01.1080p.Hindi.mkv", "f2", "u2", 900)
    _, c3 = await idx.index_media_payload("Bigg.Boss.S20.E01.720p.Hindi.mkv", "f3", "u3", 500)
    # Duplicate file_unique_id
    _, c4 = await idx.index_media_payload("Bigg.Boss.S20.E01.1080p.Hindi.mkv", "f2", "u2", 900)

    assert c1 is True and c2 is True and c3 is True and c4 is False
    assert len(media.media) == 3
