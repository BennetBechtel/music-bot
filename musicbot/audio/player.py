"""Playback for one server: a single task that pulls tracks off the queue and plays them.

discord.py calls ``after`` from its audio thread when a source ends (naturally, on
``stop()``, or on error). It is handed to the event loop with ``call_soon_threadsafe`` and
wakes the task, which then decides what comes next. Skip, stop and seek all work by
setting intent first and then calling ``VoiceClient.stop()``.
"""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import logging
import shlex
import time
from collections.abc import Awaitable, Callable
from typing import Protocol

import discord
from discord.channel import VocalGuildChannel

from musicbot.audio.prebuffer import PrebufferedReader, fetch_head
from musicbot.audio.queue import EndReason, LoopMode, TrackQueue
from musicbot.audio.track import Stream, Track
from musicbot.errors import MusicError
from musicbot.ui.format import format_duration

log = logging.getLogger(__name__)

_FFMPEG_BEFORE = "-nostdin -reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5"
_FFMPEG_BEFORE_PIPE = "-nostdin"
# YouTube serves audio at whatever level it was uploaded at (its own player normalises,
# the raw stream doesn't). Single-pass EBU R128 loudnorm evens tracks out on the fly;
# discord.py appends -ar 48000, which undoes loudnorm's internal upsampling.
_FFMPEG_OPTIONS = "-vn -af loudnorm=I=-16:TP=-1.5:LRA=11"
_RECONNECT_GRACE = 10.0
"""Seconds to wait for discord.py to re-establish a dropped voice connection."""
_MIN_PLAY_SECONDS = 2.0
"""A track ending sooner than this (with more left) is treated as a broken stream."""
_STREAM_MAX_AGE = 3600.0
"""Stream URLs older than this are resolved again; YouTube's expire after about 6 h."""

Prebuffer = Callable[[Stream], Awaitable[Stream]]


class StreamResolver(Protocol):
    async def resolve_stream(self, track: Track) -> Stream: ...


class PlayerEvents(Protocol):
    """What the player reports back; implemented by the UI layer."""

    async def track_started(self, player: GuildPlayer, track: Track) -> None: ...

    async def track_failed(self, player: GuildPlayer, track: Track, reason: str) -> None: ...

    async def player_closed(self, player: GuildPlayer, reason: str | None) -> None: ...

    def state_changed(self, player: GuildPlayer) -> None:
        """Pause, resume, seek, volume or loop changed; the UI should redraw soon."""


class _VoiceLostError(Exception):
    """The voice connection is gone for good."""


class GuildPlayer:
    def __init__(
        self,
        voice: discord.VoiceClient,
        *,
        resolver: StreamResolver,
        events: PlayerEvents,
        on_close: Callable[[GuildPlayer], None],
        idle_timeout: float,
        volume: int,
        max_queue: int,
        prefetch_count: int = 3,
        prebuffer: Prebuffer = fetch_head,
    ) -> None:
        self.voice = voice
        self.guild_id = voice.guild.id
        self.queue = TrackQueue(max_queue, on_change=self._schedule_prefetch)
        self.current: Track | None = None
        """Track being loaded or played."""

        self._resolver = resolver
        self._events = events
        self._on_close = on_close
        self._idle_timeout = idle_timeout
        self._volume = volume / 100
        self._prefetch_count = prefetch_count
        self._prebuffer = prebuffer

        self._task: asyncio.Task[None] | None = None
        self._alone_task: asyncio.Task[None] | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._wake = asyncio.Event()
        self._source_done = asyncio.Event()
        self._source: discord.PCMVolumeTransformer[discord.FFmpegPCMAudio] | None = None
        self._source_error: Exception | None = None
        self._reader: PrebufferedReader | None = None
        """Feeds ffmpeg when the current source plays from a prebuffered head."""
        self._stream: Stream | None = None
        """Stream of the current/last track, reused when the same track plays again."""
        self._prefetched: list[tuple[Track, asyncio.Task[Stream]]] = []
        """Upcoming tracks being resolved in the background, in queue order."""

        self._end_reason = EndReason.FINISHED
        self._abort_load = False
        self._seek_to: float | None = None
        self._started_at = 0.0
        self._paused_at: float | None = None
        self._closing = False
        self._tearing_down = False
        self._close_reason: str | None = None

    # ------------------------------------------------------------------
    # State
    # ------------------------------------------------------------------

    @property
    def closed(self) -> bool:
        return self._closing

    @property
    def is_paused(self) -> bool:
        return self.voice.is_paused()

    @property
    def is_loading(self) -> bool:
        return self.current is not None and not self._source_active()

    @property
    def volume(self) -> int:
        return round(self._volume * 100)

    @property
    def position(self) -> float:
        """Seconds into the current track."""
        if self.current is None or not self._source_active():
            return 0.0
        return self._elapsed()

    @property
    def channel(self) -> VocalGuildChannel:
        return self.voice.channel

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def start(self) -> None:
        if self._task is not None:
            raise RuntimeError("player already started")
        self._loop = asyncio.get_running_loop()
        self._task = asyncio.create_task(self._run(), name=f"player-{self.guild_id}")

    async def close(self, reason: str | None = None) -> None:
        """Stop playback, leave the channel and wait until everything is cleaned up."""
        if not self._closing:
            self._closing = True
            self._close_reason = reason
        if self._task is not None:
            # Never interrupt a teardown that already runs: it would skip the cleanup.
            if not self._tearing_down:
                self._task.cancel()
            await asyncio.wait({self._task})

    def refresh_listeners(self) -> None:
        """Start or cancel the leave timer depending on whether anyone else is here.

        Uses the voice-state cache, which needs no member intent. Other bots count as
        listeners, so the bot errs on the side of staying.
        """
        own_id = self.voice.user.id
        alone = not any(user_id != own_id for user_id in self.channel.voice_states)
        if alone and self._alone_task is None and not self._closing:
            self._alone_task = asyncio.create_task(self._leave_when_alone())
        elif not alone and self._alone_task is not None:
            self._alone_task.cancel()
            self._alone_task = None

    # ------------------------------------------------------------------
    # Controls (called from commands; raise MusicError with a user-facing message)
    # ------------------------------------------------------------------

    def enqueue(self, tracks: list[Track], *, front: bool = False) -> int:
        added = self.queue.add(tracks, front=front)
        self._wake.set()
        return added

    def pause(self) -> None:
        if self.voice.is_paused():
            raise MusicError("Already paused.")
        if not self.voice.is_playing():
            raise MusicError(_idle_message(self.current))
        self.voice.pause()
        self._paused_at = time.monotonic()
        self._events.state_changed(self)

    def resume(self) -> None:
        if not self.voice.is_paused():
            raise MusicError("Playback isn't paused.")
        self.voice.resume()
        if self._paused_at is not None:
            self._started_at += time.monotonic() - self._paused_at
            self._paused_at = None
        self._events.state_changed(self)

    def skip(self) -> Track:
        return self._end_current(EndReason.SKIPPED)

    def skip_to(self, position: int) -> Track:
        """Jump to a queue position; returns the track that was playing."""
        if self.current is None:
            raise MusicError("Nothing is playing.")
        self.queue.skip_to(position, self.current)
        return self._end_current(EndReason.REMOVED)

    def stop(self) -> None:
        """Clear the queue and end the current track, staying in the channel."""
        self.queue.clear()
        if self.current is not None:
            self._end_current(EndReason.REMOVED)

    def seek(self, seconds: int) -> None:
        track = self.current
        if not self._source_active():
            raise MusicError(_idle_message(track))
        assert track is not None  # a source only plays while a track is current
        if track.is_live:
            raise MusicError("Can't seek in a live stream.")
        if track.duration is not None and seconds >= track.duration:
            raise MusicError(f"The track is only {format_duration(track.duration)} long.")
        self._seek_to = float(seconds)
        self.voice.stop()

    def set_volume(self, percent: int) -> None:
        self._volume = percent / 100
        if self._source is not None:
            self._source.volume = self._volume
        self._events.state_changed(self)

    def set_loop(self, mode: LoopMode) -> None:
        self.queue.loop = mode
        self._events.state_changed(self)

    # ------------------------------------------------------------------
    # Playback task
    # ------------------------------------------------------------------

    async def _run(self) -> None:
        previous: Track | None = None
        reason = EndReason.FINISHED
        try:
            while True:
                track = self.queue.advance(previous, reason)
                if track is None:
                    previous = None
                    self.current = None
                    if not await self._wait_for_tracks():
                        self._close_reason = (
                            f"Nothing to play for {format_duration(self._idle_timeout)}, "
                            "so I left the channel."
                        )
                        return
                    continue
                previous, reason = await self._play(track)
        except _VoiceLostError:
            log.info("Voice connection in guild %s lost", self.guild_id)
        except Exception:
            log.exception("Player for guild %s crashed", self.guild_id)
            self._close_reason = "Something went wrong, so I left the channel."
        finally:
            await self._teardown()

    async def _wait_for_tracks(self) -> bool:
        self._wake.clear()
        if len(self.queue):
            return True
        try:
            await asyncio.wait_for(self._wake.wait(), self._idle_timeout)
        except TimeoutError:
            return False
        return True

    async def _play(self, track: Track) -> tuple[Track, EndReason]:
        """Play one track to its end; returns the (resolved) track and why it ended."""
        self.current = track
        self._end_reason = EndReason.FINISHED
        self._abort_load = False
        stream = await self._load(track, fresh=False)
        if stream is None:
            return track, self._load_failure_reason()

        track = self.current = stream.track
        offset = 0.0
        announced = False
        retried = False
        try:
            while True:
                started = await self._start_source(stream, offset)
                if not announced:
                    announced = True
                    await self._events.track_started(self, track)
                    self._schedule_prefetch()
                else:
                    # Restarted after a seek or a retry: the position jumped.
                    self._events.state_changed(self)
                await self._source_done.wait()
                if self._seek_to is not None:
                    offset, self._seek_to = self._seek_to, None
                    continue
                if not self._stream_failed(track, offset, started):
                    return track, self._end_reason
                if retried:
                    break
                # Most often an expired or not-yet-valid URL: one retry with a fresh one,
                # from where playback stopped.
                retried = True
                offset = self._elapsed()
                log.info("Stream for %r failed (%r), retrying", track.title, self._source_error)
                stream = await self._load(track, fresh=True)
                if stream is None:
                    return track, self._load_failure_reason()
        finally:
            self._source = None
            self._paused_at = None
            self._close_reader()

        log.warning("Playback of %r failed again: %r", track.title, self._source_error)
        self._stream = None
        await self._events.track_failed(self, track, "The stream stopped working.")
        return track, EndReason.REMOVED

    async def _load(self, track: Track, *, fresh: bool) -> Stream | None:
        """Resolve a stream; None if that failed (already reported) or was aborted."""
        try:
            stream = await (self._resolver.resolve_stream(track) if fresh else self._resolve(track))
        except MusicError as exc:
            if not self._abort_load:
                await self._events.track_failed(self, track, str(exc))
            return None
        if self._abort_load:
            return None
        self._stream = stream
        return stream

    def _load_failure_reason(self) -> EndReason:
        # Skipped or stopped while loading keeps that reason; a real failure never loops.
        return self._end_reason if self._abort_load else EndReason.REMOVED

    async def _resolve(self, track: Track) -> Stream:
        """Reuse the current or prefetched stream when possible, else resolve now."""
        stream = self._stream
        if stream is not None and stream.track is track and stream.age < _STREAM_MAX_AGE:
            return stream  # the same track again: track loop, or queue loop of one
        for index, (upcoming, task) in enumerate(self._prefetched):
            if upcoming is track:
                del self._prefetched[index]
                if not task.cancelled():
                    stream = await task
                    if stream.age < _STREAM_MAX_AGE:
                        return stream
                break
        return await self._resolver.resolve_stream(track)

    def _schedule_prefetch(self) -> None:
        """Resolve the next few queued tracks in the background while the current one
        plays, and buffer the start of their audio, so the next songs start without the
        multi-second YouTube lookup. Runs again whenever the queue changes."""
        if self._closing or not self._source_active():
            return
        wanted = list(itertools.islice(self.queue, self._prefetch_count))
        old = self._prefetched
        new: list[tuple[Track, asyncio.Task[Stream]]] = []
        previous: asyncio.Task[Stream] | None = None
        for track in wanted:
            index = next((i for i, (known, _) in enumerate(old) if known is track), None)
            if index is not None:
                task = old.pop(index)[1]
            else:
                task = asyncio.create_task(self._prefetch_one(track, previous))
                task.add_done_callback(_ignore_prefetch_result)
            new.append((track, task))
            previous = task
        for _, task in old:
            task.cancel()
        self._prefetched = new

    async def _prefetch_one(self, track: Track, after: asyncio.Task[Stream] | None) -> Stream:
        # One after another, in queue order: the next track matters most, and parallel
        # lookups would take the yt-dlp slots that users' /play searches need.
        if after is not None:
            await asyncio.wait({after})
        stream = await self._resolver.resolve_stream(track)
        return await self._prebuffer(stream)

    def _stream_failed(self, track: Track, offset: float, started: float) -> bool:
        """Whether the source ended because of a problem rather than the music ending.

        ffmpeg reports a rejected URL (HTTP 403) as an immediate, error-free end of
        stream, so a track that stops within seconds while much more was left counts too.
        """
        if self._end_reason is not EndReason.FINISHED:
            return False  # skipped or stopped on purpose
        if self._source_error is not None:
            return True
        if self._reader is not None and self._reader.failed:
            return True  # the prebuffered pipe lost its connection for good
        played = time.monotonic() - started
        remaining = None if track.duration is None else track.duration - offset
        return played < _MIN_PLAY_SECONDS and (
            remaining is None or remaining > 2 * _MIN_PLAY_SECONDS
        )

    def _elapsed(self) -> float:
        reference = self._paused_at if self._paused_at is not None else time.monotonic()
        return max(reference - self._started_at, 0.0)

    async def _start_source(self, stream: Stream, offset: float) -> float:
        """Start playing ``stream`` at ``offset``; returns the monotonic start time."""
        await self._ensure_connected()
        self._close_reader()
        if stream.head is not None and not offset:
            # Start from the buffered head in memory: no wait for the network.
            self._reader = PrebufferedReader(
                stream.url, stream.head, size=stream.size, user_agent=stream.user_agent
            )
            audio = discord.FFmpegPCMAudio(
                self._reader, pipe=True, before_options=_FFMPEG_BEFORE_PIPE, options=_FFMPEG_OPTIONS
            )
        else:
            before = _FFMPEG_BEFORE
            if stream.user_agent:
                before += f" -user_agent {shlex.quote(stream.user_agent)}"
            if offset:
                before += f" -ss {offset:.2f}"
            audio = discord.FFmpegPCMAudio(
                stream.url, before_options=before, options=_FFMPEG_OPTIONS
            )
        source = discord.PCMVolumeTransformer(audio, volume=self._volume)
        self._source_done.clear()
        self._source_error = None
        self.voice.play(source, after=self._after)
        self._source = source
        now = time.monotonic()
        self._started_at = now - offset
        self._paused_at = None
        return now

    def _close_reader(self) -> None:
        reader, self._reader = self._reader, None
        if reader is not None:
            reader.close()

    async def _ensure_connected(self) -> None:
        deadline = time.monotonic() + _RECONNECT_GRACE
        while not self.voice.is_connected():
            if time.monotonic() >= deadline:
                raise _VoiceLostError
            await asyncio.sleep(0.5)

    def _after(self, error: Exception | None) -> None:
        """Runs in discord.py's audio thread."""
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        # RuntimeError: the loop closed between the check and the call (shutdown).
        with contextlib.suppress(RuntimeError):
            loop.call_soon_threadsafe(self._source_ended, error)

    def _source_ended(self, error: Exception | None) -> None:
        self._source_error = error
        self._source_done.set()

    def _end_current(self, reason: EndReason) -> Track:
        track = self.current
        if track is None:
            raise MusicError("Nothing is playing.")
        self._end_reason = reason
        self._seek_to = None
        if self._source_active():
            self.voice.stop()
        else:
            self._abort_load = True
        return track

    def _source_active(self) -> bool:
        return self.voice.is_playing() or self.voice.is_paused()

    async def _leave_when_alone(self) -> None:
        await asyncio.sleep(self._idle_timeout)
        self._alone_task = None
        await self.close("Everyone left the voice channel, so I left too.")

    async def _teardown(self) -> None:
        self._closing = True
        self._tearing_down = True
        if self._alone_task is not None:
            self._alone_task.cancel()
            self._alone_task = None
        for _, task in self._prefetched:
            task.cancel()
        self._prefetched = []
        self.queue.clear()
        self.current = None
        self._source = None
        self._stream = None
        try:
            await self.voice.disconnect(force=True)
        except Exception:
            log.exception("Disconnecting from voice in guild %s failed", self.guild_id)
        self._on_close(self)
        try:
            await self._events.player_closed(self, self._close_reason)
        except Exception:
            log.exception("Close notification for guild %s failed", self.guild_id)


def _ignore_prefetch_result(task: asyncio.Task[Stream]) -> None:
    """Mark the result as retrieved: a failed or cancelled prefetch is not an error, the
    track is resolved (and any error reported) again when its turn comes."""
    if not task.cancelled():
        task.exception()


def _idle_message(current: Track | None) -> str:
    if current is None:
        return "Nothing is playing."
    return "The track is still loading, try again in a moment."
