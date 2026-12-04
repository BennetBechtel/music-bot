"""Entry point: ``python -m musicbot``."""

from __future__ import annotations

import asyncio
import logging
import signal
import sys

import discord

from musicbot.bot import MusicBot
from musicbot.config import ConfigError, Settings

log = logging.getLogger("musicbot")


async def _run(settings: Settings) -> None:
    async with MusicBot(settings) as bot:
        loop = asyncio.get_running_loop()
        shutdown: set[asyncio.Task[None]] = set()

        def request_shutdown(signame: str) -> None:
            if shutdown:
                return
            log.info("Received %s, shutting down", signame)
            shutdown.add(loop.create_task(bot.close()))

        # podman stop sends SIGTERM; without a handler the process dies without leaving
        # voice channels cleanly.
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, request_shutdown, sig.name)

        await bot.start(settings.discord_token)
        if shutdown:
            await asyncio.gather(*shutdown)


def main() -> int:
    try:
        settings = Settings.from_env()
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2

    discord.utils.setup_logging(level=logging.getLevelNamesMapping()[settings.log_level], root=True)
    try:
        asyncio.run(_run(settings))
    except discord.LoginFailure:
        log.error("Discord rejected the token (DISCORD_TOKEN)")
        return 1
    except discord.PrivilegedIntentsRequired:
        log.error("The bot asked for an intent that isn't enabled in the developer portal")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
