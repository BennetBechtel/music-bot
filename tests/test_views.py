"""The buttons of the "Now playing" message."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, cast

import discord
import pytest

from musicbot.audio.player import GuildPlayer
from musicbot.audio.queue import TrackQueue
from musicbot.errors import MusicError
from musicbot.ui.views import NowPlayingView, QueueView
from tests.helpers import make_track


class FakePlayer:
    def __init__(self) -> None:
        self.current = make_track("A")
        self.closed = False
        self.is_paused = False
        self.is_loading = False
        self.position = 0.0
        self.volume = 50
        self.queue = TrackQueue(10)
        self.queue.add([make_track("B"), make_track("C")])
        self.channel = SimpleNamespace(id=1, mention="#music")


class FakeResponse:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    def is_done(self) -> bool:
        return bool(self.sent)

    async def send_message(self, content: str | None = None, **kwargs: Any) -> None:
        self.sent.append({"content": content, **kwargs})


class FakeInteraction:
    """A click by someone who isn't in the bot's voice channel (not even a Member)."""

    def __init__(self, custom_id: str | None) -> None:
        self.user = SimpleNamespace(id=42)
        self.data = {"custom_id": custom_id}
        self.response = FakeResponse()
        self.message = object()

    async def original_response(self) -> object:
        return self.message


def make_view() -> NowPlayingView:
    return NowPlayingView(cast(GuildPlayer, FakePlayer()))


def buttons(view: NowPlayingView) -> list[discord.ui.Button[NowPlayingView]]:
    return [item for item in view.children if isinstance(item, discord.ui.Button)]


async def test_buttons_are_emoji_only_with_queue_last() -> None:
    view = make_view()
    assert [str(button.emoji) for button in buttons(view)] == ["⏸️", "⏭️", "⏹️", "🔁", "📜"]
    assert all(button.label is None for button in buttons(view))


async def test_pause_button_switches_emoji() -> None:
    view = make_view()
    cast(FakePlayer, view.player).is_paused = True
    view._sync_labels()
    assert str(view.toggle_pause.emoji) == "▶️"
    assert view.toggle_pause.label is None


async def test_queue_button_is_open_to_non_listeners_but_controls_are_not() -> None:
    view = make_view()
    queue_click = cast(discord.Interaction, FakeInteraction(view.show_queue.custom_id))
    assert await view.interaction_check(queue_click)
    pause_click = cast(discord.Interaction, FakeInteraction(view.toggle_pause.custom_id))
    with pytest.raises(MusicError, match="#music"):
        await view.interaction_check(pause_click)


async def test_queue_button_needs_a_running_player() -> None:
    view = make_view()
    cast(FakePlayer, view.player).closed = True
    fake = FakeInteraction(view.show_queue.custom_id)
    assert not await view.interaction_check(cast(discord.Interaction, fake))
    assert fake.response.sent[0]["content"] == "I'm not playing anything anymore."


async def test_queue_button_replies_only_to_the_clicker() -> None:
    view = make_view()
    fake = FakeInteraction(view.show_queue.custom_id)
    await view.show_queue.callback(cast(discord.Interaction, fake))
    [sent] = fake.response.sent
    assert sent["ephemeral"] is True
    assert "B" in (sent["embed"].description or "")
    queue_view = sent["view"]
    assert isinstance(queue_view, QueueView)
    assert queue_view.invoker_id == 42
    assert queue_view.message is fake.message
