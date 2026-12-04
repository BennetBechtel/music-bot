"""GuildPlayer against a fake voice client.

The fake calls ``after`` from a separate thread, like discord.py's audio player does, so
the thread hand-off in the player is exercised for real.
"""

from __future__ import annotations

import asyncio
import dataclasses
import threading
from collections.abc import Awaitable, Callable
from types import SimpleNamespace
from typing import Any, cast

import discord
import pytest

from musicbot.audio import player as player_module
from musicbot.audio.player import GuildPlayer
from musicbot.audio.prebuffer import PrebufferedReader
from musicbot.audio.queue import LoopMode
from musicbot.audio.track import Stream, Track
from musicbot.errors import MusicError
from tests.helpers import make_track

BOT_ID = 99


class FakeFFmpeg(discord.AudioSource):
    def __init__(
        self, source: Any, *, before_options: str, options: str, pipe: bool = False
    ) -> None:
        self.source = source
        self.url = "pipe" if pipe else source
        self.before_options = before_options

    def read(self) -> bytes:
        return b""


class FakeVoice:
    def __init__(self) -> None:
        self.guild = SimpleNamespace(id=1)
        self.user = SimpleNamespace(id=BOT_ID)
        self.channel = SimpleNamespace(
            id=10, mention="#music", voice_states={BOT_ID: None, 5: None}
        )
        self.sources: list[FakeFFmpeg] = []
        self.connected = True
        self._after: Callable[[Exception | None], Any] | None = None
        self._playing = False
        self._paused = False

    def play(self, source: discord.PCMVolumeTransformer[FakeFFmpeg], *, after: Any) -> None:
        assert not self._playing, "play() while already playing"
        self.sources.append(source.original)
        self._after = after
        self._playing, self._paused = True, False

    def is_playing(self) -> bool:
        return self._playing and not self._paused

    def is_paused(self) -> bool:
        return self._playing and self._paused

    def is_connected(self) -> bool:
        return self.connected

    def pause(self) -> None:
        self._paused = True

    def resume(self) -> None:
        self._paused = False

    def stop(self) -> None:
        if self._playing:
            self.finish()

    def finish(self, error: Exception | None = None) -> None:
        """The current source ends (naturally, or with ``error``)."""
        self._playing = self._paused = False
        after = self._after
        assert after is not None
        thread = threading.Thread(target=after, args=(error,))
        thread.start()
        thread.join()

    async def disconnect(self, *, force: bool = False) -> None:
        self.stop()
        self.connected = False


class FakeResolver:
    def __init__(self) -> None:
        self.release = asyncio.Event()
        self.release.set()
        self.calls: list[str] = []

    async def resolve_stream(self, track: Track) -> Stream:
        self.calls.append(track.title)
        await self.release.wait()
        if track.title == "BAD":
            raise MusicError("Video unavailable")
        return Stream(f"stream:{track.title}", track)


class FakeEvents:
    def __init__(self) -> None:
        self.log: list[str] = []
        self.state_changes = 0

    def state_changed(self, player: GuildPlayer) -> None:
        self.state_changes += 1

    async def track_started(self, player: GuildPlayer, track: Track) -> None:
        self.log.append(f"start {track.title}")

    async def track_failed(self, player: GuildPlayer, track: Track, reason: str) -> None:
        self.log.append(f"fail {track.title}: {reason}")

    async def player_closed(self, player: GuildPlayer, reason: str | None) -> None:
        self.log.append(f"closed: {reason}")


async def no_prebuffer(stream: Stream) -> Stream:
    return stream


class Harness:
    def __init__(
        self,
        idle_timeout: float = 5,
        *,
        prefetch_count: int = 3,
        prebuffer: Callable[[Stream], Awaitable[Stream]] = no_prebuffer,
    ) -> None:
        self.voice = FakeVoice()
        self.resolver = FakeResolver()
        self.events = FakeEvents()
        self.closed: list[GuildPlayer] = []
        self.player = GuildPlayer(
            cast(discord.VoiceClient, self.voice),
            resolver=self.resolver,
            events=self.events,
            on_close=self.closed.append,
            idle_timeout=idle_timeout,
            volume=50,
            max_queue=10,
            prefetch_count=prefetch_count,
            prebuffer=prebuffer,
        )

    @property
    def played(self) -> list[str]:
        return [source.url.removeprefix("stream:") for source in self.voice.sources]


@pytest.fixture(autouse=True)
def fake_ffmpeg(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(discord, "FFmpegPCMAudio", FakeFFmpeg)
    # The fake ends sources instantly; only the dedicated test checks early-end detection.
    monkeypatch.setattr(player_module, "_MIN_PLAY_SECONDS", 0.0)


async def until(condition: Callable[[], bool]) -> None:
    """Wait until ``condition`` holds; the player exposes no events to wait on."""
    async with asyncio.timeout(2):
        while not condition():  # noqa: ASYNC110
            await asyncio.sleep(0.005)


async def started(h: Harness, count: int) -> None:
    await until(lambda: len(h.voice.sources) == count and h.voice.is_playing())


async def test_plays_queue_in_order_then_idles() -> None:
    h = Harness()
    h.player.start()
    h.player.enqueue([make_track("A"), make_track("B")])
    await started(h, 1)
    assert h.player.current is not None
    assert h.player.current.title == "A"
    h.voice.finish()
    await started(h, 2)
    h.voice.finish()
    await until(lambda: h.player.current is None)
    assert h.played == ["A", "B"]
    assert h.events.log == ["start A", "start B"]
    assert not h.player.closed
    await h.player.close()


async def test_idle_timeout_leaves() -> None:
    h = Harness(idle_timeout=0.05)
    h.player.start()
    await until(lambda: h.player.closed and bool(h.closed))
    assert not h.voice.connected
    assert h.events.log[-1].startswith("closed: Nothing to play")


async def test_skip_and_track_loop() -> None:
    h = Harness()
    h.player.set_loop(LoopMode.TRACK)
    h.player.start()
    h.player.enqueue([make_track("A"), make_track("B")])
    await started(h, 1)
    h.voice.finish()  # finished naturally: repeats
    await started(h, 2)
    assert h.player.skip().title == "A"  # skipped: moves on despite track loop
    await started(h, 3)
    assert h.played == ["A", "A", "B"]
    await h.player.close()


async def test_queue_loop_cycles() -> None:
    h = Harness()
    h.player.set_loop(LoopMode.QUEUE)
    h.player.start()
    h.player.enqueue([make_track("A"), make_track("B")])
    for count in range(1, 5):
        await started(h, count)
        h.voice.finish()
    await started(h, 5)
    assert h.played == ["A", "B", "A", "B", "A"]
    await h.player.close()


async def test_seek_restarts_same_track_without_new_announcement() -> None:
    h = Harness()
    h.player.start()
    h.player.enqueue([make_track("A", duration=300), make_track("B")])
    await started(h, 1)
    h.player.seek(90)
    await started(h, 2)
    assert h.played == ["A", "A"]
    assert "-ss 90.00" in h.voice.sources[1].before_options
    assert h.player.position >= 90
    assert h.events.log == ["start A"]
    assert h.events.state_changes == 1  # reported once the seeked source plays
    with pytest.raises(MusicError, match="only 5:00 long"):
        h.player.seek(300)
    await h.player.close()


async def test_pause_resume_tracks_position() -> None:
    h = Harness()
    h.player.start()
    h.player.enqueue([make_track("A")])
    await started(h, 1)
    h.player.pause()
    assert h.player.is_paused
    frozen = h.player.position
    await asyncio.sleep(0.05)
    assert h.player.position == frozen
    with pytest.raises(MusicError, match="Already paused"):
        h.player.pause()
    h.player.resume()
    assert not h.player.is_paused
    with pytest.raises(MusicError, match="isn't paused"):
        h.player.resume()
    assert h.events.state_changes == 2  # failed attempts report nothing
    await h.player.close()


async def test_stop_clears_queue_but_stays() -> None:
    h = Harness()
    h.player.set_loop(LoopMode.QUEUE)
    h.player.start()
    h.player.enqueue([make_track("A"), make_track("B")])
    await started(h, 1)
    h.player.stop()
    await until(lambda: h.player.current is None)
    assert len(h.player.queue) == 0  # stopped track is not re-queued by the loop
    assert not h.player.closed
    with pytest.raises(MusicError, match="Nothing is playing"):
        h.player.skip()
    await h.player.close()


async def test_failed_track_is_reported_and_skipped() -> None:
    h = Harness()
    h.player.start()
    h.player.enqueue([make_track("BAD"), make_track("B")])
    await started(h, 1)
    assert h.played == ["B"]
    assert h.events.log == ["fail BAD: Video unavailable", "start B"]
    await h.player.close()


async def test_playback_error_retries_once_then_reports() -> None:
    h = Harness()
    h.player.start()
    h.player.enqueue([make_track("A"), make_track("B")])
    await started(h, 1)
    h.voice.finish(RuntimeError("ffmpeg died"))
    await started(h, 2)  # retried with a fresh stream
    assert h.played == ["A", "A"]
    h.voice.finish(RuntimeError("ffmpeg died again"))
    await started(h, 3)
    assert h.played == ["A", "A", "B"]
    assert h.events.log == ["start A", "fail A: The stream stopped working.", "start B"]
    await h.player.close()


async def test_retry_recovers_from_one_error() -> None:
    h = Harness()
    h.player.start()
    h.player.enqueue([make_track("A")])
    await started(h, 1)
    h.voice.finish(RuntimeError("403"))
    await started(h, 2)
    h.voice.finish()
    await until(lambda: h.player.current is None)
    assert h.events.log == ["start A"]
    await h.player.close()


async def test_instant_end_counts_as_broken_stream(monkeypatch: pytest.MonkeyPatch) -> None:
    # ffmpeg reports an HTTP 403 as an immediate, error-free end of stream.
    monkeypatch.setattr(player_module, "_MIN_PLAY_SECONDS", 5.0)
    h = Harness()
    h.player.set_loop(LoopMode.TRACK)
    h.player.start()
    h.player.enqueue([make_track("A", duration=200), make_track("B", duration=200)])
    await started(h, 1)
    h.voice.finish()
    await started(h, 2)
    h.voice.finish()
    await started(h, 3)
    # Not looped despite track loop: a broken track must not spin forever.
    assert h.played == ["A", "A", "B"]
    assert h.events.log == ["start A", "fail A: The stream stopped working.", "start B"]
    await h.player.close()


async def test_short_track_ending_is_not_a_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(player_module, "_MIN_PLAY_SECONDS", 5.0)
    h = Harness()
    h.player.start()
    h.player.enqueue([make_track("A", duration=3)])
    await started(h, 1)
    h.voice.finish()
    await until(lambda: h.player.current is None)
    assert h.played == ["A"]
    assert h.events.log == ["start A"]
    await h.player.close()


async def test_next_track_is_prefetched_while_playing() -> None:
    h = Harness()
    h.player.start()
    h.player.enqueue([make_track("A"), make_track("B")])
    await started(h, 1)
    await until(lambda: h.resolver.calls == ["A", "B"])
    h.voice.finish()
    await started(h, 2)
    assert h.resolver.calls == ["A", "B"]  # B came from the prefetch
    await h.player.close()


async def test_prefetch_follows_queue_changes() -> None:
    h = Harness()
    h.player.start()
    h.player.enqueue([make_track("A"), make_track("B")])
    await started(h, 1)
    await until(lambda: h.resolver.calls == ["A", "B"])
    h.player.enqueue([make_track("C")], front=True)
    await until(lambda: h.resolver.calls == ["A", "B", "C"])
    h.voice.finish()
    await started(h, 2)
    assert h.played == ["A", "C"]
    await h.player.close()


async def test_prefetches_the_next_few_tracks() -> None:
    h = Harness(prefetch_count=2)
    h.player.start()
    h.player.enqueue([make_track(name) for name in "ABCD"])
    await started(h, 1)
    await until(lambda: h.resolver.calls == ["A", "B", "C"])
    h.voice.finish()
    await started(h, 2)
    await until(lambda: h.resolver.calls == ["A", "B", "C", "D"])  # D moved into range
    h.voice.finish()
    await started(h, 3)
    assert h.played == ["A", "B", "C"]
    assert h.resolver.calls == ["A", "B", "C", "D"]  # C came from the prefetch
    await h.player.close()


async def test_prefetch_can_be_turned_off() -> None:
    h = Harness(prefetch_count=0)
    h.player.start()
    h.player.enqueue([make_track("A"), make_track("B")])
    await started(h, 1)
    await asyncio.sleep(0.02)
    assert h.resolver.calls == ["A"]
    await h.player.close()


async def test_clearing_the_queue_cancels_prefetches() -> None:
    h = Harness()
    h.player.start()
    h.player.enqueue([make_track("A")])
    await started(h, 1)
    h.resolver.release.clear()
    h.player.enqueue([make_track("B"), make_track("C")])
    await until(lambda: h.resolver.calls == ["A", "B"])
    tasks = [task for _, task in h.player._prefetched]
    h.player.queue.clear()
    await asyncio.sleep(0)
    assert all(task.cancelled() for task in tasks)
    assert h.player._prefetched == []
    await h.player.close()


async def test_prebuffered_stream_plays_through_a_pipe() -> None:
    async def prebuffer(stream: Stream) -> Stream:
        return dataclasses.replace(stream, head=b"head", size=100)

    h = Harness(prebuffer=prebuffer)
    h.player.start()
    h.player.enqueue([make_track("A"), make_track("B")])
    await started(h, 1)
    assert h.played == ["A"]  # nothing prefetched for the first track: plain URL
    await until(lambda: len(h.player._prefetched) == 1 and h.player._prefetched[0][1].done())
    h.voice.finish()
    await started(h, 2)
    source = h.voice.sources[1]
    assert source.url == "pipe"
    assert isinstance(source.source, PrebufferedReader)
    assert source.before_options == "-nostdin"
    await h.player.close()
    assert source.source.closed


async def test_failed_pipe_retries_with_a_fresh_url() -> None:
    async def prebuffer(stream: Stream) -> Stream:
        return dataclasses.replace(stream, head=b"head", size=100)

    h = Harness(prebuffer=prebuffer)
    h.player.start()
    h.player.enqueue([make_track("A", duration=1000), make_track("B", duration=1000)])
    await started(h, 1)
    await until(lambda: len(h.player._prefetched) == 1 and h.player._prefetched[0][1].done())
    h.voice.finish()
    await started(h, 2)
    reader = h.voice.sources[1].source
    assert isinstance(reader, PrebufferedReader)
    reader.failed = True  # the connection behind the head broke for good
    h.voice.finish()
    await started(h, 3)
    assert h.played == ["A", "pipe", "B"]
    assert h.resolver.calls == ["A", "B", "B"]  # resolved again for the retry
    assert h.events.log == ["start A", "start B"]  # a retry, not a new track
    await h.player.close()


async def test_track_loop_reuses_stream() -> None:
    h = Harness()
    h.player.set_loop(LoopMode.TRACK)
    h.player.start()
    h.player.enqueue([make_track("A")])
    for count in range(1, 4):
        await started(h, count)
        h.voice.finish()
    await started(h, 4)
    assert h.resolver.calls == ["A"]
    await h.player.close()


async def test_skip_while_loading_aborts_the_track() -> None:
    h = Harness()
    h.resolver.release.clear()
    h.player.start()
    h.player.enqueue([make_track("A"), make_track("B")])
    await until(lambda: h.player.is_loading)
    assert h.player.skip().title == "A"
    h.resolver.release.set()
    await started(h, 1)
    assert h.played == ["B"]
    await h.player.close()


async def test_skip_to() -> None:
    h = Harness()
    h.player.start()
    h.player.enqueue([make_track(name) for name in "ABCD"])
    await started(h, 1)
    h.player.skip_to(2)  # queue is B C D -> jump to C
    await started(h, 2)
    assert h.played == ["A", "C"]
    assert [track.title for track in h.player.queue] == ["D"]
    await h.player.close()


async def test_volume_applies_to_playing_source() -> None:
    h = Harness()
    h.player.start()
    h.player.enqueue([make_track("A")])
    await started(h, 1)
    h.player.set_volume(120)
    assert h.player.volume == 120
    source = h.player._source
    assert source is not None
    assert source.volume == pytest.approx(1.2)
    h.player.set_loop(LoopMode.QUEUE)
    assert h.events.state_changes == 2
    await h.player.close()


async def test_close_disconnects_and_notifies_once() -> None:
    h = Harness()
    h.player.start()
    h.player.enqueue([make_track("A")])
    await started(h, 1)
    await h.player.close("bye")
    await h.player.close("again")
    assert h.player.closed
    assert not h.voice.connected
    assert h.closed == [h.player]
    assert h.events.log == ["start A", "closed: bye"]


async def test_leaves_when_alone() -> None:
    h = Harness(idle_timeout=0.05)
    h.player.start()
    h.player.enqueue([make_track("A", duration=1000)])
    await started(h, 1)
    h.voice.channel.voice_states = {BOT_ID: None}
    h.player.refresh_listeners()
    await until(lambda: h.player.closed and bool(h.closed))
    assert h.events.log[-1] == "closed: Everyone left the voice channel, so I left too."


async def test_someone_returning_cancels_leave() -> None:
    h = Harness(idle_timeout=0.1)
    h.player.start()
    h.player.enqueue([make_track("A", duration=1000)])
    await started(h, 1)
    h.voice.channel.voice_states = {BOT_ID: None}
    h.player.refresh_listeners()
    h.voice.channel.voice_states = {BOT_ID: None, 5: None}
    h.player.refresh_listeners()
    await asyncio.sleep(0.2)
    assert not h.player.closed
    await h.player.close()


async def test_lost_voice_connection_closes_player(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(player_module, "_RECONNECT_GRACE", 0.1)
    h = Harness()
    h.player.start()
    h.player.enqueue([make_track("A"), make_track("B")])
    await started(h, 1)
    h.voice.connected = False
    h.voice.finish()
    # B can't start without a connection; the player gives up after the grace period.
    await until(lambda: h.player.closed)
    assert h.played == ["A"]


async def test_close_during_teardown_lets_it_finish() -> None:
    h = Harness(idle_timeout=0.01)
    disconnect_started = asyncio.Event()
    finish_disconnect = asyncio.Event()

    async def slow_disconnect(*, force: bool = False) -> None:
        disconnect_started.set()
        await finish_disconnect.wait()
        h.voice.connected = False

    h.voice.disconnect = slow_disconnect  # type: ignore[method-assign]
    h.player.start()
    await disconnect_started.wait()  # idle timeout hit, teardown is disconnecting
    closing = asyncio.create_task(h.player.close("shutdown"))
    await asyncio.sleep(0.01)
    finish_disconnect.set()
    await closing
    assert h.closed == [h.player]  # cleanup ran to the end
    assert h.events.log[-1].startswith("closed: Nothing to play")
