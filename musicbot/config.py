"""Settings, read once from environment variables at startup."""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass

_DEFAULT_PORT = 8090
_DEFAULT_IDLE_TIMEOUT = 300
_DEFAULT_VOLUME = 50
_DEFAULT_MAX_QUEUE = 500
_DEFAULT_MAX_PLAYLIST = 200
_DEFAULT_PREFETCH_COUNT = 3
_DEFAULT_LOG_LEVEL = "INFO"


class ConfigError(Exception):
    """Raised when the environment does not describe a valid configuration."""


@dataclass(frozen=True, slots=True)
class Settings:
    discord_token: str
    dev_guild_id: int | None = None
    port: int = _DEFAULT_PORT
    idle_timeout: int = _DEFAULT_IDLE_TIMEOUT
    default_volume: int = _DEFAULT_VOLUME
    max_queue: int = _DEFAULT_MAX_QUEUE
    max_playlist: int = _DEFAULT_MAX_PLAYLIST
    log_level: str = _DEFAULT_LOG_LEVEL
    prefetch_count: int = _DEFAULT_PREFETCH_COUNT

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        env = os.environ if env is None else env

        token = env.get("DISCORD_TOKEN", "").strip()
        if not token:
            raise ConfigError("DISCORD_TOKEN is not set")

        log_level = env.get("LOG_LEVEL", _DEFAULT_LOG_LEVEL).strip().upper()
        if log_level not in logging.getLevelNamesMapping():
            raise ConfigError(f"LOG_LEVEL must be a logging level name, got {log_level!r}")

        dev_guild = env.get("DEV_GUILD_ID", "").strip()

        return cls(
            discord_token=token,
            dev_guild_id=_parse_int("DEV_GUILD_ID", dev_guild, 1, 2**64 - 1) if dev_guild else None,
            port=_int(env, "PORT", _DEFAULT_PORT, 1, 65535),
            idle_timeout=_int(env, "IDLE_TIMEOUT", _DEFAULT_IDLE_TIMEOUT, 10, 86400),
            default_volume=_int(env, "DEFAULT_VOLUME", _DEFAULT_VOLUME, 0, 150),
            max_queue=_int(env, "MAX_QUEUE", _DEFAULT_MAX_QUEUE, 1, 10000),
            max_playlist=_int(env, "MAX_PLAYLIST", _DEFAULT_MAX_PLAYLIST, 1, 1000),
            prefetch_count=_int(env, "PREFETCH_COUNT", _DEFAULT_PREFETCH_COUNT, 0, 10),
            log_level=log_level,
        )


def _int(env: Mapping[str, str], name: str, default: int, low: int, high: int) -> int:
    raw = env.get(name, "").strip()
    return _parse_int(name, raw, low, high) if raw else default


def _parse_int(name: str, raw: str, low: int, high: int) -> int:
    try:
        value = int(raw)
    except ValueError:
        raise ConfigError(f"{name} must be an integer, got {raw!r}") from None
    if not low <= value <= high:
        raise ConfigError(f"{name} must be between {low} and {high}, got {value}")
    return value
