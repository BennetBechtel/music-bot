import pytest

from musicbot.audio.queue import EndReason, LoopMode, TrackQueue
from musicbot.audio.track import Track
from musicbot.errors import MusicError
from tests.helpers import make_track

A, B, C, D = (make_track(name) for name in "ABCD")


def make_queue(*tracks: Track, max_size: int = 10) -> TrackQueue:
    queue = TrackQueue(max_size)
    queue.add(tracks)
    return queue


def titles(queue: TrackQueue) -> list[str]:
    return [track.title for track in queue]


def test_add_back_and_front() -> None:
    queue = make_queue(A, B)
    assert queue.add([C, D], front=True) == 2
    assert titles(queue) == ["C", "D", "A", "B"]


def test_add_respects_max_size() -> None:
    queue = make_queue(A, max_size=3)
    assert queue.add([B, C, D]) == 2
    assert titles(queue) == ["A", "B", "C"]
    with pytest.raises(MusicError, match="full"):
        queue.add([D])


def test_advance_without_loop() -> None:
    queue = make_queue(A, B)
    assert queue.advance(None, EndReason.FINISHED) is A
    assert queue.advance(A, EndReason.FINISHED) is B
    assert queue.advance(B, EndReason.FINISHED) is None


def test_track_loop_repeats_only_finished_tracks() -> None:
    queue = make_queue(B)
    queue.loop = LoopMode.TRACK
    assert queue.advance(A, EndReason.FINISHED) is A
    assert queue.advance(A, EndReason.SKIPPED) is B
    assert queue.advance(B, EndReason.REMOVED) is None


def test_queue_loop_requeues_finished_and_skipped() -> None:
    queue = make_queue(B)
    queue.loop = LoopMode.QUEUE
    assert queue.advance(A, EndReason.FINISHED) is B
    assert titles(queue) == ["A"]
    assert queue.advance(B, EndReason.SKIPPED) is A
    assert titles(queue) == ["B"]
    assert queue.advance(A, EndReason.REMOVED) is B
    assert titles(queue) == []


def test_queue_loop_with_single_track_repeats_it() -> None:
    queue = TrackQueue(10)
    queue.loop = LoopMode.QUEUE
    assert queue.advance(A, EndReason.FINISHED) is A


def test_remove_and_bounds() -> None:
    queue = make_queue(A, B, C)
    assert queue.remove(2) is B
    assert titles(queue) == ["A", "C"]
    with pytest.raises(MusicError, match="between 1 and 2"):
        queue.remove(3)
    with pytest.raises(MusicError, match="empty"):
        TrackQueue(1).remove(1)


@pytest.mark.parametrize(
    ("source", "destination", "expected"),
    [
        (1, 3, ["B", "C", "A", "D"]),
        (4, 1, ["D", "A", "B", "C"]),
        (2, 99, ["A", "C", "D", "B"]),
        (2, 2, ["A", "B", "C", "D"]),
    ],
)
def test_move(source: int, destination: int, expected: list[str]) -> None:
    queue = make_queue(A, B, C, D)
    queue.move(source, destination)
    assert titles(queue) == expected


def test_skip_to_drops_earlier_tracks() -> None:
    queue = make_queue(A, B, C, D)
    queue.skip_to(3, current=make_track("X"))
    assert titles(queue) == ["C", "D"]


def test_skip_to_in_queue_loop_keeps_cycle_order() -> None:
    queue = make_queue(A, B, C, D)
    queue.loop = LoopMode.QUEUE
    queue.skip_to(3, current=make_track("X"))
    # Cycle was X A B C D; jumping to C continues with D, then X, A, B.
    assert titles(queue) == ["C", "D", "X", "A", "B"]


def test_skip_to_validates_position() -> None:
    queue = make_queue(A)
    with pytest.raises(MusicError):
        queue.skip_to(2, current=None)
    assert titles(queue) == ["A"]


def test_shuffle_keeps_tracks() -> None:
    queue = make_queue(A, B, C, D)
    queue.shuffle()
    assert sorted(titles(queue)) == ["A", "B", "C", "D"]


def test_total_duration() -> None:
    assert make_queue(A, B).total_duration == 200
    queue = make_queue(A)
    queue.add([make_track("L", None, is_live=True)])
    assert queue.total_duration is None
