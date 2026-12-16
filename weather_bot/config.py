"""Configuration loaded from environment variables (optionally from a .env file)."""

from __future__ import annotations

import os
from dataclasses import dataclass

try:  # python-dotenv is optional; without it only the real environment is used
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    load_dotenv = None


class ConfigError(RuntimeError):
    """Raised when the configuration is missing or invalid."""


@dataclass(frozen=True)
class Config:
    discord_token: str
    weather_api_key: str
    database_path: str = "weather_bot.db"
    guild_id: int | None = None
    log_level: str = "INFO"
    log_file: str | None = "weather_bot.log"
    cache_ttl: int = 300  # seconds

    @classmethod
    def from_env(cls) -> "Config":
        if load_dotenv is not None:
            load_dotenv()

        token = os.getenv("DISCORD_TOKEN", "").strip()
        api_key = os.getenv("WEATHER_API_KEY", "").strip()
        missing = [name for name, value in
                   (("DISCORD_TOKEN", token), ("WEATHER_API_KEY", api_key)) if not value]
        if missing:
            raise ConfigError(
                "Missing environment variables: " + ", ".join(missing)
                + ". Copy .env.example to .env and fill them in."
            )

        guild_raw = os.getenv("GUILD_ID", "").strip()
        try:
            guild_id = int(guild_raw) if guild_raw else None
        except ValueError as exc:
            raise ConfigError("GUILD_ID must be a number (the Discord server ID).") from exc

        try:
            cache_ttl = int(os.getenv("CACHE_TTL", "300"))
        except ValueError as exc:
            raise ConfigError("CACHE_TTL must be a number of seconds.") from exc

        return cls(
            discord_token=token,
            weather_api_key=api_key,
            database_path=os.getenv("DATABASE_PATH", "").strip() or "weather_bot.db",
            guild_id=guild_id,
            log_level=os.getenv("LOG_LEVEL", "").strip().upper() or "INFO",
            log_file=os.getenv("LOG_FILE", "weather_bot.log").strip() or None,
            cache_ttl=cache_ttl,
        )
