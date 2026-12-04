"""ChannelNotifier and the self-refreshing "Now playing" message."""

from __future__ import annotations

import asyncio
from typing import Any, cast

import discord
import pytest

from musicbot.audio.player import GuildPlayer
from musicbot.audio.queue import TrackQueue
from musicbot.ui import embeds, views
from musicbot.ui.notifier import ChannelNotifier
from tests.helpers import make_track


class FakeMessage:
    def __init__(self) -> None:
        self.edits = 0
        self.deleted = False
        self.embeds: list[discord.Embed] = []

    async def edit(self, **kwargs: Any) -> None:
        self.edits += 1
        self.embeds.append(kwargs["embed"])

    async def delete(self) -> None:
        self.deleted = True


class FakeChannel:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []
        self.messages: list[FakeMessage] = []

    async def send(self, content: str | None = None, **kwargs: Any) -> FakeMessage:
        self.sent.append({"content": content, **kwargs})
        message = FakeMessage()
        self.messages.append(message)
        return message


class FakePlayer:
    def __init__(self) -> None:
        self.current = make_track("A")
        self.closed = False
        self.is_paused = False
        self.is_loading = False
        self.position = 0.0
        self.volume = 50
        self.queue = TrackQueue(10)


@pytest.fixture
def fast_refresh(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(views, "next_refresh_delay", lambda *_: 0.01)
    monkeypatch.setattr(views, "_MIN_EDIT_GAP", 0.0)


@pytest.fixture
def slow_refresh(monkeypatch: pytest.MonkeyPatch) -> None:
    """Timed refreshes never come during a test, so only pokes cause edits."""
    monkeypatch.setattr(views, "next_refresh_delay", lambda *_: 60.0)
    monkeypatch.setattr(views, "_MIN_EDIT_GAP", 0.0)


def setup() -> tuple[ChannelNotifier, FakeChannel, GuildPlayer]:
    channel = FakeChannel()
    player = cast(GuildPlayer, FakePlayer())
    return ChannelNotifier(cast(discord.abc.Messageable, channel)), channel, player


async def test_now_playing_is_silent_but_failures_are_not() -> None:
    notifier, channel, player = setup()
    assert player.current is not None
    await notifier.track_started(player, player.current)
    await notifier.track_failed(player, player.current, "broken")
    assert channel.sent[0]["silent"] is True
    assert channel.sent[1]["silent"] is False
    await notifier.player_closed(player, None)


@pytest.mark.usefixtures("fast_refresh")
async def test_progress_refreshes_until_the_track_changes() -> None:
    notifier, channel, player = setup()
    assert player.current is not None
    await notifier.track_started(player, player.current)
    message = channel.messages[0]
    async with asyncio.timeout(2):
        while message.edits < 2:  # noqa: ASYNC110
            await asyncio.sleep(0.005)
    player.current = make_track("B")
    await asyncio.sleep(0.05)
    edits = message.edits
    await asyncio.sleep(0.05)
    assert message.edits == edits


@pytest.mark.usefixtures("fast_refresh")
async def test_removing_the_message_stops_refreshing() -> None:
    notifier, channel, player = setup()
    assert player.current is not None
    await notifier.track_started(player, player.current)
    await notifier.player_closed(player, None)
    message = channel.messages[0]
    assert message.deleted
    edits = message.edits
    await asyncio.sleep(0.05)
    assert message.edits == edits


@pytest.mark.usefixtures("slow_refresh")
async def test_state_change_redraws_right_away() -> None:
    notifier, channel, player = setup()
    assert player.current is not None
    await notifier.track_started(player, player.current)
    message = channel.messages[0]
    await asyncio.sleep(0.02)
    assert message.edits == 0
    cast(FakePlayer, player).is_paused = True  # e.g. /pause, which posts its own reply
    notifier.state_changed(player)
    async with asyncio.timeout(1):
        while message.edits < 1:  # noqa: ASYNC110
            await asyncio.sleep(0.005)
    assert message.embeds[-1].fields[0].value is not None
    assert message.embeds[-1].fields[0].value.startswith("⏸️")
    await notifier.player_closed(player, None)


@pytest.mark.usefixtures("slow_refresh")
async def test_end_time_is_shown_only_while_playing() -> None:
    _, _, player = setup()
    fake = cast(FakePlayer, player)
    fake.current = make_track("A", duration=200)
    fake.position = 50.0
    progress = embeds.now_playing(player).fields[0].value or ""
    assert "· ends <t:" in progress
    assert progress.endswith(":R>")
    fake.is_paused = True
    progress = embeds.now_playing(player).fields[0].value or ""
    assert "<t:" not in progress
