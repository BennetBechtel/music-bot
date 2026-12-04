"""Buttons and select menus."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from typing import Any

import discord

from musicbot.audio.player import GuildPlayer
from musicbot.audio.queue import LoopMode
from musicbot.audio.track import Track
from musicbot.checks import ensure_listener
from musicbot.errors import MusicError
from musicbot.ui import embeds
from musicbot.ui.format import escape, format_duration, truncate

log = logging.getLogger(__name__)

PROGRESS_REFRESH_SECONDS = 10.0
"""How often a "Now playing" message is redrawn so its progress bar moves."""

_NEXT_LOOP = {
    LoopMode.OFF: LoopMode.TRACK,
    LoopMode.TRACK: LoopMode.QUEUE,
    LoopMode.QUEUE: LoopMode.OFF,
}


async def send_error(interaction: discord.Interaction, message: str) -> None:
    if interaction.response.is_done():
        await interaction.followup.send(message, ephemeral=True)
    else:
        await interaction.response.send_message(message, ephemeral=True)


class _BaseView(discord.ui.View):
    """Shows MusicError messages to the clicking user, logs everything else."""

    message: discord.Message | discord.InteractionMessage | None = None

    async def on_error(
        self, interaction: discord.Interaction, error: Exception, item: discord.ui.Item[Any]
    ) -> None:
        if isinstance(error, MusicError):
            await send_error(interaction, str(error))
            return
        log.error("View %s failed", type(self).__name__, exc_info=error)
        await send_error(interaction, "Something went wrong.")

    async def on_timeout(self) -> None:
        for item in self.children:
            if isinstance(item, discord.ui.Button | discord.ui.Select):
                item.disabled = True
        if self.message is not None:
            with contextlib.suppress(discord.HTTPException):
                await self.message.edit(view=self)


class _InvokerOnlyView(_BaseView):
    def __init__(self, invoker_id: int, *, timeout: float) -> None:
        super().__init__(timeout=timeout)
        self.invoker_id = invoker_id

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.invoker_id:
            await send_error(interaction, "Only the person who used the command can do that.")
            return False
        return True


class NowPlayingView(_BaseView):
    def __init__(self, player: GuildPlayer, *, timeout: float | None = None) -> None:
        super().__init__(timeout=timeout)
        self.player = player
        self._track = player.current
        self._refresh_task: asyncio.Task[None] | None = None
        self._sync_labels()

    def attach(self, message: discord.Message | discord.InteractionMessage) -> None:
        """Remember the message showing this view and keep its progress bar moving."""
        self.message = message
        if self._refresh_task is None and not self.is_finished():
            self._refresh_task = asyncio.create_task(self._refresh_loop())

    def stop(self) -> None:
        if self._refresh_task is not None:
            self._refresh_task.cancel()
            self._refresh_task = None
        super().stop()

    async def on_timeout(self) -> None:
        if self._refresh_task is not None:
            self._refresh_task.cancel()
            self._refresh_task = None
        await super().on_timeout()

    async def _refresh_loop(self) -> None:
        while True:
            await asyncio.sleep(PROGRESS_REFRESH_SECONDS)
            if (
                self.message is None
                or self.is_finished()
                or self.player.closed
                or self.player.current is not self._track
            ):
                return
            self._sync_labels()
            try:
                await self.message.edit(embed=embeds.now_playing(self.player), view=self)
            except discord.NotFound:
                return  # deleted by someone
            except discord.HTTPException as exc:
                log.debug("Refreshing the now-playing message failed: %r", exc)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if self.player.closed:
            await send_error(interaction, "I'm not playing anything anymore.")
            return False
        ensure_listener(interaction, self.player)  # MusicError goes to on_error
        return True

    def _sync_labels(self) -> None:
        self.toggle_pause.label = "Resume" if self.player.is_paused else "Pause"
        self.toggle_pause.emoji = "▶️" if self.player.is_paused else "⏸️"
        self.cycle_loop.label = f"Loop: {self.player.queue.loop}"

    async def _redraw(self, interaction: discord.Interaction) -> None:
        self._sync_labels()
        await interaction.response.edit_message(embed=embeds.now_playing(self.player), view=self)

    @discord.ui.button(label="Pause", emoji="⏸️", style=discord.ButtonStyle.secondary)
    async def toggle_pause(
        self, interaction: discord.Interaction, _: discord.ui.Button[Any]
    ) -> None:
        if self.player.is_paused:
            self.player.resume()
        else:
            self.player.pause()
        await self._redraw(interaction)

    @discord.ui.button(label="Skip", emoji="⏭️", style=discord.ButtonStyle.primary)
    async def skip(self, interaction: discord.Interaction, _: discord.ui.Button[Any]) -> None:
        track = self.player.skip()
        await interaction.response.send_message(
            f"⏭️ {interaction.user.mention} skipped **{escape(track.title)}**."
        )

    @discord.ui.button(label="Stop", emoji="⏹️", style=discord.ButtonStyle.danger)
    async def stop_playback(
        self, interaction: discord.Interaction, _: discord.ui.Button[Any]
    ) -> None:
        self.player.stop()
        await interaction.response.send_message(
            f"⏹️ {interaction.user.mention} stopped playback and cleared the queue."
        )

    @discord.ui.button(label="Loop: off", emoji="🔁", style=discord.ButtonStyle.secondary)
    async def cycle_loop(self, interaction: discord.Interaction, _: discord.ui.Button[Any]) -> None:
        self.player.set_loop(_NEXT_LOOP[self.player.queue.loop])
        await self._redraw(interaction)


class QueueView(_InvokerOnlyView):
    def __init__(self, player: GuildPlayer, invoker_id: int, page: int) -> None:
        super().__init__(invoker_id, timeout=180)
        self.player = player
        self.page = page
        self._sync_buttons()

    def _sync_buttons(self) -> None:
        pages = embeds.queue_page_count(self.player)
        self.page = min(max(self.page, 1), pages)
        self.previous_page.disabled = self.page <= 1
        self.next_page.disabled = self.page >= pages

    async def _show(self, interaction: discord.Interaction) -> None:
        self._sync_buttons()
        await interaction.response.edit_message(
            embed=embeds.queue_page(self.player, self.page), view=self
        )

    @discord.ui.button(label="Previous", emoji="◀️", style=discord.ButtonStyle.secondary)
    async def previous_page(
        self, interaction: discord.Interaction, _: discord.ui.Button[Any]
    ) -> None:
        self.page -= 1
        await self._show(interaction)

    @discord.ui.button(label="Next", emoji="▶️", style=discord.ButtonStyle.secondary)
    async def next_page(self, interaction: discord.Interaction, _: discord.ui.Button[Any]) -> None:
        self.page += 1
        await self._show(interaction)


PickCallback = Callable[[discord.Interaction, Track], Awaitable[None]]


class _ResultSelect(discord.ui.Select["SearchView"]):
    async def callback(self, interaction: discord.Interaction) -> None:
        assert self.view is not None  # set when the select is added to a view
        await self.view.picked(interaction, int(self.values[0]))


class SearchView(_InvokerOnlyView):
    def __init__(self, results: list[Track], invoker_id: int, on_pick: PickCallback) -> None:
        super().__init__(invoker_id, timeout=60)
        self.results = results
        self.on_pick = on_pick
        self.add_item(
            _ResultSelect(
                placeholder="Pick a song",
                options=[
                    discord.SelectOption(
                        label=truncate(track.title, 100),
                        description=truncate(
                            f"{track.artist or 'Unknown'} · {format_duration(track.duration)}", 100
                        ),
                        value=str(index),
                    )
                    for index, track in enumerate(results)
                ],
            )
        )

    async def picked(self, interaction: discord.Interaction, index: int) -> None:
        track = self.results[index]
        self.stop()
        await interaction.response.edit_message(
            content=f"Picked **{escape(track.title)}**.", embed=None, view=None
        )
        await self.on_pick(interaction, track)
