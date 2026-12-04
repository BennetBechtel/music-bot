"""YouTube lookups through yt-dlp.

yt-dlp is synchronous and slow (network plus JavaScript challenges solved by Deno), so
every call runs in a worker thread, with a semaphore to bound how many run at once.
A new ``YoutubeDL`` is created per call because instances are not thread-safe.
"""

from __future__ import annotations

import asyncio
import dataclasses
import logging
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import yt_dlp

from musicbot.audio.track import Stream, Track
from musicbot.errors import MusicError

log = logging.getLogger(__name__)

MATCH_TOLERANCE = 15
"""Seconds a YouTube result may differ from the Spotify duration to count as a match."""

_MAX_CONCURRENT = 4
_MAX_AVAILABILITY_WAIT = 30.0
_UNAVAILABLE_TITLES = frozenset({"[Private video]", "[Deleted video]", "[Unavailable video]"})
# "ERROR: [youtube] <video id>: <message>"; the id is only stripped after an extractor tag.
_ERROR_PREFIX_RE = re.compile(r"^(?:ERROR:\s*)?(?:\[[^\]]+\]\s*(?:[\w-]+:\s+)?)?")


class _YtDlpLogger:
    """Routes yt-dlp output into logging. Errors are raised as exceptions and handled by
    the caller, so they are only logged at debug level here to avoid duplicates."""

    def debug(self, message: str) -> None:
        log.debug("%s", message)

    def info(self, message: str) -> None:
        log.debug("%s", message)

    def warning(self, message: str) -> None:
        log.warning("%s", message)

    def error(self, message: str) -> None:
        log.debug("%s", message)


_BASE_PARAMS: dict[str, Any] = {
    "quiet": True,
    "no_warnings": False,
    "noprogress": True,
    "skip_download": True,
    "socket_timeout": 15,
    "logger": _YtDlpLogger(),
}
_FLAT_PARAMS: dict[str, Any] = {"extract_flat": "in_playlist"}
_AUDIO_PARAMS: dict[str, Any] = {"format": "bestaudio[ext=webm]/bestaudio/best", "noplaylist": True}


@dataclass(frozen=True, slots=True)
class Playlist:
    title: str
    tracks: list[Track]
    total: int
    """Number of entries the playlist has, which can exceed ``len(tracks)``."""


class YouTubeClient:
    def __init__(self) -> None:
        self._semaphore = asyncio.Semaphore(_MAX_CONCURRENT)

    async def search(self, query: str, requester_id: int, limit: int = 1) -> list[Track]:
        info = await self._extract(f"ytsearch{limit}:{query}", _FLAT_PARAMS)
        tracks = _entries_to_tracks(info, requester_id)
        if not tracks:
            raise MusicError("No YouTube results for that search.")
        return tracks

    async def video(self, url: str, requester_id: int) -> Track:
        info = await self._extract(url, _AUDIO_PARAMS)
        track = _track_from_info(info, requester_id)
        if track is None:
            raise MusicError("That video isn't available.")
        return track

    async def playlist(self, url: str, requester_id: int, limit: int) -> Playlist:
        info = await self._extract(url, {**_FLAT_PARAMS, "playlistend": limit})
        tracks = _entries_to_tracks(info, requester_id)
        if not tracks:
            raise MusicError("That playlist is empty or private.")
        total = info.get("playlist_count")
        return Playlist(
            title=str(info.get("title") or "YouTube playlist"),
            tracks=tracks,
            total=total if isinstance(total, int) else len(tracks),
        )

    async def resolve_stream(self, track: Track) -> Stream:
        """Find the audio stream for a track, matching Spotify tracks to a video first."""
        url = track.url
        if url is None:
            assert track.search_query is not None  # guaranteed by Track.__post_init__
            candidates = await self.search(track.search_query, track.requester_id, limit=5)
            url = choose_match(candidates, track.duration).url
            assert url is not None  # search results always carry a URL

        info = await self._extract(url, _AUDIO_PARAMS)
        stream_url = info.get("url")
        if not isinstance(stream_url, str):
            raise MusicError("No playable audio stream found.")

        matched = _track_from_info(info, track.requester_id)
        resolved = dataclasses.replace(
            track,
            url=url,
            duration=track.duration or (matched.duration if matched else None),
            is_live=matched.is_live if matched else track.is_live,
        )
        headers = info.get("http_headers")
        user_agent = headers.get("User-Agent") if isinstance(headers, dict) else None
        await _wait_until_available(info.get("available_at"))
        ext = info.get("ext")
        return Stream(
            stream_url,
            resolved,
            user_agent if isinstance(user_agent, str) else None,
            container=ext if isinstance(ext, str) else None,
        )

    async def _extract(self, target: str, params: dict[str, Any]) -> dict[str, Any]:
        async with self._semaphore:
            return await asyncio.to_thread(_extract_sync, target, params)


async def _wait_until_available(available_at: object) -> None:
    """YouTube stream URLs answer 403 until ``available_at`` (a few seconds after
    extraction). yt-dlp's own downloader waits for it; ffmpeg doesn't, so wait here."""
    if not isinstance(available_at, int | float):
        return
    delay = min(available_at - time.time(), _MAX_AVAILABILITY_WAIT)
    if delay > 0:
        log.debug("Stream available in %.1fs", delay)
        await asyncio.sleep(delay)


def choose_match(candidates: Sequence[Track], duration: int | None) -> Track:
    """First candidate whose length is within the tolerance, else the first candidate."""
    if duration is not None:
        for candidate in candidates:
            if (
                candidate.duration is not None
                and abs(candidate.duration - duration) <= MATCH_TOLERANCE
            ):
                return candidate
    return candidates[0]


def clean_error(message: str) -> str:
    """Turn ``ERROR: [youtube] abc: Video unavailable`` into ``Video unavailable``."""
    first_line = message.strip().splitlines()[0] if message.strip() else ""
    cleaned = _ERROR_PREFIX_RE.sub("", first_line, count=1).strip()
    return (cleaned or "YouTube lookup failed.")[:200]


def _extract_sync(target: str, params: dict[str, Any]) -> dict[str, Any]:
    try:
        with yt_dlp.YoutubeDL({**_BASE_PARAMS, **params}) as ydl:
            info = ydl.extract_info(target, download=False)
    except yt_dlp.utils.YoutubeDLError as exc:
        log.info("yt-dlp failed for %s: %s", target, exc)
        raise MusicError(clean_error(str(exc))) from exc
    if not isinstance(info, dict):
        raise MusicError("YouTube returned nothing for that.")
    return info


def _entries_to_tracks(info: dict[str, Any], requester_id: int) -> list[Track]:
    entries = info.get("entries") or []
    tracks = (_track_from_info(entry, requester_id) for entry in entries if isinstance(entry, dict))
    return [track for track in tracks if track is not None]


def _track_from_info(info: dict[str, Any], requester_id: int) -> Track | None:
    title = info.get("title")
    if not isinstance(title, str) or not title or title in _UNAVAILABLE_TITLES:
        return None
    url = _watch_url(info)
    if url is None:
        return None
    duration = info.get("duration")
    artist = info.get("channel") or info.get("uploader")
    return Track(
        title=title,
        requester_id=requester_id,
        link=url,
        artist=artist if isinstance(artist, str) else None,
        duration=round(duration) if isinstance(duration, int | float) and duration > 0 else None,
        url=url,
        is_live=info.get("live_status") == "is_live" or info.get("is_live") is True,
    )


def _watch_url(info: dict[str, Any]) -> str | None:
    video_id = info.get("id")
    if isinstance(video_id, str) and video_id:
        return f"https://www.youtube.com/watch?v={video_id}"
    for key in ("webpage_url", "url"):
        value = info.get(key)
        if isinstance(value, str) and value.startswith("https://"):
            return value
    return None
