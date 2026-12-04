import pytest

from musicbot.ui.format import (
    MAX_REFRESH_SECONDS,
    MIN_REFRESH_SECONDS,
    escape,
    format_duration,
    md_link,
    next_refresh_delay,
    parse_timestamp,
    progress_bar,
)


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [(None, "?:??"), (0, "0:00"), (5, "0:05"), (75, "1:15"), (3725, "1:02:05"), (59.9, "0:59")],
)
def test_format_duration(seconds: float | None, expected: str) -> None:
    assert format_duration(seconds) == expected


@pytest.mark.parametrize(
    ("text", "expected"), [("90", 90), ("1:30", 90), (" 0:05 ", 5), ("1:02:03", 3723), ("0", 0)]
)
def test_parse_timestamp(text: str, expected: int) -> None:
    assert parse_timestamp(text) == expected


@pytest.mark.parametrize("text", ["", "abc", "1:60", "1::2", "-5", "1:2:3:4", "1.5"])
def test_parse_timestamp_invalid(text: str) -> None:
    with pytest.raises(ValueError, match="timestamp"):
        parse_timestamp(text)


def test_progress_bar() -> None:
    assert progress_bar(0, 100, width=10) == "🔘" + "▬" * 9
    assert progress_bar(50, 100, width=10) == "▬" * 5 + "🔘" + "▬" * 4
    assert progress_bar(100, 100, width=10) == "▬" * 9 + "🔘"
    assert progress_bar(10, None, width=4) == "▬" * 4


def test_next_refresh_delay_waits_for_the_next_cell() -> None:
    # 180 s over 18 cells: one cell every 10 s.
    assert next_refresh_delay(0, 180) == pytest.approx(10)
    assert next_refresh_delay(13, 180) == pytest.approx(7)
    # Just before a boundary: held back to the minimum, not a burst of edits.
    assert next_refresh_delay(19.5, 180) == MIN_REFRESH_SECONDS
    # Long track: cells of 200 s, capped so the time text still moves.
    assert next_refresh_delay(0, 3600) == MAX_REFRESH_SECONDS
    assert next_refresh_delay(10, None) == MAX_REFRESH_SECONDS


def test_escape_and_link() -> None:
    assert escape("a*b_[c]") == "a\\*b\\_\\[c\\]"
    assert escape("x" * 10, limit=5) == "xxxx…"
    assert md_link("[x]", "https://e.com") == "[\\[x\\]](https://e.com)"
