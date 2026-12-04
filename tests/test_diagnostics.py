"""Event-loop stall and late-interaction logging."""

from __future__ import annotations

import asyncio
import datetime
import logging
import time
from types import SimpleNamespace
from typing import cast

import discord
import pytest

from musicbot import diagnostics


async def run_watchdog(body: float, *, block: bool) -> None:
    task = asyncio.create_task(diagnostics.watch_event_loop(interval=0.01, threshold=0.15))
    await asyncio.sleep(0.03)
    if block:
        time.sleep(body)  # noqa: ASYNC251 - blocking the loop on purpose
    await asyncio.sleep(0.05)
    task.cancel()


async def test_watchdog_logs_a_blocked_loop(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="musicbot.diagnostics"):
        await run_watchdog(0.4, block=True)
    assert any("Event loop was blocked" in record.message for record in caplog.records)


async def test_watchdog_is_quiet_otherwise(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="musicbot.diagnostics"):
        await run_watchdog(0, block=False)
    assert caplog.records == []


def fake_interaction(age: float) -> discord.Interaction:
    created = discord.utils.utcnow() - datetime.timedelta(seconds=age)
    return cast(
        discord.Interaction,
        SimpleNamespace(
            created_at=created,
            type=discord.InteractionType.component,
            data={"custom_id": "queue-next"},
        ),
    )


def test_interaction_delay() -> None:
    interaction = fake_interaction(0)
    later = interaction.created_at + datetime.timedelta(seconds=2.5)
    assert diagnostics.interaction_delay(interaction, later) == pytest.approx(2.5)


def test_only_late_interactions_are_logged(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="musicbot.diagnostics"):
        diagnostics.log_if_late(fake_interaction(0.1))
        assert caplog.records == []
        diagnostics.log_if_late(fake_interaction(3))
    [record] = caplog.records
    assert "component (queue-next)" in record.message
