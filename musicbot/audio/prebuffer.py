"""Buffering the start of upcoming tracks, so they begin playing without a network wait.

While a song plays, the player downloads the first ~1 MiB (about a minute of YouTube
opus audio) of the next few tracks into memory. When one starts, ffmpeg reads from a
pipe fed by ``PrebufferedReader``: the buffered head first, then the rest of the file
streamed over HTTP from where the head ends.

Only webm is buffered: ffmpeg can't always demux mp4 from a pipe (its index may sit at
the end of the file). Everything else, and every seek or retry, uses the URL directly.
"""

from __future__ import annotations

import dataclasses
import http.client
import io
import logging
import time
import urllib.request
from collections.abc import Callable
from typing import Protocol

import aiohttp

from musicbot.audio.track import Stream

log = logging.getLogger(__name__)

HEAD_BYTES = 1024 * 1024
_HEAD_TIMEOUT = 15.0
_READ_TIMEOUT = 15.0
_READ_SIZE = 64 * 1024
_MAX_RECONNECTS = 5
_RECONNECT_DELAY = 0.5
"""Seconds before the first reconnect; grows with each attempt."""


async def fetch_head(stream: Stream) -> Stream:
    """``stream`` with the start of its audio buffered; unchanged if that isn't possible."""
    if stream.container != "webm" or stream.head is not None:
        return stream
    headers = {"Range": f"bytes=0-{HEAD_BYTES - 1}"}
    if stream.user_agent:
        headers["User-Agent"] = stream.user_agent
    try:
        timeout = aiohttp.ClientTimeout(total=_HEAD_TIMEOUT)
        async with (
            aiohttp.ClientSession(timeout=timeout) as session,
            session.get(stream.url, headers=headers) as response,
        ):
            if response.status not in {200, 206}:
                log.debug("Prebuffer got HTTP %s", response.status)
                return stream
            size = _total_size(response)
            head = await response.content.read(HEAD_BYTES)
    except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
        log.debug("Prebuffering %r failed: %r", stream.track.title, exc)
        return stream
    if not head:
        return stream
    log.debug("Prebuffered %d bytes of %r", len(head), stream.track.title)
    return dataclasses.replace(stream, head=head, size=size)


def _total_size(response: aiohttp.ClientResponse) -> int | None:
    if response.status == 206:
        # "bytes 0-1048575/3456789"; the total may be "*" (unknown).
        total = response.headers.get("Content-Range", "").rpartition("/")[2]
        return int(total) if total.isdigit() else None
    return response.content_length


class _Response(Protocol):
    status: int

    def read(self, size: int, /) -> bytes: ...

    def close(self) -> None: ...


Opener = Callable[[urllib.request.Request], _Response]


def _urlopen(request: urllib.request.Request) -> _Response:
    response: http.client.HTTPResponse = urllib.request.urlopen(request, timeout=_READ_TIMEOUT)
    return response


class PrebufferedReader(io.BufferedIOBase):
    """Blocking file object: the buffered head, then the rest of the file over HTTP.

    Read from discord.py's pipe-writer thread. A dropped connection is resumed from the
    current byte offset; if that keeps failing, ``failed`` is set and the reader ends, so
    the player can retry with a fresh stream URL.
    """

    def __init__(
        self,
        url: str,
        head: bytes,
        *,
        size: int | None,
        user_agent: str | None,
        opener: Opener = _urlopen,
    ) -> None:
        super().__init__()
        self.failed = False
        self._url = url
        self._head = head
        self._size = size
        self._user_agent = user_agent
        self._opener = opener
        self._pos = 0
        self._response: _Response | None = None
        self._stopped = False

    def readable(self) -> bool:
        return True

    def read(self, size: int | None = -1, /) -> bytes:
        if size is None or size < 0:
            size = _READ_SIZE
        if self._pos < len(self._head):
            chunk = self._head[self._pos : self._pos + size]
            self._pos += len(chunk)
            return chunk
        attempts = 0
        while not self._stopped and not self.failed and not self._at_end():
            data = self._read_remote(size)
            if self._stopped:
                break
            if data:
                self._pos += len(data)
                return data
            self._drop_response()
            if data is not None and self._size is None:
                break  # clean end of a file of unknown size
            attempts += 1
            if attempts > _MAX_RECONNECTS:
                log.warning("Giving up on stream after %d reconnects", _MAX_RECONNECTS)
                self.failed = True
                break
            log.debug("Stream dropped at byte %d, reconnecting", self._pos)
            time.sleep(_RECONNECT_DELAY * attempts)
        return b""

    def close(self) -> None:
        """Stop reading; safe to call from another thread."""
        self._stopped = True
        self._drop_response()
        super().close()

    def _at_end(self) -> bool:
        return self._size is not None and self._pos >= self._size

    def _read_remote(self, size: int) -> bytes | None:
        """Up to ``size`` bytes; b"" at end of response, None on an error."""
        try:
            if self._response is None:
                self._response = self._open()
            return self._response.read(size)
        except (OSError, http.client.HTTPException, ValueError) as exc:
            if not self._stopped:
                log.debug("Stream read at byte %d failed: %r", self._pos, exc)
            return None

    def _open(self) -> _Response:
        headers = {"Range": f"bytes={self._pos}-"}
        if self._user_agent:
            headers["User-Agent"] = self._user_agent
        response = self._opener(urllib.request.Request(self._url, headers=headers))
        if response.status != 206:
            # A server ignoring the range would send the file from the start again.
            response.close()
            raise OSError(f"expected HTTP 206, got {response.status}")
        return response

    def _drop_response(self) -> None:
        response, self._response = self._response, None
        if response is not None:
            try:
                response.close()
            except Exception:
                log.debug("Closing a stream response failed", exc_info=True)
