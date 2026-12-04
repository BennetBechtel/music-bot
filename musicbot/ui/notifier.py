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
        # Silent: a new song shouldn't ping everyone in the channel.
        message = await self._send(embed=embeds.now_playing(player), view=view, silent=True)
        if message is None:
            view.stop()
            return
        self._message, self._view = message, view
        view.attach(message)

    async def track_failed(self, player: GuildPlayer, track: Track, reason: str) -> None:
        await self._send(f"⚠️ Skipping **{escape(track.title)}**: {reason}")

    async def player_closed(self, player: GuildPlayer, reason: str | None) -> None:
        await self._remove_now_playing()
        if reason:
            await self._send(reason)

    def state_changed(self, player: GuildPlayer) -> None:
        if self._view is not None:
            self._view.poke()

    async def _send(
        self,
        content: str | None = None,
        *,
        embed: discord.Embed | None = None,
        view: discord.ui.View | None = None,
        silent: bool = False,
    ) -> discord.Message | None:
        try:
            if embed is None:
                return await self._channel.send(content, silent=silent)
            if view is None:
                return await self._channel.send(content, embed=embed, silent=silent)
            return await self._channel.send(content, embed=embed, view=view, silent=silent)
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
