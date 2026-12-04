"""Logs that tell a blocked bot apart from a slow Discord: event-loop stalls, late interactions."""

from __future__ import annotations

import asyncio
import datetime
import logging
from typing import Any, cast

import discord

log = logging.getLogger(__name__)

LOOP_CHECK_INTERVAL = 0.25
LOOP_STALL_THRESHOLD = 0.5
"""Seconds the event loop may be late before it's logged as blocked."""
LATE_INTERACTION_SECONDS = 1.0
"""Seconds between a click and the bot receiving it before it's logged as late."""


async def watch_event_loop(
    interval: float = LOOP_CHECK_INTERVAL, threshold: float = LOOP_STALL_THRESHOLD
) -> None:
    """Run forever; log a warning whenever the loop wakes up more than ``threshold`` late."""
    loop = asyncio.get_running_loop()
    while True:
        start = loop.time()
        await asyncio.sleep(interval)
        stall = loop.time() - start - interval
        if stall > threshold:
            log.warning("Event loop was blocked for %.1f s", stall)


def interaction_delay(
    interaction: discord.Interaction, now: datetime.datetime | None = None
) -> float:
    """Seconds from Discord creating the interaction to now (depends on the host's clock)."""
    return ((now or discord.utils.utcnow()) - interaction.created_at).total_seconds()


def log_if_late(interaction: discord.Interaction) -> None:
    delay = interaction_delay(interaction)
    if delay <= LATE_INTERACTION_SECONDS:
        return
    data = cast(dict[str, Any], interaction.data or {})
    what = data.get("custom_id") or data.get("name") or "?"
    log.warning(
        "Interaction %s (%s) reached the bot %.1f s after the click",
        interaction.type.name,
        what,
        delay,
    )
