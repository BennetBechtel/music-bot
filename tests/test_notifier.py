"""ChannelNotifier and the self-refreshing "Now playing" message."""

from __future__ import annotations

import asyncio
from typing import Any, cast

import discord
import pytest

from musicbot.audio.player import GuildPlayer
from musicbot.audio.queue import TrackQueue
from musicbot.ui import views
from musicbot.ui.notifier import ChannelNotifier
from tests.helpers import make_track


class FakeMessage:
    def __init__(self) -> None:
        self.edits = 0
        self.deleted = False

    async def edit(self, **_: Any) -> None:
        self.edits += 1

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


@pytest.fixture(autouse=True)
def fast_refresh(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(views, "PROGRESS_REFRESH_SECONDS", 0.01)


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
