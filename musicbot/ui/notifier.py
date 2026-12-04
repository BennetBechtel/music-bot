"""Posts player events to the text channel where playback was started."""

from __future__ import annotations

import contextlib
import logging

import discord

from musicbot.audio.player import GuildPlayer
from musicbot.audio.track import Track
from musicbot.ui import embeds
from musicbot.ui.format import escape
from musicbot.ui.views import NowPlayingView

log = logging.getLogger(__name__)


class ChannelNotifier:
    """Keeps a single "Now playing" message: the previous one is deleted on each new track."""

    def __init__(self, channel: discord.abc.Messageable) -> None:
        self._channel = channel
        self._message: discord.Message | None = None
        self._view: NowPlayingView | None = None

    async def track_started(self, player: GuildPlayer, track: Track) -> None:
        await self._remove_now_playing()
        view = NowPlayingView(player)
        message = await self._send(embed=embeds.now_playing(player), view=view)
        if message is None:
            view.stop()
            return
        self._message, self._view = message, view

    async def track_failed(self, player: GuildPlayer, track: Track, reason: str) -> None:
        await self._send(f"⚠️ Skipping **{escape(track.title)}**: {reason}")

    async def player_closed(self, player: GuildPlayer, reason: str | None) -> None:
        await self._remove_now_playing()
        if reason:
            await self._send(reason)

    async def _send(
        self,
        content: str | None = None,
        *,
        embed: discord.Embed | None = None,
        view: discord.ui.View | None = None,
    ) -> discord.Message | None:
        try:
            if embed is None:
                return await self._channel.send(content)
            if view is None:
                return await self._channel.send(content, embed=embed)
            return await self._channel.send(content, embed=embed, view=view)
        except discord.HTTPException as exc:
            log.warning("Couldn't post to the music channel: %r", exc)
            return None

    async def _remove_now_playing(self) -> None:
        if self._view is not None:
            self._view.stop()
        message, self._message, self._view = self._message, None, None
        if message is not None:
            # Already deleted by someone else, or the channel is gone.
            with contextlib.suppress(discord.HTTPException):
                await message.delete()
