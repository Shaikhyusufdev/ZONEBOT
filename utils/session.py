"""Redis-backed search and navigation state management."""

import asyncio
import json
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class SearchSession:
    user_id: int
    original_query: str = ""
    parsed_title: str = ""
    selected_show_id: Optional[str] = None
    selected_show_title: Optional[str] = None
    selected_season: Optional[int] = None
    selected_episode: Optional[int] = None
    selected_part: Optional[str] = None
    selected_media_id: Optional[str] = None
    filters: Dict[str, Any] = field(default_factory=dict)
    result_page: int = 1
    season_page: int = 1
    episode_page: int = 1
    filter_pages: Dict[str, int] = field(default_factory=dict)
    current_menu: str = "home"
    previous_menus: List[str] = field(default_factory=list)
    active_filter_category: Optional[str] = None
    awaiting_input: Optional[str] = None

    def push_menu(self, menu: str) -> None:
        if self.current_menu and self.current_menu != menu:
            self.previous_menus.append(self.current_menu)
            if len(self.previous_menus) > 15:
                self.previous_menus = self.previous_menus[-15:]
        self.current_menu = menu

    def pop_menu(self, default: str = "home") -> str:
        if self.previous_menus:
            self.current_menu = self.previous_menus.pop()
        else:
            self.current_menu = default
        return self.current_menu

    def to_json(self) -> str:
        return json.dumps(asdict(self))

    @classmethod
    def from_json(cls, raw: str) -> "SearchSession":
        data = json.loads(raw)
        return cls(**data)


class SessionManager:
    """Search sessions. Memory is the primary store (instant); Redis is a backup that is
    written in the background, so a tap never waits for a cross-region Redis round trip.
    (The bot runs as ONE instance, so memory is always the freshest copy.)"""

    def __init__(self, redis_client: Optional[Any] = None, ttl_seconds: int = 3600):
        self.redis = redis_client
        self.ttl = ttl_seconds
        self._memory_store: Dict[int, tuple[float, str]] = {}
        self._bg: set = set()

    def _key(self, user_id: int) -> str:
        return f"zonenox:session:{user_id}"

    def _spawn(self, coro: Any) -> None:
        task = asyncio.create_task(coro)
        self._bg.add(task)
        task.add_done_callback(self._bg.discard)

    async def _redis_set(self, key: str, raw: str) -> None:
        try:
            await self.redis.setex(key, self.ttl, raw)
        except Exception:
            pass

    async def get(self, user_id: int) -> SearchSession:
        entry = self._memory_store.get(user_id)
        if entry:
            expires_at, raw = entry
            if expires_at > time.time():
                return SearchSession.from_json(raw)
            self._memory_store.pop(user_id, None)
        if self.redis is not None:  # e.g. first request after a restart
            try:
                raw = await self.redis.get(self._key(user_id))
                if raw:
                    session = SearchSession.from_json(raw)
                    self._memory_store[user_id] = (time.time() + self.ttl, raw)
                    return session
            except Exception:
                pass
        return SearchSession(user_id=user_id)

    async def save(self, session: SearchSession) -> None:
        raw = session.to_json()
        if len(self._memory_store) > 20000:
            now = time.time()
            for uid in [u for u, (exp, _) in self._memory_store.items() if exp <= now]:
                self._memory_store.pop(uid, None)
        self._memory_store[session.user_id] = (time.time() + self.ttl, raw)
        if self.redis is not None:
            self._spawn(self._redis_set(self._key(session.user_id), raw))

    async def clear(self, user_id: int) -> None:
        self._memory_store.pop(user_id, None)
        if self.redis is not None:
            try:
                await self.redis.delete(self._key(user_id))
            except Exception:
                pass
