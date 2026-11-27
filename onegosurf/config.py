from __future__ import annotations

from functools import lru_cache
from typing import Optional
from zoneinfo import ZoneInfo

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    bot_token: str
    payment_provider_token: str = ""
    admin_ids_raw: str = Field(
        default="", validation_alias=AliasChoices("admin_ids", "ADMIN_IDS")
    )
    admin_username: str = "onegosurf_admin"
    booking_chat_id: Optional[int] = None
    database_url: str = "sqlite+aiosqlite:///./onegosurf.db"
    timezone: str = "Africa/Cairo"
    default_currency: str = "EGP"
    default_capacity: int = 15
    default_payment_window_minutes: int = 180
    reminder_hours_before: int = 4
    scheduler_interval_seconds: int = 30

    @field_validator("admin_ids_raw", mode="before")
    @classmethod
    def normalize_admin_ids(cls, value: object) -> str:
        if value is None:
            return ""
        if isinstance(value, (tuple, list)):
            return ",".join(str(item) for item in value)
        return str(value)

    @property
    def admin_ids(self) -> tuple[int, ...]:
        return tuple(
            int(item.strip()) for item in self.admin_ids_raw.split(",") if item.strip()
        )

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]

