"""Bot setup: intents, services, command sync and shutdown."""

from __future__ import annotations

import asyncio
import ctypes.util
import logging

import aiohttp
import discord
from discord.ext import commands

from musicbot.audio.manager import PlayerManager
from musicbot.cogs.music import Music
from musicbot.config import Settings
from musicbot.diagnostics import log_if_late, watch_event_loop
from musicbot.health import HealthServer
from musicbot.sources.resolver import Resolver
from musicbot.sources.spotify import SpotifyClient
from musicbot.sources.youtube import YouTubeClient

log = logging.getLogger(__name__)


def load_opus() -> None:
    """Load libopus now, so a broken image fails at startup and not on the first /play."""
    if discord.opus.is_loaded():
        return
    name = ctypes.util.find_library("opus") or "libopus.so.0"
    try:
        discord.opus.load_opus(name)
    except OSError as exc:
        raise RuntimeError(f"libopus could not be loaded ({name}); is it installed?") from exc


class MusicBot(commands.Bot):
    def __init__(self, settings: Settings) -> None:
        intents = discord.Intents.none()
        intents.guilds = True
        intents.voice_states = True
        super().__init__(
            # Only slash commands are used; a prefix is required by commands.Bot.
            command_prefix=commands.when_mentioned,
            intents=intents,
            help_command=None,
            # Song titles are user content: never let them ping anyone.
            allowed_mentions=discord.AllowedMentions.none(),
        )
        self.settings = settings
        self.health = HealthServer(self, settings.port)
        self._session: aiohttp.ClientSession | None = None
        self._players: PlayerManager | None = None
        self._loop_watchdog: asyncio.Task[None] | None = None

    async def setup_hook(self) -> None:
        load_opus()
        self._loop_watchdog = asyncio.create_task(watch_event_loop(), name="loop-watchdog")

        self._session = aiohttp.ClientSession()
        youtube = YouTubeClient()
        resolver = Resolver(youtube, SpotifyClient(self._session), self.settings.max_playlist)
        self._players = PlayerManager(
            youtube,
            idle_timeout=self.settings.idle_timeout,
            default_volume=self.settings.default_volume,
            max_queue=self.settings.max_queue,
            prefetch_count=self.settings.prefetch_count,
        )
        await self.add_cog(Music(self, self._players, resolver, youtube))

        if self.settings.dev_guild_id is not None:
            guild = discord.Object(self.settings.dev_guild_id)
            self.tree.copy_global_to(guild=guild)
            synced = await self.tree.sync(guild=guild)
            log.info("Synced %d commands to guild %s", len(synced), self.settings.dev_guild_id)
        else:
            synced = await self.tree.sync()
            log.info("Synced %d global commands", len(synced))

        await self.health.start()
        log.info("Health check listening on port %d", self.settings.port)

    async def on_ready(self) -> None:
        log.info(
            "Logged in as %s (%s) in %d servers",
            self.user,
            self.user and self.user.id,
            len(self.guilds),
        )

    async def on_interaction(self, interaction: discord.Interaction) -> None:
        log_if_late(interaction)

    async def close(self) -> None:
        if self._loop_watchdog is not None:
            self._loop_watchdog.cancel()
        if self._players is not None:
            await self._players.close_all()
        await self.health.stop()
        if self._session is not None:
            await self._session.close()
        await super().close()
