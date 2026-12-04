"""Text helpers for durations, timestamps and Discord markdown. Pure functions."""

from __future__ import annotations

import discord


def format_duration(seconds: float | None) -> str:
    """``75`` -> ``1:15``, ``3725`` -> ``1:02:05``, None -> ``?:??``."""
    if seconds is None:
        return "?:??"
    total = max(int(seconds), 0)
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def parse_timestamp(text: str) -> int:
    """Parse ``90``, ``1:30`` or ``1:02:03`` into seconds. Raises ValueError."""
    parts = text.strip().split(":")
    if not 1 <= len(parts) <= 3 or not all(part.isdigit() for part in parts):
        raise ValueError(f"not a timestamp: {text!r}")
    numbers = [int(part) for part in parts]
    # Every part after the first is a sub-unit and must stay below 60.
    if any(number >= 60 for number in numbers[1:]):
        raise ValueError(f"not a timestamp: {text!r}")
    seconds = 0
    for number in numbers:
        seconds = seconds * 60 + number
    return seconds


PROGRESS_WIDTH = 18
MIN_REFRESH_SECONDS = 5.0
MAX_REFRESH_SECONDS = 15.0
"""Bounds for redrawing a progress bar: Discord rate-limits edits to about 5 per 5 s."""


def progress_bar(position: float, duration: int | None, width: int = PROGRESS_WIDTH) -> str:
    if not duration:
        return "▬" * width
    filled = min(int(position / duration * width), width - 1)
    return "▬" * filled + "🔘" + "▬" * (width - filled - 1)


def next_refresh_delay(position: float, duration: int | None, width: int = PROGRESS_WIDTH) -> float:
    """Seconds until the knob of ``progress_bar`` moves to the next cell, within the bounds."""
    if not duration:
        return MAX_REFRESH_SECONDS
    cell = duration / width
    until_next = (int(position / cell) + 1) * cell - position
    return min(max(until_next, MIN_REFRESH_SECONDS), MAX_REFRESH_SECONDS)


def truncate(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def escape(text: str, limit: int = 100) -> str:
    """Make untrusted text (video titles) safe for markdown and link labels."""
    escaped = discord.utils.escape_markdown(truncate(text, limit))
    return escaped.replace("[", "\\[").replace("]", "\\]")


def md_link(text: str, url: str, limit: int = 100) -> str:
    return f"[{escape(text, limit)}]({url})"
