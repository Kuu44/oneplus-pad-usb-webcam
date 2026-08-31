"""Low-latency frame hand-off primitives."""

from __future__ import annotations

from dataclasses import dataclass
import threading
import time
from typing import Generic, Optional, TypeVar


T = TypeVar("T")


class LatestFrameQueue(Generic[T]):
    """A non-blocking queue that keeps only the newest item.

    The decoder must not wait behind a slow virtual-camera consumer. Replacing
    the pending frame bounds latency and memory at one frame.
    """

    def __init__(self) -> None:
        self._condition = threading.Condition()
        self._item: Optional[T] = None
        self._closed = False
        self._dropped = 0

    @property
    def dropped(self) -> int:
        with self._condition:
            return self._dropped

    @property
    def closed(self) -> bool:
        with self._condition:
            return self._closed

    def put(self, item: T) -> bool:
        """Replace the pending item and wake one consumer."""

        with self._condition:
            if self._closed:
                return False
            if self._item is not None:
                self._dropped += 1
            self._item = item
            self._condition.notify()
            return True

    def get(self, timeout: float | None = None) -> Optional[T]:
        """Return the newest item, or ``None`` after close/timeout."""

        with self._condition:
            if timeout is None:
                while self._item is None and not self._closed:
                    self._condition.wait()
            else:
                deadline = time.monotonic() + timeout
                while self._item is None and not self._closed:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    self._condition.wait(remaining)
            if self._item is None:
                return None
            item, self._item = self._item, None
            return item

    def close(self) -> None:
        with self._condition:
            self._closed = True
            self._item = None
            self._condition.notify_all()

