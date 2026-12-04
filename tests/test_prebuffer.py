"""Prebuffering: the reader that continues after the buffered head, and fetching heads."""

from __future__ import annotations

import io
import urllib.request
from collections.abc import AsyncIterator, Iterator

import aiohttp.web
import pytest

from musicbot.audio import prebuffer
from musicbot.audio.prebuffer import PrebufferedReader, fetch_head
from musicbot.audio.track import Stream
from tests.helpers import make_track

DATA = bytes(range(256)) * 40  # 10 240 bytes
URL = "https://media.example/audio.webm"


@pytest.fixture(autouse=True)
def no_reconnect_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(prebuffer, "_RECONNECT_DELAY", 0.0)


class FakeResponse:
    def __init__(self, body: bytes, status: int = 206, fail_after: int | None = None) -> None:
        self.status = status
        self._body = io.BytesIO(body)
        self._fail_after = fail_after
        self.closed = False

    def read(self, size: int, /) -> bytes:
        if self._fail_after is not None and self._body.tell() >= self._fail_after:
            raise ConnectionResetError("dropped")
        return self._body.read(size)

    def close(self) -> None:
        self.closed = True


class FakeOpener:
    """Serves ``DATA`` from the requested offset; responses are scripted per call."""

    def __init__(self, *scripted: dict[str, int] | Exception) -> None:
        self.ranges: list[str | None] = []
        self.user_agents: list[str | None] = []
        self._scripted: Iterator[dict[str, int] | Exception] = iter(scripted)

    def __call__(self, request: urllib.request.Request) -> FakeResponse:
        header = request.get_header("Range")
        self.ranges.append(header)
        self.user_agents.append(request.get_header("User-agent"))
        options = next(self._scripted, {})
        if isinstance(options, Exception):
            raise options
        assert header is not None
        start = int(header.removeprefix("bytes=").removesuffix("-"))
        return FakeResponse(DATA[start:], **options)


def read_all(reader: PrebufferedReader) -> bytes:
    chunks = []
    while chunk := reader.read(1000):
        chunks.append(chunk)
    return b"".join(chunks)


def test_reads_head_then_the_rest() -> None:
    opener = FakeOpener()
    reader = PrebufferedReader(URL, DATA[:3000], size=len(DATA), user_agent="UA", opener=opener)
    assert read_all(reader) == DATA
    assert opener.ranges == ["bytes=3000-"]
    assert opener.user_agents == ["UA"]
    assert not reader.failed


def test_head_covering_the_whole_file_needs_no_request() -> None:
    opener = FakeOpener()
    reader = PrebufferedReader(URL, DATA, size=len(DATA), user_agent=None, opener=opener)
    assert read_all(reader) == DATA
    assert opener.ranges == []


def test_resumes_from_the_current_offset_after_a_drop() -> None:
    opener = FakeOpener({"fail_after": 2000}, ConnectionError("refused"))
    reader = PrebufferedReader(URL, DATA[:1000], size=len(DATA), user_agent=None, opener=opener)
    assert read_all(reader) == DATA
    # Dropped 2000 bytes into the first response; one failed reconnect; then resumed.
    assert opener.ranges == ["bytes=1000-", "bytes=3000-", "bytes=3000-"]
    assert not reader.failed


def test_early_end_of_a_known_size_reconnects() -> None:
    class Truncating(FakeOpener):
        def __call__(self, request: urllib.request.Request) -> FakeResponse:
            response = super().__call__(request)
            if len(self.ranges) == 1:
                response._body = io.BytesIO(response._body.read(500))
            return response

    opener = Truncating()
    reader = PrebufferedReader(URL, DATA[:1000], size=len(DATA), user_agent=None, opener=opener)
    assert read_all(reader) == DATA
    assert opener.ranges == ["bytes=1000-", "bytes=1500-"]


def test_gives_up_and_reports_failure() -> None:
    errors = [ConnectionError("refused")] * 10
    opener = FakeOpener(*errors)
    reader = PrebufferedReader(URL, DATA[:1000], size=len(DATA), user_agent=None, opener=opener)
    assert read_all(reader) == DATA[:1000]
    assert reader.failed
    assert len(opener.ranges) == prebuffer._MAX_RECONNECTS + 1


def test_a_server_ignoring_the_range_counts_as_failure() -> None:
    opener = FakeOpener(*[{"status": 200}] * 10)
    reader = PrebufferedReader(URL, DATA[:1000], size=len(DATA), user_agent=None, opener=opener)
    assert read_all(reader) == DATA[:1000]
    assert reader.failed


def test_closed_reader_stops() -> None:
    opener = FakeOpener()
    reader = PrebufferedReader(URL, DATA[:1000], size=len(DATA), user_agent=None, opener=opener)
    reader.read(1000)
    reader.close()
    assert reader.read(1000) == b""
    assert opener.ranges == []


# ----------------------------------------------------------------------
# fetch_head against a local HTTP server
# ----------------------------------------------------------------------


@pytest.fixture
async def server_url() -> AsyncIterator[str]:
    async def audio(request: aiohttp.web.Request) -> aiohttp.web.Response:
        if request.path == "/broken":
            return aiohttp.web.Response(status=403)
        header = request.headers["Range"].removeprefix("bytes=")
        start, end = (int(part) for part in header.split("-"))
        body = DATA[start : end + 1]
        return aiohttp.web.Response(
            status=206,
            body=body,
            headers={"Content-Range": f"bytes {start}-{start + len(body) - 1}/{len(DATA)}"},
        )

    app = aiohttp.web.Application()
    app.router.add_get("/{name}", audio)
    runner = aiohttp.web.AppRunner(app)
    await runner.setup()
    site = aiohttp.web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = runner.addresses[0][1]
    yield f"http://127.0.0.1:{port}"
    await runner.cleanup()


def stream(url: str, container: str | None = "webm") -> Stream:
    return Stream(url, make_track("A"), container=container)


async def test_fetch_head(server_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(prebuffer, "HEAD_BYTES", 4096)
    result = await fetch_head(stream(f"{server_url}/a"))
    assert result.head == DATA[:4096]
    assert result.size == len(DATA)


async def test_fetch_head_skips_other_containers(server_url: str) -> None:
    original = stream(f"{server_url}/a", container="m4a")
    assert await fetch_head(original) is original


async def test_fetch_head_failure_leaves_the_stream_alone(server_url: str) -> None:
    original = stream(f"{server_url}/broken")
    assert await fetch_head(original) is original
    unreachable = stream("http://127.0.0.1:9/a")
    assert await fetch_head(unreachable) is unreachable
