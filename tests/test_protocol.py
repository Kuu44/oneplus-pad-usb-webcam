import struct

import pytest

from src.protocol import (
    PACKET_FLAG_CONFIG,
    PACKET_FLAG_KEY_FRAME,
    ProtocolError,
    ScrcpyVideoParser,
)


def packet(flags: int, payload: bytes) -> bytes:
    return struct.pack(">QI", flags, len(payload)) + payload


def stream(*packets: bytes, width: int = 1920, height: int = 1080) -> bytes:
    return struct.pack(">4sII", b"h264", width, height) + b"".join(packets)


def test_header_and_packet_flags_are_exact_big_endian_values():
    parser = ScrcpyVideoParser()
    result = parser.feed(
        stream(
            packet(PACKET_FLAG_CONFIG, b"spspps"),
            packet(123 | PACKET_FLAG_KEY_FRAME, b"idr"),
        )
    )

    assert parser.info is not None
    assert (parser.info.codec, parser.info.width, parser.info.height) == ("h264", 1920, 1080)
    assert result[0].is_config is True
    assert result[0].pts is None
    assert result[1].is_keyframe is True
    assert result[1].pts == 123
    assert result[1].payload == b"idr"


def test_fragmentation_at_every_byte_boundary_preserves_framing():
    raw = stream(packet(PACKET_FLAG_CONFIG, b"cfg"), packet(42, b"frame"))
    parser = ScrcpyVideoParser()
    packets = []
    for byte in raw:
        packets.extend(parser.feed(bytes([byte])))

    parser.finish()
    assert [item.payload for item in packets] == [b"cfg", b"frame"]


def test_clean_end_of_stream_after_complete_packet_is_allowed():
    parser = ScrcpyVideoParser()
    parser.feed(stream(packet(1, b"frame")))
    parser.finish()


@pytest.mark.parametrize(
        "raw, message",
    [
        (b"", "before the scrcpy video header"),
        (b"h264", "partial scrcpy video header"),
        (stream(packet(1, b"frame"))[:-1], "middle of a scrcpy packet"),
    ],
)
def test_end_of_stream_reports_truncation(raw, message):
    parser = ScrcpyVideoParser()
    if raw:
        parser.feed(raw)
    with pytest.raises(ProtocolError, match=message):
        parser.finish()


def test_unknown_codec_fails_before_payload_decode():
    parser = ScrcpyVideoParser()
    with pytest.raises(ProtocolError, match="Unsupported scrcpy codec"):
        parser.feed(struct.pack(">4sII", b"hevc", 1920, 1080))


def test_scrcpy_stream_error_codes_point_to_camera_permission():
    for code in (0, 1):
        parser = ScrcpyVideoParser()
        raw_code = code.to_bytes(4, "big")
        with pytest.raises(ProtocolError, match="camera permission"):
            parser.feed(struct.pack(">4sII", raw_code, 1920, 1080))


def test_empty_and_oversized_packets_are_rejected():
    parser = ScrcpyVideoParser()
    with pytest.raises(ProtocolError, match="empty payload"):
        parser.feed(struct.pack(">4sII", b"h264", 2, 2) + struct.pack(">QI", 1, 0))

    parser = ScrcpyVideoParser(max_packet_size=4)
    with pytest.raises(ProtocolError, match="too large"):
        parser.feed(struct.pack(">4sII", b"h264", 2, 2) + struct.pack(">QI", 1, 5))
