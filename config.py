"""Application configuration loaded from environment variables."""

from functools import lru_cache
from typing import List
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Telegram Bot
    bot_token: str = Field(default="", description="Telegram Bot API token")
    bot_username: str = Field(default="ZONENOXBOT", description="Bot username without @")

    # Super Admins
    super_admin_ids: List[int] = Field(default_factory=list)

    # Pyrogram / Authorized User/Bot Session for Source Indexing
    api_id: int = Field(default=0)
    api_hash: str = Field(default="")
    pyrogram_session_string: str = Field(default="")

    # MongoDB
    mongo_uri: str = Field(default="mongodb://localhost:27017")
    mongo_db_name: str = Field(default="zonenoxbot")

    # Redis
    redis_url: str = Field(default="redis://localhost:6379/0")
    session_ttl_seconds: int = Field(default=3600)
    search_cache_ttl_seconds: int = Field(default=300)

    # UI & Pagination
    loading_sticker_id: str = Field(default="")
    enable_loading_message: bool = Field(default=True)
    default_page_size: int = Field(default=20)
    search_results_page_size: int = Field(default=5)

    # Rate Limiting
    rate_limit_requests: int = Field(default=15)
    rate_limit_window_seconds: int = Field(default=10)

    # Logging
    log_level: str = Field(default="INFO")
    environment: str = Field(default="production")

    @field_validator("super_admin_ids", mode="before")
    @classmethod
    def parse_super_admin_ids(cls, value):
        if isinstance(value, str):
            return [int(x.strip()) for x in value.split(",") if x.strip().isdigit()]
        if isinstance(value, int):
            return [value]
        if isinstance(value, list):
            return [int(x) for x in value]
        return []


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
