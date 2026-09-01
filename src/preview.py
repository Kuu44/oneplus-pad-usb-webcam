"""Optional low-overhead preview transport for the Windows desktop app.

The camera path has one decoder and one I420 queue.  This module adds a small,
best-effort branch for the desktop preview.  It samples already-decoded PyAV
frames, converts them on a worker thread, and publishes the latest frame in a
double-buffered named memory map.  A preview failure is deliberately isolated
from the virtual-camera path.
"""

from __future__ import annotations

from dataclasses import dataclass
import mmap
import os
import re
import secrets
import struct
import threading
import time
from typing import Any, Callable

from .frames import LatestFrameQueue


PREVIEW_MAGIC = b"VCAMPRV1"
PREVIEW_VERSION = 1
PREVIEW_WIDTH = 320
PREVIEW_HEIGHT = 180
PREVIEW_STRIDE = PREVIEW_WIDTH * 4
PREVIEW_SLOT_COUNT = 2
PREVIEW_SLOT_BYTES = PREVIEW_STRIDE * PREVIEW_HEIGHT
PREVIEW_HEADER_BYTES = 64
PREVIEW_MAP_BYTES = PREVIEW_HEADER_BYTES + PREVIEW_SLOT_COUNT * PREVIEW_SLOT_BYTES
PREVIEW_FPS = 4
PREVIEW_INTERVAL_SECONDS = 1.0 / PREVIEW_FPS

_VERSION_OFFSET = 8
_WIDTH_OFFSET = 12
_HEIGHT_OFFSET = 16
_STRIDE_OFFSET = 20
_SLOT_COUNT_OFFSET = 24
_SLOT_BYTES_OFFSET = 28
_ACTIVE_SLOT_OFFSET = 32
_RESERVED_OFFSET = 36
_SEQUENCE_OFFSETS = (40, 48)
_FRAME_COUNTER_OFFSET = 56
_SLOT_OFFSETS = (
    PREVIEW_HEADER_BYTES,
    PREVIEW_HEADER_BYTES + PREVIEW_SLOT_BYTES,
)
_MAP_NAME_RE = re.compile(r"^Local\\VideoCam\.Preview\.v1\.\d+\.[0-9a-f]+$")


class PreviewUnavailable(RuntimeError):
    """Raised internally when the optional preview transport cannot be used."""


@dataclass(frozen=True)
class PreviewMetadata:
    """Machine-readable details needed by a desktop preview consumer."""

    name: str
    width: int = PREVIEW_WIDTH
    height: int = PREVIEW_HEIGHT
    stride: int = PREVIEW_STRIDE
    pixel_format: str = "BGRA32"
    fps: int = PREVIEW_FPS
    header_bytes: int = PREVIEW_HEADER_BYTES
    slot_count: int = PREVIEW_SLOT_COUNT
    slot_bytes: int = PREVIEW_SLOT_BYTES

    def as_payload(self) -> dict[str, Any]:
        return {
            "transport": "named_memory_map",
            "name": self.name,
            "width": self.width,
            "height": self.height,
            "stride": self.stride,
            "pixel_format": self.pixel_format,
            "fps": self.fps,
            "header_bytes": self.header_bytes,
            "slot_count": self.slot_count,
            "slot_bytes": self.slot_bytes,
        }


def _preview_map_name() -> str:
    """Return the only map-name shape exposed to the desktop consumer."""

    return f"Local\\VideoCam.Preview.v1.{os.getpid()}.{secrets.token_hex(8)}"


def _pack_u32(buffer: Any, offset: int, value: int) -> None:
    struct.pack_into("<I", buffer, offset, int(value) & 0xFFFFFFFF)


def _read_u32(buffer: Any, offset: int) -> int:
    return int(struct.unpack_from("<I", buffer, offset)[0])


def _pack_u64(buffer: Any, offset: int, value: int) -> None:
    struct.pack_into("<Q", buffer, offset, int(value) & 0xFFFFFFFFFFFFFFFF)


def _read_u64(buffer: Any, offset: int) -> int:
    return int(struct.unpack_from("<Q", buffer, offset)[0])


def _read_frame_once(buffer: Any) -> tuple[int, bytes] | None:
    """Read one complete slot using the writer's seqlock protocol.

    The function is intentionally usable with ``bytes``, ``bytearray``, a
    memoryview, or an mmap.  It makes no assumptions about Windows so unit
    tests can exercise the reader and torn-write behavior on any host.
    """

    if len(buffer) < PREVIEW_MAP_BYTES or bytes(buffer[:8]) != PREVIEW_MAGIC:
        return None
    if _read_u32(buffer, _VERSION_OFFSET) != PREVIEW_VERSION:
        return None
    if (
        _read_u32(buffer, _WIDTH_OFFSET) != PREVIEW_WIDTH
        or _read_u32(buffer, _HEIGHT_OFFSET) != PREVIEW_HEIGHT
        or _read_u32(buffer, _STRIDE_OFFSET) != PREVIEW_STRIDE
        or _read_u32(buffer, _SLOT_COUNT_OFFSET) != PREVIEW_SLOT_COUNT
        or _read_u32(buffer, _SLOT_BYTES_OFFSET) != PREVIEW_SLOT_BYTES
    ):
        return None

    active_slot = _read_u32(buffer, _ACTIVE_SLOT_OFFSET)
    if active_slot >= PREVIEW_SLOT_COUNT:
        return None
    sequence_offset = _SEQUENCE_OFFSETS[active_slot]
    before = _read_u64(buffer, sequence_offset)
    if before & 1:
        return None
    frame = bytes(buffer[_SLOT_OFFSETS[active_slot] : _SLOT_OFFSETS[active_slot] + PREVIEW_SLOT_BYTES])
    after = _read_u64(buffer, sequence_offset)
    if before != after or after & 1:
        return None
    return _read_u64(buffer, _FRAME_COUNTER_OFFSET), frame


def read_preview_frame(buffer: Any, *, attempts: int = 3) -> tuple[int, bytes] | None:
    """Return ``(frame_counter, BGRA bytes)`` when a stable slot is observed.

    A consumer should retry briefly when a writer is in the middle of a slot
    update.  Returning ``None`` is safe: the caller can keep showing its last
    complete frame.  The default retry count is deliberately small so a slow
    preview reader never affects the camera process.
    """

    for _ in range(max(1, attempts)):
        result = _read_frame_once(buffer)
        if result is not None:
            return result
    return None


class PreviewWriter:
    """Double-buffered BGRA writer backed by one Windows named memory map."""

    def __init__(self, mapping: Any, name: str) -> None:
        if not _MAP_NAME_RE.fullmatch(name):
            raise PreviewUnavailable("The preview map name did not meet the local VideoCam policy.")
        if len(mapping) < PREVIEW_MAP_BYTES:
            raise PreviewUnavailable("The preview memory map is smaller than the fixed frame layout.")
        self._mapping = mapping
        self.metadata = PreviewMetadata(name=name)
        self._closed = False
        self._lock = threading.Lock()
        self._initialize_header()

    @classmethod
    def create(cls) -> "PreviewWriter":
        """Create the map on Windows; return a safe unavailable error elsewhere."""

        if os.name != "nt":
            raise PreviewUnavailable("The named preview map is available only on Windows.")
        name = _preview_map_name()
        try:
            mapping = mmap.mmap(-1, PREVIEW_MAP_BYTES, tagname=name, access=mmap.ACCESS_WRITE)
        except Exception as exc:
            raise PreviewUnavailable("Windows could not create the preview memory map.") from exc
        try:
            return cls(mapping, name)
        except BaseException:
            try:
                mapping.close()
            except Exception:
                pass
            raise

    @property
    def closed(self) -> bool:
        return self._closed

    def _initialize_header(self) -> None:
        self._mapping[:PREVIEW_HEADER_BYTES] = b"\x00" * PREVIEW_HEADER_BYTES
        self._mapping[:8] = PREVIEW_MAGIC
        _pack_u32(self._mapping, _VERSION_OFFSET, PREVIEW_VERSION)
        _pack_u32(self._mapping, _WIDTH_OFFSET, PREVIEW_WIDTH)
        _pack_u32(self._mapping, _HEIGHT_OFFSET, PREVIEW_HEIGHT)
        _pack_u32(self._mapping, _STRIDE_OFFSET, PREVIEW_STRIDE)
        _pack_u32(self._mapping, _SLOT_COUNT_OFFSET, PREVIEW_SLOT_COUNT)
        _pack_u32(self._mapping, _SLOT_BYTES_OFFSET, PREVIEW_SLOT_BYTES)
        _pack_u32(self._mapping, _ACTIVE_SLOT_OFFSET, 0)
        _pack_u32(self._mapping, _RESERVED_OFFSET, 0)
        _pack_u64(self._mapping, _SEQUENCE_OFFSETS[0], 0)
        _pack_u64(self._mapping, _SEQUENCE_OFFSETS[1], 0)
        _pack_u64(self._mapping, _FRAME_COUNTER_OFFSET, 0)

    def write(self, data: bytes | bytearray | memoryview) -> int:
        """Publish one complete BGRA frame and return its frame counter."""

        payload = bytes(data)
        if len(payload) != PREVIEW_SLOT_BYTES:
            raise PreviewUnavailable("The preview frame did not match the fixed BGRA32 layout.")
        with self._lock:
            if self._closed:
                raise PreviewUnavailable("The preview memory map is closed.")
            active = _read_u32(self._mapping, _ACTIVE_SLOT_OFFSET)
            if active >= PREVIEW_SLOT_COUNT:
                active = 0
            slot = 1 - active
            sequence_offset = _SEQUENCE_OFFSETS[slot]
            current = _read_u64(self._mapping, sequence_offset)
            # Keep the seqlock marker odd while this slot is being copied.
            odd = (current + 1) | 1
            _pack_u64(self._mapping, sequence_offset, odd)
            start = _SLOT_OFFSETS[slot]
            self._mapping[start : start + PREVIEW_SLOT_BYTES] = payload
            even = (odd + 1) & 0xFFFFFFFFFFFFFFFF
            _pack_u64(self._mapping, sequence_offset, even)
            _pack_u32(self._mapping, _ACTIVE_SLOT_OFFSET, slot)
            counter = (_read_u64(self._mapping, _FRAME_COUNTER_OFFSET) + 1) & 0xFFFFFFFFFFFFFFFF
            _pack_u64(self._mapping, _FRAME_COUNTER_OFFSET, counter)
            return counter

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            try:
                close = getattr(self._mapping, "close", None)
                if close is not None:
                    close()
            except (BufferError, OSError, ValueError):
                # A consumer holding a view must not prevent engine cleanup.
                pass


class PreviewPipeline:
    """Latest-frame preview worker that never blocks the camera queue."""

    def __init__(
        self,
        writer: PreviewWriter,
        *,
        event_sink: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self.writer = writer
        self.queue: LatestFrameQueue[Any] = LatestFrameQueue()
        self._event_sink = event_sink
        self._stop = threading.Event()
        self._thread = threading.Thread(
            target=self._run,
            name="videocam-preview",
            daemon=True,
        )
        self._last_submitted = 0.0
        self._submit_lock = threading.Lock()
        self._failure_lock = threading.Lock()
        self._failure_reported = False
        self._closed = False

    @classmethod
    def create(
        cls,
        *,
        event_sink: Callable[[dict[str, Any]], None] | None = None,
    ) -> "PreviewPipeline | None":
        try:
            writer = PreviewWriter.create()
        except PreviewUnavailable as exc:
            _emit_unavailable(event_sink, exc)
            return None
        pipeline = cls(writer, event_sink=event_sink)
        pipeline.start()
        _notify(
            event_sink,
            {"event": "preview_ready", "preview": writer.metadata.as_payload()},
        )
        return pipeline

    @property
    def preview_dropped(self) -> int:
        return self.queue.dropped

    @property
    def active(self) -> bool:
        return not self._closed and not self._stop.is_set()

    def start(self) -> None:
        self._thread.start()

    def submit(self, frame: Any) -> bool:
        """Queue a sampled decoded frame without waiting behind conversion."""

        with self._submit_lock:
            now = time.monotonic()
            if now - self._last_submitted < PREVIEW_INTERVAL_SECONDS:
                return False
            self._last_submitted = now
        return self.queue.put(frame)

    def _run(self) -> None:
        try:
            while not self._stop.is_set():
                frame = self.queue.get(timeout=0.2)
                if frame is None:
                    continue
                try:
                    import numpy as np  # type: ignore

                    converted = frame.reformat(
                        width=PREVIEW_WIDTH,
                        height=PREVIEW_HEIGHT,
                        format="bgra",
                    ).to_ndarray()
                    array = np.asarray(converted)
                    if array.shape != (PREVIEW_HEIGHT, PREVIEW_WIDTH, 4):
                        raise PreviewUnavailable("The preview conversion returned an unexpected frame shape.")
                    if array.dtype != np.uint8:
                        array = array.astype(np.uint8, copy=False)
                    self.writer.write(np.ascontiguousarray(array).tobytes())
                except BaseException as exc:
                    self._report_failure(exc)
                    return
        finally:
            self.queue.close()

    def _report_failure(self, _exc: BaseException) -> None:
        with self._failure_lock:
            if self._failure_reported:
                return
            self._failure_reported = True
        self._stop.set()
        _emit_unavailable(self._event_sink, PreviewUnavailable("The live preview could not be updated."))

    def close(self, *, timeout: float = 3.0) -> None:
        with self._failure_lock:
            if self._closed:
                return
            self._closed = True
        self._stop.set()
        self.queue.close()
        if self._thread.is_alive():
            self._thread.join(timeout=max(0.0, timeout))
        self.writer.close()


def _emit_unavailable(
    event_sink: Callable[[dict[str, Any]], None] | None,
    _exc: BaseException,
) -> None:
    """Publish one stable, serial-free preview warning to the GUI."""

    if event_sink is not None:
        _notify(
            event_sink,
            {
                "event": "preview_unavailable",
                "code": "preview_unavailable",
                "message": "Live preview is unavailable. The USB camera output remains active.",
            },
        )


def _notify(
    event_sink: Callable[[dict[str, Any]], None] | None,
    event: dict[str, Any],
) -> None:
    """Keep an optional preview notification from becoming a camera failure."""

    if event_sink is None:
        return
    try:
        event_sink(event)
    except Exception:
        # The UI pipe can disappear while the camera is still unwinding. The
        # preview branch is best effort and must not change camera semantics.
        pass
