"""Track and stream value objects."""

from __future__ import annotations

import time
from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class Track:
    """A queued song.

    YouTube tracks carry a playable ``url`` right away. Spotify tracks only carry a
    ``search_query`` and get matched to a YouTube video just before they play; the
    matched track (with ``url`` set) replaces them for loops.
    """

    title: str
    requester_id: int
    link: str
    """Page shown to users (YouTube video or Spotify track)."""
    artist: str | None = None
    duration: int | None = None
    """Length in seconds, None when unknown."""
    url: str | None = None
    """Playable YouTube URL, None until matched."""
    search_query: str | None = None
    is_live: bool = False

    def __post_init__(self) -> None:
        if self.url is None and self.search_query is None:
            raise ValueError("a track needs either a url or a search query")


@dataclass(frozen=True, slots=True)
class Stream:
    """Short-lived audio URL for a track (YouTube stream URLs expire after hours)."""

    url: str
    track: Track
    user_agent: str | None = None
    created: float = field(default_factory=time.monotonic)
    container: str | None = None
    """File extension of the audio, e.g. ``webm``."""
    head: bytes | None = field(default=None, repr=False)
    """Start of the audio file, downloaded ahead of time (see ``audio.prebuffer``)."""
    size: int | None = None
    """Total file size in bytes, when known from prebuffering."""

    @property
    def age(self) -> float:
        return time.monotonic() - self.created
