from pathlib import Path

import pytest

from musicbot.sources.spotify import (
    SpotifyKind,
    SpotifyNotFoundError,
    SpotifyParseError,
    SpotifyRef,
    is_short_link,
    parse_embed,
    parse_ref,
)

FIXTURES = Path(__file__).parent / "fixtures"
TRACK_ID = "3sK8wGT43QFpWrvNQsrQya"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (f"https://open.spotify.com/track/{TRACK_ID}", SpotifyRef(SpotifyKind.TRACK, TRACK_ID)),
        (
            f"https://open.spotify.com/intl-de/track/{TRACK_ID}?si=abc",
            SpotifyRef(SpotifyKind.TRACK, TRACK_ID),
        ),
        (
            f"https://open.spotify.com/embed/playlist/{TRACK_ID}",
            SpotifyRef(SpotifyKind.PLAYLIST, TRACK_ID),
        ),
        (f"  spotify:album:{TRACK_ID} ", SpotifyRef(SpotifyKind.ALBUM, TRACK_ID)),
        (f"https://open.spotify.com/artist/{TRACK_ID}", None),
        (f"https://open.spotify.com/track/{TRACK_ID}x", None),
        (f"https://evil.example/open.spotify.com/track/{TRACK_ID}", None),
        ("never gonna give you up", None),
    ],
)
def test_parse_ref(text: str, expected: SpotifyRef | None) -> None:
    assert parse_ref(text) == expected


def test_ref_urls() -> None:
    ref = SpotifyRef(SpotifyKind.PLAYLIST, TRACK_ID)
    assert ref.url == f"https://open.spotify.com/playlist/{TRACK_ID}"
    assert ref.embed_url == f"https://open.spotify.com/embed/playlist/{TRACK_ID}"


def test_short_link() -> None:
    assert is_short_link("https://spotify.link/AbC123")
    assert not is_short_link("https://example.com/spotify.link")
    assert not is_short_link("spotify.link/abc")


def test_parse_playlist() -> None:
    ref = SpotifyRef(SpotifyKind.PLAYLIST, "37i9dQZF1DX4UtSsGT1Sbe")
    collection = parse_embed((FIXTURES / "spotify_playlist.html").read_text(), ref)
    assert collection.name == "All Out 80s"
    assert [(t.title, t.artists) for t in collection.tracks] == [
        ("Hungry Like the Wolf - 2009 Remaster", "Duran Duran"),
        ("Heaven", "Bryan Adams"),
        (
            "Sweet Dreams (Are Made of This) - 2005 Remaster",
            "Eurythmics, Annie Lennox, Dave Stewart",
        ),
        ("Let's Groove", "Earth, Wind & Fire"),
    ]  # the podcast episode is skipped
    first = collection.tracks[0]
    assert first.duration_ms == 220626
    assert first.url == "https://open.spotify.com/track/39lSeqnyjZJejRuaREfyLL"
    assert not collection.possibly_truncated


def test_parse_full_playlist_is_flagged_truncated() -> None:
    ref = SpotifyRef(SpotifyKind.PLAYLIST, "37i9dQZF1DX4UtSsGT1Sbe")
    collection = parse_embed((FIXTURES / "spotify_playlist_100.html").read_text(), ref)
    assert len(collection.tracks) == 100
    assert collection.possibly_truncated


def test_parse_album() -> None:
    ref = SpotifyRef(SpotifyKind.ALBUM, "4aawyAB9vmqN3uQ7FjRGTy")
    collection = parse_embed((FIXTURES / "spotify_album.html").read_text(), ref)
    assert collection.name == "Global Warming"
    assert len(collection.tracks) == 3
    assert all(track.artists.startswith("Pitbull") for track in collection.tracks)


def test_parse_track() -> None:
    ref = SpotifyRef(SpotifyKind.TRACK, TRACK_ID)
    collection = parse_embed((FIXTURES / "spotify_track.html").read_text(), ref)
    (track,) = collection.tracks
    assert (track.id, track.title, track.artists, track.duration_ms) == (
        TRACK_ID,
        "DtMF",
        "Bad Bunny",
        237117,
    )


def test_parse_not_found_page() -> None:
    html = (FIXTURES / "spotify_missing.html").read_text()
    with pytest.raises(SpotifyNotFoundError):
        parse_embed(html, SpotifyRef(SpotifyKind.PLAYLIST, TRACK_ID))


@pytest.mark.parametrize(
    "html",
    [
        "<html></html>",
        '<script id="__NEXT_DATA__" type="application/json">{not json</script>',
        '<script id="__NEXT_DATA__" type="application/json">{"props": {}}</script>',
        '<script id="__NEXT_DATA__" type="application/json">'
        '{"props": {"pageProps": {"state": {"data": {"entity": {"name": "x"}}}}}}</script>',
    ],
)
def test_parse_errors(html: str) -> None:
    with pytest.raises(SpotifyParseError):
        parse_embed(html, SpotifyRef(SpotifyKind.PLAYLIST, TRACK_ID))
