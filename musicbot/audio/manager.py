"""Keeps one GuildPlayer per server and serialises voice connects."""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from collections.abc import Callable

import discord

from musicbot.audio.player import GuildPlayer, PlayerEvents, StreamResolver
from musicbot.errors import MusicError

log = logging.getLogger(__name__)

_CONNECT_TIMEOUT = 20.0


class PlayerManager:
    def __init__(
        self,
        resolver: StreamResolver,
        *,
        idle_timeout: int,
        default_volume: int,
        max_queue: int,
        prefetch_count: int,
    ) -> None:
        self._resolver = resolver
        self._idle_timeout = idle_timeout
        self._default_volume = default_volume
        self._max_queue = max_queue
        self._prefetch_count = prefetch_count
        self._players: dict[int, GuildPlayer] = {}
        self._locks: defaultdict[int, asyncio.Lock] = defaultdict(asyncio.Lock)

    def get(self, guild_id: int) -> GuildPlayer | None:
        player = self._players.get(guild_id)
        return None if player is None or player.closed else player

    async def connect(
        self,
        channel: discord.VoiceChannel,
        events_factory: Callable[[], PlayerEvents],
    ) -> GuildPlayer:
        """Return the server's player, joining ``channel`` first if there is none."""
        guild = channel.guild
        async with self._locks[guild.id]:
            player = self.get(guild.id)
            if player is not None:
                return player

            # A leftover connection (e.g. from a crashed player) would make connect() fail.
            if guild.voice_client is not None:
                await guild.voice_client.disconnect(force=True)

            try:
                voice: discord.VoiceClient = await channel.connect(
                    timeout=_CONNECT_TIMEOUT, self_deaf=True
                )
            except (TimeoutError, discord.ClientException) as exc:
                log.warning("Connecting to %s in guild %s failed: %r", channel.id, guild.id, exc)
                raise MusicError(f"Couldn't join {channel.mention}, try again.") from exc

            player = GuildPlayer(
                voice,
                resolver=self._resolver,
                events=events_factory(),
                on_close=self._forget,
                idle_timeout=self._idle_timeout,
                volume=self._default_volume,
                max_queue=self._max_queue,
                prefetch_count=self._prefetch_count,
            )
            self._players[guild.id] = player
            player.start()
            return player

    async def close_all(self) -> None:
        await asyncio.gather(*(player.close() for player in list(self._players.values())))

    def _forget(self, player: GuildPlayer) -> None:
        if self._players.get(player.guild_id) is player:
            del self._players[player.guild_id]
