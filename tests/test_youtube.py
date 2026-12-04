import pytest

from musicbot.sources.youtube import _track_from_info, choose_match, clean_error
from tests.helpers import make_track


def test_choose_match_prefers_close_duration() -> None:
    candidates = [make_track("A", 400), make_track("B", 212), make_track("C", 210)]
    assert choose_match(candidates, 214).title == "B"


def test_choose_match_falls_back_to_first() -> None:
    candidates = [make_track("A", 400), make_track("B", None)]
    assert choose_match(candidates, 100).title == "A"
    assert choose_match(candidates, None).title == "A"


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("ERROR: [youtube] dQw4w9WgXcQ: Video unavailable", "Video unavailable"),
        ("ERROR: [youtube] abc: Sign in to confirm your age\nmore", "Sign in to confirm your age"),
        ("ERROR: Unable to download webpage: timed out", "Unable to download webpage: timed out"),
        ("", "YouTube lookup failed."),
    ],
)
def test_clean_error(message: str, expected: str) -> None:
    assert clean_error(message) == expected


def test_track_from_flat_entry() -> None:
    track = _track_from_info(
        {
            "id": "dQw4w9WgXcQ",
            "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            "title": "Never Gonna Give You Up",
            "duration": 213.4,
            "channel": "Rick Astley",
        },
        requester_id=7,
    )
    assert track is not None
    assert (track.url, track.duration, track.artist, track.requester_id, track.is_live) == (
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        213,
        "Rick Astley",
        7,
        False,
    )


def test_track_from_full_info_ignores_stream_url() -> None:
    track = _track_from_info(
        {
            "id": "dQw4w9WgXcQ",
            "url": "https://rr1---sn.googlevideo.com/videoplayback?x",
            "title": "x",
            "live_status": "is_live",
        },
        requester_id=1,
    )
    assert track is not None
    assert track.url == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    assert track.is_live
    assert track.duration is None


@pytest.mark.parametrize("title", [None, "", "[Private video]", "[Deleted video]"])
def test_unavailable_entries_are_dropped(title: str | None) -> None:
    assert _track_from_info({"id": "dQw4w9WgXcQ", "title": title}, requester_id=1) is None
