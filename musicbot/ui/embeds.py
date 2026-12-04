"""Embed builders."""

from __future__ import annotations

import math
import time
from collections.abc import Iterable, Sequence
from typing import Any

import discord
from discord import app_commands

from musicbot.audio.player import GuildPlayer
from musicbot.audio.track import Track
from musicbot.ui.format import escape, format_duration, md_link, progress_bar

COLOR = discord.Color.from_rgb(88, 101, 242)
QUEUE_PAGE_SIZE = 10

_LOOP_LABELS = {"off": "off", "track": "🔂 track", "queue": "🔁 queue"}


def track_line(track: Track) -> str:
    artist = f" · {escape(track.artist, 60)}" if track.artist else ""
    return f"{md_link(track.title, track.link)}{artist}"


def duration_label(track: Track) -> str:
    return "🔴 LIVE" if track.is_live else format_duration(track.duration)


def now_playing(player: GuildPlayer) -> discord.Embed:
    track = player.current
    if track is None:
        return discord.Embed(description="Nothing is playing.", color=COLOR)

    embed = discord.Embed(title="Now playing", description=track_line(track), color=COLOR)
    if player.is_loading:
        embed.add_field(name="Progress", value="Loading…", inline=False)
    elif track.is_live:
        embed.add_field(name="Progress", value="🔴 LIVE", inline=False)
    else:
        state = "⏸️" if player.is_paused else "▶️"
        position = player.position
        value = (
            f"{state} {progress_bar(position, track.duration)} "
            f"`{format_duration(position)} / {format_duration(track.duration)}`"
        )
        if track.duration and not player.is_paused:
            # Discord renders this relative to the viewer's clock and counts it down itself.
            ends = int(time.time() + track.duration - position)
            value += f" · ends <t:{ends}:R>"
        embed.add_field(name="Progress", value=value, inline=False)
    embed.add_field(name="Requested by", value=f"<@{track.requester_id}>")
    embed.add_field(name="Loop", value=_LOOP_LABELS[player.queue.loop])
    embed.add_field(name="Volume", value=f"{player.volume}%")
    embed.set_footer(text=f"{len(player.queue)} in queue")
    return embed


def queue_page_count(player: GuildPlayer) -> int:
    return max(math.ceil(len(player.queue) / QUEUE_PAGE_SIZE), 1)


def queue_page(player: GuildPlayer, page: int) -> discord.Embed:
    """``page`` is 1-based and clamped to the valid range."""
    pages = queue_page_count(player)
    page = min(max(page, 1), pages)
    tracks = list(player.queue)
    start = (page - 1) * QUEUE_PAGE_SIZE

    lines: list[str] = []
    if player.current is not None:
        lines.append(f"**Now:** {track_line(player.current)} `{duration_label(player.current)}`\n")
    if tracks:
        lines.extend(
            f"`{start + offset + 1}.` {track_line(track)} `{duration_label(track)}`"
            for offset, track in enumerate(tracks[start : start + QUEUE_PAGE_SIZE])
        )
    else:
        lines.append("The queue is empty. Add songs with `/play`.")

    total = player.queue.total_duration
    embed = discord.Embed(title="Queue", description="\n".join(lines), color=COLOR)
    embed.set_footer(
        text=(
            f"Page {page}/{pages} · {len(tracks)} tracks · "
            f"{format_duration(total) if total is not None else 'unknown length'} · "
            f"loop: {player.queue.loop}"
        )
    )
    return embed


def added(
    tracks: Sequence[Track],
    added_count: int,
    *,
    title: str | None,
    position: int | None,
    notices: Sequence[str],
) -> discord.Embed:
    """Confirmation for /play. ``position`` is None when the track starts right away."""
    if title is None and added_count == 1:
        track = tracks[0]
        where = "Playing now" if position is None else f"Queued at position {position}"
        description = f"{where}: {track_line(track)} `{duration_label(track)}`"
    else:
        name = escape(title or "playlist")
        description = f"Queued **{added_count}** tracks from **{name}**."
    skipped = len(tracks) - added_count
    lines = [description]
    if skipped:
        lines.append(f"{skipped} tracks didn't fit, the queue is full.")
    lines.extend(notices)
    return discord.Embed(description="\n".join(lines), color=COLOR)


def command_usage(command: app_commands.Command[Any, ..., Any]) -> str:
    """``/move <source> <destination>``; optional parameters in brackets."""
    params = " ".join(
        f"<{param.display_name}>" if param.required else f"[{param.display_name}]"
        for param in command.parameters
    )
    return f"/{command.qualified_name} {params}".rstrip()


def help_page(commands: Iterable[app_commands.Command[Any, ..., Any]]) -> discord.Embed:
    lines = [f"`{command_usage(command)}` {command.description}" for command in commands]
    embed = discord.Embed(title="Commands", description="\n".join(lines), color=COLOR)
    embed.set_footer(
        text="<required> [optional] · Only people in my voice channel can control playback."
    )
    return embed
