import struct
import threading
import time

import pytest

import src.preview as preview
import src.videocam as videocam


def _writer() -> tuple[preview.PreviewWriter, bytearray]:
    mapping = bytearray(preview.PREVIEW_MAP_BYTES)
    return (
        preview.PreviewWriter(mapping, "Local\\VideoCam.Preview.v1.4242.deadbeef"),
        mapping,
    )


def test_preview_header_layout_and_complete_seqlock_frame():
    writer, mapping = _writer()

    assert bytes(mapping[:8]) == b"VCAMPRV1"
    assert struct.unpack_from("<I", mapping, 8)[0] == 1
    assert struct.unpack_from("<I", mapping, 12)[0] == 320
    assert struct.unpack_from("<I", mapping, 16)[0] == 180
    assert struct.unpack_from("<I", mapping, 20)[0] == 1280
    assert struct.unpack_from("<I", mapping, 24)[0] == 2
    assert struct.unpack_from("<I", mapping, 28)[0] == 230400
    assert struct.unpack_from("<I", mapping, 32)[0] == 0
    assert struct.unpack_from("<I", mapping, 36)[0] == 0
    assert struct.unpack_from("<Q", mapping, 40)[0] == 0
    assert struct.unpack_from("<Q", mapping, 48)[0] == 0
    assert struct.unpack_from("<Q", mapping, 56)[0] == 0

    payload = b"A" * preview.PREVIEW_SLOT_BYTES
    assert writer.write(payload) == 1
    assert struct.unpack_from("<I", mapping, 32)[0] == 1
    assert struct.unpack_from("<Q", mapping, 48)[0] == 2
    assert struct.unpack_from("<Q", mapping, 56)[0] == 1
    assert preview.read_preview_frame(mapping) == (1, payload)
    writer.close()


def test_preview_reader_rejects_torn_active_slot():
    writer, mapping = _writer()
    payload = b"B" * preview.PREVIEW_SLOT_BYTES
    writer.write(payload)

    # Slot 1 is active after the first write. An odd sequence means its bytes
    # are being copied, so a reader must keep the previous complete frame.
    struct.pack_into("<Q", mapping, 48, 3)
    assert preview.read_preview_frame(mapping) is None
    struct.pack_into("<Q", mapping, 48, 2)
    assert preview.read_preview_frame(mapping) == (1, payload)
    writer.close()


def test_preview_metadata_has_fixed_schema_and_redacted_name():
    writer, _mapping = _writer()
    payload = writer.metadata.as_payload()

    assert payload == {
        "transport": "named_memory_map",
        "name": "Local\\VideoCam.Preview.v1.4242.deadbeef",
        "width": 320,
        "height": 180,
        "stride": 1280,
        "pixel_format": "BGRA32",
        "fps": 4,
        "header_bytes": 64,
        "slot_count": 2,
        "slot_bytes": 230400,
    }
    assert "serial" not in str(payload).casefold()
    writer.close()


def test_preview_writer_rejects_non_policy_map_names():
    with pytest.raises(preview.PreviewUnavailable):
        preview.PreviewWriter(bytearray(preview.PREVIEW_MAP_BYTES), "Local\\bad-map")


def test_preview_creation_is_unavailable_safely_on_non_windows(monkeypatch):
    monkeypatch.setattr(preview.os, "name", "posix")
    with pytest.raises(preview.PreviewUnavailable):
        preview.PreviewWriter.create()


def test_no_preview_flag_is_explicit_and_gui_only():
    args = videocam.build_parser().parse_args(["--gui-json", "--no-preview"])
    assert args.gui_json is True
    assert args.no_preview is True

    ordinary = videocam.build_parser().parse_args([])
    assert ordinary.no_preview is False


def test_preview_throttle_and_drops_are_separate_from_camera_queue(monkeypatch):
    writer, _mapping = _writer()
    pipeline = preview.PreviewPipeline(writer)
    times = iter((100.0, 100.01, 100.26))
    monkeypatch.setattr(preview.time, "monotonic", lambda: next(times))

    assert pipeline.submit("first") is True
    assert pipeline.submit("too-soon") is False
    assert pipeline.submit("third") is True
    assert pipeline.queue.dropped == 1
    assert pipeline.queue.get(timeout=None) == "third"
    assert pipeline.queue.dropped == 1
    pipeline.close()


class _BrokenFrame:
    def reformat(self, **_kwargs):
        raise RuntimeError("private-serial should not be published")


def test_preview_conversion_failure_is_nonfatal_and_reported_once():
    writer, _mapping = _writer()
    events: list[dict] = []
    pipeline = preview.PreviewPipeline(writer, event_sink=events.append)
    pipeline.start()
    assert pipeline.submit(_BrokenFrame()) is True

    deadline = time.monotonic() + 1
    while not events and time.monotonic() < deadline:
        time.sleep(0.01)
    # A second frame cannot produce a second warning after the worker disables
    # itself, and no conversion exception is exposed to the GUI.
    pipeline.submit(_BrokenFrame())
    time.sleep(0.02)
    pipeline.close()

    assert events == [
        {
            "event": "preview_unavailable",
            "code": "preview_unavailable",
            "message": "Live preview is unavailable. The USB camera output remains active.",
        }
    ]
    assert writer.closed is True
    assert pipeline.queue.closed is True
    assert "private-serial" not in str(events)


def test_preview_cleanup_closes_worker_queue_and_map():
    writer, _mapping = _writer()
    pipeline = preview.PreviewPipeline(writer)
    pipeline.close()
    pipeline.close()

    assert writer.closed is True
    assert pipeline.queue.closed is True
