"""Per-server track queue with loop modes. Pure logic, no Discord or I/O.

Positions in the public methods are 1-based, matching what users see in /queue.
"""

from __future__ import annotations

import random
from collections import deque
from collections.abc import Callable, Iterable, Iterator
from enum import Enum, StrEnum

from musicbot.audio.track import Track
from musicbot.errors import MusicError


class LoopMode(StrEnum):
    OFF = "off"
    TRACK = "track"
    QUEUE = "queue"


class EndReason(Enum):
    """Why the previous track stopped, which decides whether loops keep it."""

    FINISHED = "finished"
    """Played to the end: repeated in track loop, re-queued in queue loop."""
    SKIPPED = "skipped"
    """Skipped by a user: not repeated, but still re-queued in queue loop."""
    REMOVED = "removed"
    """Stopped, jumped over or failed: never comes back."""


class TrackQueue:
    def __init__(self, max_size: int, on_change: Callable[[], None] | None = None) -> None:
        """``on_change`` runs after every edit made by users (not after ``advance``)."""
        self.max_size = max_size
        self.loop = LoopMode.OFF
        self._items: deque[Track] = deque()
        self._on_change = on_change

    def __len__(self) -> int:
        return len(self._items)

    def __iter__(self) -> Iterator[Track]:
        return iter(self._items)

    def peek(self) -> Track | None:
        return self._items[0] if self._items else None

    @property
    def total_duration(self) -> int | None:
        """Sum of all durations in seconds, None if any track has an unknown length."""
        total = 0
        for track in self._items:
            if track.duration is None or track.is_live:
                return None
            total += track.duration
        return total

    def add(self, tracks: Iterable[Track], *, front: bool = False) -> int:
        """Add as many tracks as fit and return how many were added."""
        room = self.max_size - len(self._items)
        if room <= 0:
            raise MusicError(f"The queue is full ({self.max_size} tracks).")
        accepted = list(tracks)[:room]
        if front:
            self._items.extendleft(reversed(accepted))
        else:
            self._items.extend(accepted)
        self._changed()
        return len(accepted)

    def advance(self, previous: Track | None, reason: EndReason) -> Track | None:
        """Return the next track to play, applying the loop mode to ``previous``."""
        if previous is not None:
            if self.loop is LoopMode.TRACK and reason is EndReason.FINISHED:
                return previous
            if self.loop is LoopMode.QUEUE and reason is not EndReason.REMOVED:
                # Re-queued even when the queue was filled up meanwhile, so a loop never
                # loses a track. Overshoots max_size by at most one.
                self._items.append(previous)
        return self._items.popleft() if self._items else None

    def remove(self, position: int) -> Track:
        index = self._index(position)
        track = self._items[index]
        del self._items[index]
        self._changed()
        return track

    def move(self, source: int, destination: int) -> Track:
        track = self.remove(source)
        # Clamp, so "move to the end" works with any large number.
        self._items.insert(min(max(destination, 1), len(self._items) + 1) - 1, track)
        self._changed()
        return track

    def skip_to(self, position: int, current: Track | None) -> None:
        """Drop the tracks before ``position`` so it plays next.

        In queue loop nothing is lost: ``current`` and the jumped-over tracks go to the
        end, in the order they would have come around. The caller then ends ``current``
        with ``EndReason.REMOVED`` so it is not re-queued twice.
        """
        self._index(position)
        skipped = [self._items.popleft() for _ in range(position - 1)]
        if self.loop is LoopMode.QUEUE:
            if current is not None:
                self._items.append(current)
            self._items.extend(skipped)
        self._changed()

    def shuffle(self) -> None:
        items = list(self._items)
        random.shuffle(items)
        self._items = deque(items)
        self._changed()

    def clear(self) -> None:
        self._items.clear()
        self._changed()

    def _changed(self) -> None:
        if self._on_change is not None:
            self._on_change()

    def _index(self, position: int) -> int:
        if not self._items:
            raise MusicError("The queue is empty.")
        if not 1 <= position <= len(self._items):
            raise MusicError(f"Position must be between 1 and {len(self._items)}.")
        return position - 1
