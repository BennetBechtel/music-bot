import pytest

from musicbot.sources.resolver import Classified, InputKind, classify

VIDEO = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


@pytest.mark.parametrize(
    ("text", "kind", "value"),
    [
        ("never gonna give you up", InputKind.SEARCH, "never gonna give you up"),
        ("  rick astley  ", InputKind.SEARCH, "rick astley"),
        ("ac/dc: thunderstruck", InputKind.SEARCH, "ac/dc: thunderstruck"),
        (VIDEO, InputKind.YOUTUBE_VIDEO, VIDEO),
        ("https://youtu.be/dQw4w9WgXcQ?t=10", InputKind.YOUTUBE_VIDEO, VIDEO),
        ("https://m.youtube.com/watch?v=dQw4w9WgXcQ&list=PL123", InputKind.YOUTUBE_VIDEO, VIDEO),
        ("https://music.youtube.com/watch?v=dQw4w9WgXcQ", InputKind.YOUTUBE_VIDEO, VIDEO),
        ("https://www.youtube.com/shorts/dQw4w9WgXcQ", InputKind.YOUTUBE_VIDEO, VIDEO),
        ("http://youtube.com/live/dQw4w9WgXcQ", InputKind.YOUTUBE_VIDEO, VIDEO),
        (
            "https://www.youtube.com/playlist?list=PLFgquLnL59alCl_2TQvOiD5Vgm1hCaGSI&si=x",
            InputKind.YOUTUBE_PLAYLIST,
            "https://www.youtube.com/playlist?list=PLFgquLnL59alCl_2TQvOiD5Vgm1hCaGSI",
        ),
        (
            "https://open.spotify.com/playlist/37i9dQZF1DX4UtSsGT1Sbe",
            InputKind.SPOTIFY,
            "https://open.spotify.com/playlist/37i9dQZF1DX4UtSsGT1Sbe",
        ),
        ("https://spotify.link/abc", InputKind.SPOTIFY_SHORT_LINK, "https://spotify.link/abc"),
    ],
)
def test_classify(text: str, kind: InputKind, value: str) -> None:
    assert classify(text) == Classified(kind, value)


@pytest.mark.parametrize(
    "text",
    [
        "http://192.168.178.1/admin",
        "https://example.com/watch?v=dQw4w9WgXcQ",
        "https://www.youtube.com/watch?v=short",
        "https://www.youtube.com/channel/UC123",
        "https://www.youtube.com/playlist?list=",
        "https://youtube.com.evil.example/watch?v=dQw4w9WgXcQ",
        "https://soundcloud.com/artist/song",
    ],
)
def test_unsupported_urls(text: str) -> None:
    assert classify(text).kind is InputKind.UNSUPPORTED_URL
