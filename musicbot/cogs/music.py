"""Slash commands."""

from __future__ import annotations

import logging
from typing import Literal

import discord
from discord import app_commands
from discord.ext import commands

from musicbot.audio.manager import PlayerManager
from musicbot.audio.player import GuildPlayer
from musicbot.audio.queue import LoopMode
from musicbot.audio.track import Track
from musicbot.checks import ensure_can_join, ensure_listener, user_voice_channel
from musicbot.errors import MusicError
from musicbot.sources.resolver import Resolved, Resolver
from musicbot.sources.youtube import YouTubeClient
from musicbot.ui import embeds
from musicbot.ui.format import escape, format_duration, parse_timestamp
from musicbot.ui.notifier import ChannelNotifier
from musicbot.ui.views import NowPlayingView, QueueView, SearchView, send_error

log = logging.getLogger(__name__)

Position = app_commands.Range[int, 1, 100_000]
Query = app_commands.Range[str, 1, 300]


class Music(commands.Cog):
    def __init__(
        self,
        bot: commands.Bot,
        players: PlayerManager,
        resolver: Resolver,
        youtube: YouTubeClient,
    ) -> None:
        self.bot = bot
        self.players = players
        self.resolver = resolver
        self.youtube = youtube

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _player(self, interaction: discord.Interaction) -> GuildPlayer:
        """The server's player, after checking that the user is listening to it."""
        player = self.players.get(_guild_id(interaction))
        if player is None:
            raise MusicError("I'm not in a voice channel.")
        ensure_listener(interaction, player)
        return player

    def _check_can_add(self, interaction: discord.Interaction) -> discord.VoiceChannel:
        """Checks before resolving anything, so bad requests fail fast."""
        channel = user_voice_channel(interaction)
        player = self.players.get(_guild_id(interaction))
        if player is not None:
            ensure_listener(interaction, player)
        else:
            ensure_can_join(channel)
        return channel

    async def _join(
        self, interaction: discord.Interaction, channel: discord.VoiceChannel
    ) -> GuildPlayer:
        text_channel = interaction.channel
        if not isinstance(text_channel, discord.abc.Messageable):
            raise MusicError("Use this command in a text channel.")
        player = await self.players.connect(channel, lambda: ChannelNotifier(text_channel))
        # The player may predate this call (someone else started it meanwhile).
        ensure_listener(interaction, player)
        player.refresh_listeners()
        return player

    async def _add(
        self,
        interaction: discord.Interaction,
        channel: discord.VoiceChannel,
        resolved: Resolved,
        *,
        front: bool,
    ) -> None:
        player = await self._join(interaction, channel)
        starts_now = player.current is None and not len(player.queue)
        count = player.enqueue(resolved.tracks, front=front)
        position = None if starts_now else (1 if front else len(player.queue) - count + 1)
        await interaction.followup.send(
            embed=embeds.added(
                resolved.tracks,
                count,
                title=resolved.title,
                position=position,
                notices=resolved.notices,
            )
        )

    async def _play(self, interaction: discord.Interaction, query: str, *, front: bool) -> None:
        channel = self._check_can_add(interaction)
        await interaction.response.defer(thinking=True)
        resolved = await self.resolver.resolve(query, interaction.user.id)
        await self._add(interaction, channel, resolved, front=front)

    # ------------------------------------------------------------------
    # Adding music
    # ------------------------------------------------------------------

    @app_commands.command(description="Play a song or playlist: a name, YouTube or Spotify link")
    @app_commands.describe(query="Song name, YouTube link, or Spotify track/album/playlist link")
    @app_commands.guild_only()
    async def play(self, interaction: discord.Interaction, query: Query) -> None:
        await self._play(interaction, query, front=False)

    @app_commands.command(description="Like /play, but puts it at the front of the queue")
    @app_commands.describe(query="Song name, YouTube link, or Spotify track/album/playlist link")
    @app_commands.guild_only()
    async def playnext(self, interaction: discord.Interaction, query: Query) -> None:
        await self._play(interaction, query, front=True)

    @app_commands.command(description="Search YouTube and pick one of the top results")
    @app_commands.describe(query="What to search for")
    @app_commands.guild_only()
    async def search(self, interaction: discord.Interaction, query: Query) -> None:
        self._check_can_add(interaction)
        await interaction.response.defer(ephemeral=True, thinking=True)
        results = await self.youtube.search(query, interaction.user.id, limit=5)

        async def on_pick(pick_interaction: discord.Interaction, track: Track) -> None:
            channel = self._check_can_add(pick_interaction)
            await self._add(pick_interaction, channel, Resolved([track]), front=False)

        view = SearchView(results, interaction.user.id, on_pick)
        view.message = await interaction.followup.send(
            content="Pick a result:", view=view, ephemeral=True, wait=True
        )

    # ------------------------------------------------------------------
    # Voice
    # ------------------------------------------------------------------

    @app_commands.command(description="Join your voice channel")
    @app_commands.guild_only()
    async def join(self, interaction: discord.Interaction) -> None:
        channel = user_voice_channel(interaction)
        if self.players.get(_guild_id(interaction)) is not None:
            raise MusicError("I'm already in a voice channel.")
        ensure_can_join(channel)
        await interaction.response.defer(thinking=True)
        player = await self._join(interaction, channel)
        await interaction.followup.send(f"Joined {player.channel.mention}.")

    @app_commands.command(description="Leave the voice channel and clear the queue")
    @app_commands.guild_only()
    async def leave(self, interaction: discord.Interaction) -> None:
        player = self._player(interaction)
        await interaction.response.defer(thinking=True)
        await player.close()
        await interaction.followup.send("👋 Left the voice channel.")

    # ------------------------------------------------------------------
    # Playback
    # ------------------------------------------------------------------

    @app_commands.command(description="Pause playback")
    @app_commands.guild_only()
    async def pause(self, interaction: discord.Interaction) -> None:
        self._player(interaction).pause()
        await interaction.response.send_message("⏸️ Paused.")

    @app_commands.command(description="Resume playback")
    @app_commands.guild_only()
    async def resume(self, interaction: discord.Interaction) -> None:
        self._player(interaction).resume()
        await interaction.response.send_message("▶️ Resumed.")

    @app_commands.command(description="Skip the current track")
    @app_commands.guild_only()
    async def skip(self, interaction: discord.Interaction) -> None:
        track = self._player(interaction).skip()
        await interaction.response.send_message(f"⏭️ Skipped **{escape(track.title)}**.")

    @app_commands.command(description="Jump to a position in the queue")
    @app_commands.describe(position="Queue position to play next")
    @app_commands.guild_only()
    async def skipto(self, interaction: discord.Interaction, position: Position) -> None:
        player = self._player(interaction)
        player.skip_to(position)
        await interaction.response.send_message(f"⏭️ Jumped to position {position}.")

    @app_commands.command(description="Stop playback and clear the queue")
    @app_commands.guild_only()
    async def stop(self, interaction: discord.Interaction) -> None:
        self._player(interaction).stop()
        await interaction.response.send_message("⏹️ Stopped and cleared the queue.")

    @app_commands.command(description="Jump to a time in the current track")
    @app_commands.describe(timestamp="Time like 1:30 or 90")
    @app_commands.guild_only()
    async def seek(self, interaction: discord.Interaction, timestamp: str) -> None:
        try:
            seconds = parse_timestamp(timestamp)
        except ValueError:
            raise MusicError("Use a time like `1:30`, `1:02:03` or `90`.") from None
        self._player(interaction).seek(seconds)
        await interaction.response.send_message(f"⏩ Jumped to `{format_duration(seconds)}`.")

    @app_commands.command(description="Show or set the volume")
    @app_commands.describe(level="Volume in percent (0-150)")
    @app_commands.guild_only()
    async def volume(
        self, interaction: discord.Interaction, level: app_commands.Range[int, 0, 150] | None = None
    ) -> None:
        player = self._player(interaction)
        if level is None:
            await interaction.response.send_message(f"🔊 Volume is {player.volume}%.")
            return
        player.set_volume(level)
        await interaction.response.send_message(f"🔊 Volume set to {level}%.")

    @app_commands.command(description="Set the loop mode")
    @app_commands.describe(mode="off, repeat the current track, or repeat the whole queue")
    @app_commands.guild_only()
    async def loop(
        self, interaction: discord.Interaction, mode: Literal["off", "track", "queue"]
    ) -> None:
        self._player(interaction).set_loop(LoopMode(mode))
        await interaction.response.send_message(f"🔁 Loop: **{mode}**.")

    @app_commands.command(description="Show the current track")
    @app_commands.guild_only()
    async def nowplaying(self, interaction: discord.Interaction) -> None:
        player = self.players.get(_guild_id(interaction))
        if player is None or player.current is None:
            raise MusicError("Nothing is playing.")
        view = NowPlayingView(player, timeout=300)
        await interaction.response.send_message(embed=embeds.now_playing(player), view=view)
        view.message = await interaction.original_response()

    # ------------------------------------------------------------------
    # Queue
    # ------------------------------------------------------------------

    @app_commands.command(description="Show the queue")
    @app_commands.describe(page="Page number")
    @app_commands.guild_only()
    async def queue(self, interaction: discord.Interaction, page: Position = 1) -> None:
        player = self.players.get(_guild_id(interaction))
        if player is None:
            raise MusicError("I'm not in a voice channel.")
        view = QueueView(player, interaction.user.id, page)
        await interaction.response.send_message(
            embed=embeds.queue_page(player, view.page), view=view
        )
        view.message = await interaction.original_response()

    @app_commands.command(description="Remove a track from the queue")
    @app_commands.describe(position="Queue position of the track")
    @app_commands.guild_only()
    async def remove(self, interaction: discord.Interaction, position: Position) -> None:
        track = self._player(interaction).queue.remove(position)
        await interaction.response.send_message(f"🗑️ Removed **{escape(track.title)}**.")

    @app_commands.command(description="Move a track to another position in the queue")
    @app_commands.describe(source="Current position", destination="New position")
    @app_commands.guild_only()
    async def move(
        self, interaction: discord.Interaction, source: Position, destination: Position
    ) -> None:
        player = self._player(interaction)
        track = player.queue.move(source, destination)
        new_position = list(player.queue).index(track) + 1
        await interaction.response.send_message(
            f"↕️ Moved **{escape(track.title)}** to position {new_position}."
        )

    @app_commands.command(description="Shuffle the queue")
    @app_commands.guild_only()
    async def shuffle(self, interaction: discord.Interaction) -> None:
        player = self._player(interaction)
        if len(player.queue) < 2:
            raise MusicError("Need at least two queued tracks to shuffle.")
        player.queue.shuffle()
        await interaction.response.send_message(f"🔀 Shuffled {len(player.queue)} tracks.")

    @app_commands.command(description="Clear the queue (keeps the current track playing)")
    @app_commands.guild_only()
    async def clear(self, interaction: discord.Interaction) -> None:
        player = self._player(interaction)
        count = len(player.queue)
        player.queue.clear()
        await interaction.response.send_message(f"🧹 Removed {count} tracks from the queue.")

    # ------------------------------------------------------------------
    # Info
    # ------------------------------------------------------------------

    @app_commands.command(description="Show all commands")
    async def help(self, interaction: discord.Interaction) -> None:
        # Built from the registered commands, so it always matches what exists.
        commands_ = [
            command
            for command in self.walk_app_commands()
            if isinstance(command, app_commands.Command)
        ]
        await interaction.response.send_message(embed=embeds.help_page(commands_), ephemeral=True)

    # ------------------------------------------------------------------
    # Events
    # ------------------------------------------------------------------

    @commands.Cog.listener()
    async def on_voice_state_update(
        self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState
    ) -> None:
        player = self.players.get(member.guild.id)
        if player is None:
            return
        if self.bot.user is not None and member.id == self.bot.user.id:
            if after.channel is None:
                await player.close("I was disconnected from the voice channel.")
                return
            player.refresh_listeners()  # moved to another channel
        elif player.channel in (before.channel, after.channel):
            player.refresh_listeners()

    @commands.Cog.listener()
    async def on_guild_remove(self, guild: discord.Guild) -> None:
        player = self.players.get(guild.id)
        if player is not None:
            await player.close()

    async def cog_app_command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        original = error.original if isinstance(error, app_commands.CommandInvokeError) else error
        if isinstance(original, MusicError):
            message = str(original)
        elif isinstance(original, app_commands.CheckFailure):
            message = "You can't use this command here."
        else:
            command = interaction.command.qualified_name if interaction.command else "?"
            log.error("Command /%s failed", command, exc_info=original)
            message = "Something went wrong, sorry."
        try:
            await send_error(interaction, message)
        except discord.HTTPException:
            log.warning("Couldn't report an error for interaction %s", interaction.id)


def _guild_id(interaction: discord.Interaction) -> int:
    if interaction.guild_id is None:
        raise MusicError("This only works in a server.")
    return interaction.guild_id
