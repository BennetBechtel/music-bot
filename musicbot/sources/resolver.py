"""Turns what a user typed into tracks.

Only YouTube and Spotify URLs are accepted. Anything else that looks like a URL is
rejected instead of being handed to yt-dlp, whose generic extractor would otherwise let
any Discord user make the bot fetch arbitrary (including LAN-internal) addresses.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum, auto
from urllib.parse import parse_qs, urlsplit

from musicbot.audio.track import Track
from musicbot.errors import MusicError
from musicbot.sources import spotify
from musicbot.sources.spotify import SpotifyClient, SpotifyRef
from musicbot.sources.youtube import YouTubeClient

_YOUTUBE_HOSTS = frozenset({"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"})
_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_LIST_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_PATH_VIDEO_RE = re.compile(r"^/(?:shorts|live|embed)/(?P<id>[A-Za-z0-9_-]{11})/?$")


class InputKind(Enum):
    SEARCH = auto()
    YOUTUBE_VIDEO = auto()
    YOUTUBE_PLAYLIST = auto()
    SPOTIFY = auto()
    SPOTIFY_SHORT_LINK = auto()
    UNSUPPORTED_URL = auto()


@dataclass(frozen=True, slots=True)
class Classified:
    kind: InputKind
    value: str
    """Search text, canonical YouTube URL, or the original Spotify link."""


@dataclass(frozen=True, slots=True)
class Resolved:
    tracks: list[Track]
    title: str | None = None
    """Playlist or album name, None for a single track."""
    notices: list[str] = field(default_factory=list)


def classify(text: str) -> Classified:
    text = text.strip()
    if spotify.parse_ref(text) is not None:
        return Classified(InputKind.SPOTIFY, text)
    if spotify.is_short_link(text):
        return Classified(InputKind.SPOTIFY_SHORT_LINK, text)

    parts = urlsplit(text)
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        return Classified(InputKind.SEARCH, text)

    host = (parts.hostname or "").lower()
    query = parse_qs(parts.query)
    video_id: str | None = None
    if host == "youtu.be":
        video_id = parts.path.strip("/")
    elif host in _YOUTUBE_HOSTS:
        path_match = _PATH_VIDEO_RE.match(parts.path)
        if parts.path == "/playlist" and _LIST_ID_RE.match(query.get("list", [""])[0]):
            playlist_id = query["list"][0]
            return Classified(
                InputKind.YOUTUBE_PLAYLIST, f"https://www.youtube.com/playlist?list={playlist_id}"
            )
        if parts.path == "/watch":
            video_id = query.get("v", [""])[0]
        elif path_match is not None:
            video_id = path_match["id"]

    if video_id is not None and _VIDEO_ID_RE.match(video_id):
        # Canonical URL: drops list=/index= so a watch link from inside a playlist plays
        # just that video, and nothing but the id reaches yt-dlp.
        return Classified(InputKind.YOUTUBE_VIDEO, f"https://www.youtube.com/watch?v={video_id}")
    return Classified(InputKind.UNSUPPORTED_URL, text)


class Resolver:
    def __init__(self, youtube: YouTubeClient, spotify_client: SpotifyClient, max_playlist: int):
        self._youtube = youtube
        self._spotify = spotify_client
        self._max_playlist = max_playlist

    async def resolve(self, text: str, requester_id: int) -> Resolved:
        classified = classify(text)
        match classified.kind:
            case InputKind.SEARCH:
                tracks = await self._youtube.search(classified.value, requester_id)
                return Resolved(tracks[:1])
            case InputKind.YOUTUBE_VIDEO:
                return Resolved([await self._youtube.video(classified.value, requester_id)])
            case InputKind.YOUTUBE_PLAYLIST:
                return await self._youtube_playlist(classified.value, requester_id)
            case InputKind.SPOTIFY:
                ref = spotify.parse_ref(classified.value)
                assert ref is not None  # classify() checked it
                return await self._spotify_collection(ref, requester_id)
            case InputKind.SPOTIFY_SHORT_LINK:
                ref = await self._spotify.expand_short_link(classified.value)
                return await self._spotify_collection(ref, requester_id)
            case InputKind.UNSUPPORTED_URL:
                raise MusicError("Only YouTube and Spotify links are supported, or search by name.")

    async def _youtube_playlist(self, url: str, requester_id: int) -> Resolved:
        playlist = await self._youtube.playlist(url, requester_id, self._max_playlist)
        notices = []
        if playlist.total > len(playlist.tracks):
            notices.append(
                f"Only the first {len(playlist.tracks)} of {playlist.total} tracks were loaded."
            )
        return Resolved(playlist.tracks, playlist.title, notices)

    async def _spotify_collection(self, ref: SpotifyRef, requester_id: int) -> Resolved:
        collection = await self._spotify.fetch(ref)
        tracks = [
            Track(
                title=item.title,
                requester_id=requester_id,
                link=item.url or ref.url,
                artist=item.artists or None,
                duration=round(item.duration_ms / 1000) if item.duration_ms else None,
                search_query=f"{item.artists} - {item.title}" if item.artists else item.title,
            )
            for item in collection.tracks[: self._max_playlist]
        ]
        notices = []
        if collection.possibly_truncated:
            notices.append(
                f"Spotify only shares the first {spotify.EMBED_PLAYLIST_LIMIT} tracks of a "
                "playlist without a login, so longer playlists are cut off."
            )
        if len(collection.tracks) > len(tracks):
            notices.append(f"Only the first {len(tracks)} tracks were loaded.")
        is_single = ref.kind is spotify.SpotifyKind.TRACK
        return Resolved(tracks, None if is_single else collection.name, notices)
