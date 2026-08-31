"""The small video protocol emitted by the pinned scrcpy server.

scrcpy sends, on the reverse video socket:

1. a 4-byte codec id and 4-byte width/height values;
2. zero or more packets, each with a big-endian 8-byte PTS/flags value,
   4-byte payload length, and the H.264 payload.

The parser is incremental because TCP does not preserve write boundaries.
"""

from __future__ import annotations

from dataclasses import dataclass
import socket
import struct
from typing import Callable, Iterable, Optional


PACKET_FLAG_CONFIG = 1 << 63
PACKET_FLAG_KEY_FRAME = 1 << 62
PTS_MASK = PACKET_FLAG_KEY_FRAME - 1
MAX_PACKET_SIZE = 64 * 1024 * 1024


class ProtocolError(RuntimeError):
    """Raised when the scrcpy stream is malformed or ends mid-frame."""


@dataclass(frozen=True)
class StreamInfo:
    codec: str
    width: int
    height: int


@dataclass(frozen=True)
class EncodedPacket:
    pts: Optional[int]
    payload: bytes
    is_config: bool = False
    is_keyframe: bool = False


class ScrcpyVideoParser:
    """Incrementally parse one scrcpy v3 video stream."""

    def __init__(self, *, max_packet_size: int = MAX_PACKET_SIZE) -> None:
        self._buffer = bytearray()
        self._stage = "codec"
        self._packet_length: Optional[int] = None
        self.info: Optional[StreamInfo] = None
        self.max_packet_size = max_packet_size

    @property
    def ready(self) -> bool:
        return self.info is not None

    @property
    def pending_bytes(self) -> int:
        return len(self._buffer)

    def feed(self, data: bytes | bytearray | memoryview) -> list[EncodedPacket]:
        """Consume a fragment and return every complete packet it contains."""

        if data:
            self._buffer.extend(data)

        packets: list[EncodedPacket] = []
        while True:
            if self._stage == "codec":
                if len(self._buffer) < 12:
                    break
                raw_codec, width, height = struct.unpack(">4sII", self._take(12))
                if raw_codec == b"\x00\x00\x00\x00":
                    raise ProtocolError(
                        "scrcpy disabled the video stream. Check camera permission and Android policy."
                    )
                if raw_codec == b"\x00\x00\x00\x01":
                    raise ProtocolError(
                        "scrcpy reported a camera stream configuration error. Check camera permission and size."
                    )
                codec = raw_codec.decode("ascii", errors="replace")
                if raw_codec != b"h264":
                    raise ProtocolError(f"Unsupported scrcpy codec: {codec}")
                if not width or not height or width % 2 or height % 2:
                    raise ProtocolError(f"Invalid scrcpy video size: {width}x{height}")
                self.info = StreamInfo(codec=codec, width=width, height=height)
                self._stage = "packet_header"

            if self._stage == "packet_header":
                if len(self._buffer) < 12:
                    break
                pts_flags, length = struct.unpack(">QI", self._take(12))
                if length == 0:
                    raise ProtocolError("scrcpy packet has an empty payload")
                if length > self.max_packet_size:
                    raise ProtocolError(
                        f"scrcpy packet is too large ({length} bytes; limit {self.max_packet_size})"
                    )
                self._packet_length = length
                self._packet_flags = pts_flags
                self._stage = "payload"

            if self._stage == "payload":
                assert self._packet_length is not None
                if len(self._buffer) < self._packet_length:
                    break
                payload = bytes(self._take(self._packet_length))
                flags = self._packet_flags
                is_config = bool(flags & PACKET_FLAG_CONFIG)
                is_keyframe = bool(flags & PACKET_FLAG_KEY_FRAME)
                pts = None if is_config else flags & PTS_MASK
                packets.append(
                    EncodedPacket(
                        pts=pts,
                        payload=payload,
                        is_config=is_config,
                        is_keyframe=is_keyframe,
                    )
                )
                self._packet_length = None
                self._stage = "packet_header"

        return packets

    def finish(self) -> None:
        """Mark a clean socket EOF, or raise for a truncated stream."""

        if self._stage == "packet_header" and not self._buffer:
            if self.info is None:
                raise ProtocolError("Stream ended before the scrcpy video header")
            return
        if self._stage == "payload":
            raise ProtocolError("Stream ended in the middle of a scrcpy packet")
        if self._stage == "packet_header":
            raise ProtocolError("Stream ended with a partial scrcpy packet header")
        if self._stage == "codec":
            if not self._buffer:
                raise ProtocolError("Stream ended before the scrcpy video header")
            raise ProtocolError("Stream ended with a partial scrcpy video header")
        raise ProtocolError("Stream ended before the scrcpy video header")

    def _take(self, count: int) -> bytes:
        result = bytes(self._buffer[:count])
        del self._buffer[:count]
        return result


def read_video_stream(
    sock: socket.socket,
    on_packet: Callable[[EncodedPacket], None],
    *,
    parser: Optional[ScrcpyVideoParser] = None,
    chunk_size: int = 64 * 1024,
) -> StreamInfo:
    """Read until EOF and dispatch decoded protocol packets to ``on_packet``."""

    parser = parser or ScrcpyVideoParser()
    while True:
        chunk = sock.recv(chunk_size)
        if not chunk:
            parser.finish()
            if parser.info is None:
                raise ProtocolError("Missing scrcpy video header")
            return parser.info
        for packet in parser.feed(chunk):
            on_packet(packet)
