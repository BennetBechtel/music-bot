"""Spotify tracks, albums and playlists, read from the public embed page.

Since February 2026 the Web API only returns playlist contents to Development Mode apps
for playlists the logged-in user owns. The embed page (what websites show in an iframe)
works for every public playlist without credentials, but is not an official API: it lists
at most 100 tracks of a playlist and may change without notice.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Any
from urllib.parse import urlsplit

import aiohttp

from musicbot.errors import MusicError

log = logging.getLogger(__name__)

EMBED_PLAYLIST_LIMIT = 100
"""The embed page never lists more tracks than this for a playlist."""

_ID = r"[A-Za-z0-9]{22}"
_URL_RE = re.compile(
    rf"^https?://open\.spotify\.com/(?:intl-[a-z]{{2}}(?:-[a-z]{{2}})?/)?(?:embed/)?"
    rf"(?P<kind>track|album|playlist)/(?P<id>{_ID})(?:[/?#].*)?$",
    re.IGNORECASE,
)
_URI_RE = re.compile(rf"^spotify:(?P<kind>track|album|playlist):(?P<id>{_ID})$", re.IGNORECASE)
_SHORT_LINK_HOSTS = frozenset({"spotify.link", "spotify.app.link"})
_NEXT_DATA_RE = re.compile(
    r'<script id="__NEXT_DATA__" type="application/json">(?P<json>.*?)</script>', re.DOTALL
)
_HEADERS = {
    # The embed page is served to browsers; a browser user agent gets the full page.
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/142.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en",
}
_TIMEOUT = aiohttp.ClientTimeout(total=15)
_MAX_REDIRECTS = 3


class SpotifyKind(StrEnum):
    TRACK = "track"
    ALBUM = "album"
    PLAYLIST = "playlist"


@dataclass(frozen=True, slots=True)
class SpotifyRef:
    kind: SpotifyKind
    id: str

    @property
    def url(self) -> str:
        return f"https://open.spotify.com/{self.kind}/{self.id}"

    @property
    def embed_url(self) -> str:
        return f"https://open.spotify.com/embed/{self.kind}/{self.id}"


@dataclass(frozen=True, slots=True)
class SpotifyTrack:
    id: str
    title: str
    artists: str
    """Display string, e.g. ``Eurythmics, Annie Lennox``."""
    duration_ms: int | None

    @property
    def url(self) -> str | None:
        return f"https://open.spotify.com/track/{self.id}" if self.id else None


@dataclass(frozen=True, slots=True)
class SpotifyCollection:
    ref: SpotifyRef
    name: str
    tracks: tuple[SpotifyTrack, ...]

    @property
    def possibly_truncated(self) -> bool:
        return self.ref.kind is SpotifyKind.PLAYLIST and len(self.tracks) >= EMBED_PLAYLIST_LIMIT


class SpotifyParseError(ValueError):
    """The embed page did not have the expected structure."""


class SpotifyNotFoundError(LookupError):
    """Spotify served its "page not found" page (with HTTP 200)."""


def parse_ref(text: str) -> SpotifyRef | None:
    """Parse an open.spotify.com URL or a ``spotify:`` URI. None if it is neither."""
    text = text.strip()
    match = _URL_RE.match(text) or _URI_RE.match(text)
    if match is None:
        return None
    return SpotifyRef(SpotifyKind(match["kind"].lower()), match["id"])


def is_short_link(text: str) -> bool:
    parts = urlsplit(text.strip())
    return parts.scheme in {"http", "https"} and (parts.hostname or "") in _SHORT_LINK_HOSTS


def parse_embed(html: str, ref: SpotifyRef) -> SpotifyCollection:
    """Extract name and tracks from an embed page.

    Raises SpotifyNotFoundError for missing or private content and SpotifyParseError when
    the page structure is not what this parser knows.
    """
    match = _NEXT_DATA_RE.search(html)
    if match is None:
        raise SpotifyParseError("no __NEXT_DATA__ script in the page")
    try:
        page_props = json.loads(match["json"])["props"]["pageProps"]
        if isinstance(page_props, dict) and page_props.get("status") == 404:
            raise SpotifyNotFoundError(ref.url)
        entity = page_props["state"]["data"]["entity"]
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        raise SpotifyParseError(f"unexpected page data: {exc!r}") from exc
    if not isinstance(entity, dict):
        raise SpotifyParseError("entity is not an object")

    name = _str(entity.get("name")) or _str(entity.get("title")) or "Spotify"

    if ref.kind is SpotifyKind.TRACK:
        artists = ", ".join(
            _str(artist.get("name"))
            for artist in entity.get("artists") or []
            if isinstance(artist, dict) and _str(artist.get("name"))
        )
        track = _track(ref.id, name, artists, entity.get("duration"))
        return SpotifyCollection(ref, name, (track,))

    track_list = entity.get("trackList")
    if not isinstance(track_list, list):
        raise SpotifyParseError("trackList missing")
    tracks = tuple(
        _track(
            _track_id(item),
            _str(item.get("title")),
            _str(item.get("subtitle")),
            item.get("duration"),
        )
        for item in track_list
        if _is_music(item)
    )
    return SpotifyCollection(ref, name, tracks)


class SpotifyClient:
    def __init__(self, session: aiohttp.ClientSession) -> None:
        self._session = session

    async def fetch(self, ref: SpotifyRef) -> SpotifyCollection:
        try:
            async with self._session.get(
                ref.embed_url, headers=_HEADERS, timeout=_TIMEOUT
            ) as response:
                if response.status == 404:
                    raise _not_found(ref)
                if response.status != 200:
                    raise MusicError(
                        f"Spotify answered with HTTP {response.status}, try again later."
                    )
                html = await response.text()
        except (aiohttp.ClientError, TimeoutError) as exc:
            log.warning("Spotify request for %s failed: %r", ref.url, exc)
            raise MusicError("Couldn't reach Spotify, try again later.") from exc

        try:
            collection = parse_embed(html, ref)
        except SpotifyNotFoundError:
            raise _not_found(ref) from None
        except SpotifyParseError as exc:
            log.error("Couldn't parse the Spotify embed page for %s: %s", ref.url, exc)
            raise MusicError(
                "Couldn't read that Spotify link (Spotify may have changed their page)."
            ) from exc
        if not collection.tracks:
            raise MusicError(f"That Spotify {ref.kind} has no playable tracks.")
        return collection

    async def expand_short_link(self, url: str) -> SpotifyRef:
        """Follow a spotify.link redirect chain, only ever through Spotify's own hosts."""
        current = url.strip()
        for _ in range(_MAX_REDIRECTS):
            try:
                async with self._session.get(
                    current, headers=_HEADERS, timeout=_TIMEOUT, allow_redirects=False
                ) as response:
                    location = response.headers.get("Location")
            except (aiohttp.ClientError, TimeoutError) as exc:
                log.warning("Spotify short link %s failed: %r", current, exc)
                raise MusicError("Couldn't reach Spotify, try again later.") from exc
            if location is None:
                break
            ref = parse_ref(location)
            if ref is not None:
                return ref
            if not is_short_link(location):
                break
            current = location
        raise MusicError("That spotify.link doesn't point to a track, album or playlist.")


def _not_found(ref: SpotifyRef) -> MusicError:
    return MusicError(f"That Spotify {ref.kind} doesn't exist or isn't public.")


def _track(track_id: str, title: str, artists: str, duration: object) -> SpotifyTrack:
    duration_ms = duration if isinstance(duration, int) and duration > 0 else None
    # The embed joins artists with a comma and a non-breaking space.
    return SpotifyTrack(track_id, title, artists.replace("\u00a0", " "), duration_ms)


def _is_music(item: object) -> bool:
    """Playlists can contain podcast episodes; only music is searchable on YouTube."""
    return (
        isinstance(item, dict)
        and item.get("entityType", "track") == "track"
        and bool(_str(item.get("title")))
    )


def _track_id(item: dict[str, Any]) -> str:
    uri = _str(item.get("uri"))
    return uri.rsplit(":", 1)[-1] if uri.startswith("spotify:track:") else ""


def _str(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""
