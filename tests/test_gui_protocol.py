import io
import json
import os
from pathlib import Path
import subprocess
import sys
import threading

import pytest

import src.videocam as videocam
from src.devices import AdbDevice
from src.session import CleanupReport, SessionConfig
from src.videocam import SessionCancelled


@pytest.fixture(autouse=True)
def isolate_default_state(tmp_path, monkeypatch):
    """Never let a physical recovery file change protocol unit tests."""

    monkeypatch.setattr(videocam, "DEFAULT_STATE", tmp_path / "videocam-session.json")


def _status(monkeypatch, capsys, devices):
    monkeypatch.setattr(videocam, "resolve_adb", lambda *_args, **_kwargs: Path("adb.exe"))
    monkeypatch.setattr(videocam, "list_devices", lambda _adb: devices)
    assert videocam.main(["--status-json"]) in {0, 1}
    captured = capsys.readouterr()
    assert captured.err == ""
    assert len(captured.out.splitlines()) == 1
    return json.loads(captured.out)


def test_status_json_reports_safe_ready_schema(monkeypatch, capsys):
    payload = _status(
        monkeypatch,
        capsys,
        [AdbDevice("private-serial", "device", "usb", "OPD2203")],
    )

    assert payload == {
        "version": 1,
        "status": "ready",
        "device": {
            "connected": True,
            "name": "OnePlus Pad OPD2203",
            "transport": "USB",
        },
        "camera": {
            "source": "Front camera (Camera2)",
            "output": "OBS Virtual Camera",
        },
        "session": {"active": False, "cleanup_pending": False},
    }
    assert "private-serial" not in json.dumps(payload)


def test_status_json_reports_disconnected_without_touching_recovery_file(monkeypatch, capsys):
    payload = _status(monkeypatch, capsys, [])

    assert payload["status"] == "disconnected"
    assert payload["device"] == {
        "connected": False,
        "name": None,
        "transport": "USB",
    }
    assert payload["session"] == {"active": False, "cleanup_pending": False}


def test_status_json_reports_cleanup_pending_without_serial(monkeypatch, capsys):
    videocam.DEFAULT_STATE.write_text(
        '{"owner":"VideoCam","serial":"private-serial","mapping_active":true,"process_active":false}',
        encoding="utf-8",
    )
    payload = _status(monkeypatch, capsys, [])

    assert payload["status"] == "cleanup_pending"
    assert payload["session"] == {"active": True, "cleanup_pending": True}
    assert "private-serial" not in json.dumps(payload)


def test_gui_command_reader_rejects_malformed_commands_and_accepts_only_stop():
    output = io.StringIO()
    emitter = videocam.GuiEventEmitter(output)
    stopped = threading.Event()
    videocam._read_gui_commands(
        stopped,
        emitter,
        io.StringIO('not-json\n{"version":1,"command":"start"}\n{"version":1,"command":"stop"}\n'),
    )

    events = [json.loads(line) for line in output.getvalue().splitlines()]
    assert [event["event"] for event in events] == ["error", "error"]
    assert all(event["code"] == "malformed_command" for event in events)
    assert stopped.is_set()
    assert all("not-json" not in line for line in output.getvalue().splitlines())


def test_gui_command_reader_cancels_when_controller_pipe_reaches_eof():
    stopped = threading.Event()

    videocam._read_gui_commands(stopped, videocam.GuiEventEmitter(io.StringIO()), io.StringIO(""))

    assert stopped.is_set()


def test_gui_command_reader_malformed_input_then_eof_eventually_cancels():
    output = io.StringIO()
    stopped = threading.Event()

    videocam._read_gui_commands(stopped, videocam.GuiEventEmitter(output), io.StringIO("{}\n"))

    event = json.loads(output.getvalue())
    assert event["event"] == "error"
    assert event["code"] == "malformed_command"
    assert stopped.is_set()


def _run_fake_pipe_reader(monkeypatch, chunks):
    output = io.StringIO()
    stopped = threading.Event()
    pending = [bytes(chunk) for chunk in chunks]
    reads = []

    monkeypatch.setattr(videocam, "_get_windows_pipe_info", lambda _stream: (17, 91))

    def fake_peek(_handle):
        if pending:
            return len(pending[0])
        raise videocam._GuiControlPipeClosed()

    def fake_read(_fd, count):
        assert pending
        reads.append(count)
        chunk = pending.pop(0)
        result = chunk[:count]
        if chunk[count:]:
            pending.insert(0, chunk[count:])
        return result

    monkeypatch.setattr(videocam, "_peek_windows_pipe", fake_peek)
    monkeypatch.setattr(videocam.os, "read", fake_read)
    videocam._read_gui_commands(stopped, videocam.GuiEventEmitter(output), object())
    return stopped, reads, [json.loads(line) for line in output.getvalue().splitlines()]


def test_gui_pipe_reader_shares_validation_and_handles_fragmented_multiple_commands(monkeypatch):
    stopped, reads, events = _run_fake_pipe_reader(
        monkeypatch,
        [b'{"version":1,"co', b'mmand":"start"}\n{"version":1,"command":"stop"}\n'],
    )

    assert stopped.is_set()
    assert max(reads) <= videocam.GUI_CONTROL_READ_CHUNK_BYTES
    assert [event["code"] for event in events] == ["malformed_command"]
    assert events[0]["message"] == "Only the version-1 stop command is accepted."


def test_gui_pipe_reader_rejects_invalid_utf8_then_accepts_stop(monkeypatch):
    stopped, _reads, events = _run_fake_pipe_reader(
        monkeypatch,
        [b"\xff\xfe\n{\"version\":1,\"command\":\"stop\"}\n"],
    )

    assert stopped.is_set()
    assert [event["code"] for event in events] == ["malformed_command"]
    assert events[0]["message"].startswith("The control command was not valid JSON.")


def test_gui_pipe_reader_resets_oversized_partial_line(monkeypatch):
    stopped, reads, events = _run_fake_pipe_reader(
        monkeypatch,
        [b"x" * (videocam.GUI_CONTROL_MAX_LINE_BYTES + 1)],
    )

    assert stopped.is_set()
    assert len(reads) > 1
    assert [event["code"] for event in events] == ["malformed_command"]
    assert all("x" not in json.dumps(event) for event in events)


def test_gui_pipe_reader_rejects_oversized_complete_line_and_continues(monkeypatch):
    stopped, _reads, events = _run_fake_pipe_reader(
        monkeypatch,
        [
            b"x" * (videocam.GUI_CONTROL_MAX_LINE_BYTES + 1)
            + b'\n{"version":1,"command":"stop"}\n',
        ],
    )

    assert stopped.is_set()
    assert [event["code"] for event in events] == ["malformed_command"]


def test_gui_pipe_reader_closed_pipe_cancels_without_error(monkeypatch):
    stopped, reads, events = _run_fake_pipe_reader(monkeypatch, [])

    assert stopped.is_set()
    assert reads == []
    assert events == []


def test_gui_pipe_reader_reports_unexpected_pipe_failure_once(monkeypatch):
    output = io.StringIO()
    stopped = threading.Event()
    monkeypatch.setattr(videocam, "_get_windows_pipe_info", lambda _stream: (17, 91))
    monkeypatch.setattr(
        videocam,
        "_peek_windows_pipe",
        lambda _handle: (_ for _ in ()).throw(videocam._GuiControlPipeFailure()),
    )

    videocam._read_gui_commands(stopped, videocam.GuiEventEmitter(output), object())

    event = json.loads(output.getvalue())
    assert stopped.is_set()
    assert event == {
        "version": 1,
        "event": "error",
        "code": "control_pipe",
        "message": "The desktop controller pipe failed. VideoCam is stopping safely.",
    }


@pytest.mark.parametrize("failure", [BrokenPipeError("pipe closed"), ValueError("I/O operation on closed file")])
def test_gui_event_emitter_disables_itself_after_output_pipe_closes(failure):
    class ClosedOutput:
        def __init__(self):
            self.write_calls = 0

        def write(self, _line):
            self.write_calls += 1
            raise failure

        def flush(self):
            raise AssertionError("flush must not run after write fails")

    output = ClosedOutput()
    emitter = videocam.GuiEventEmitter(output)

    assert emitter.emit("state", state="stopping") is False
    assert emitter.emit("stopped") is False
    assert output.write_calls == 1


def test_gui_event_emitter_does_not_swallow_unrelated_output_errors():
    class UnexpectedOutput:
        def write(self, _line):
            raise RuntimeError("unexpected writer failure")

        def flush(self):
            pass

    with pytest.raises(RuntimeError, match="unexpected writer failure"):
        videocam.GuiEventEmitter(UnexpectedOutput()).emit("state", state="stopping")


def test_gui_finalization_closes_session_when_event_output_pipe_breaks(monkeypatch):
    class BreakingOutput:
        def __init__(self):
            self.lines = []

        def write(self, line):
            if '"event":"stopping"' in line:
                raise BrokenPipeError("controller closed stdout")
            self.lines.append(line)
            return len(line)

        def flush(self):
            pass

    output = BreakingOutput()
    reader_done = threading.Event()

    class OpenStdin:
        def __iter__(self):
            return self

        def __next__(self):
            reader_done.wait(2)
            raise StopIteration

    monkeypatch.setattr(videocam, "sys", type("StdIo", (), {"stdin": OpenStdin(), "stdout": output})())
    monkeypatch.setattr(videocam, "resolve_adb", lambda *_args, **_kwargs: Path("adb.exe"))
    monkeypatch.setattr(
        videocam,
        "wait_for_usb_device",
        lambda *_args, **_kwargs: AdbDevice("private-serial", "device", "usb", "OPD2203"),
    )

    class FakeSession:
        def __init__(self):
            self.close_calls = 0

        def close(self):
            self.close_calls += 1
            return CleanupReport(forward_removed=True, process_stopped=True)

    session = FakeSession()
    monkeypatch.setattr(videocam, "ScrcpySession", lambda *_args, **_kwargs: session)
    info = type("Info", (), {"width": 1920, "height": 1080, "codec": "h264"})()

    def fake_run_session(_session, **_kwargs):
        reader_done.set()
        return 4, 1, info

    monkeypatch.setattr(videocam, "run_session", fake_run_session)
    cleanup_calls = []
    original_cleanup_payload = videocam._gui_cleanup_payload

    def capture_cleanup(report, **kwargs):
        cleanup_calls.append((report, kwargs))
        return original_cleanup_payload(report, **kwargs)

    monkeypatch.setattr(videocam, "_gui_cleanup_payload", capture_cleanup)
    args = videocam.build_parser().parse_args(["--gui-json", "--wait-seconds", "1"])

    assert videocam.run(args) == 0
    assert session.close_calls == 1
    assert len(cleanup_calls) == 1
    report, kwargs = cleanup_calls[0]
    assert report.forward_removed is True
    assert report.process_stopped is True
    assert kwargs["session_started"] is True
    assert any('"event":"state"' in line for line in output.lines)


@pytest.mark.skipif(os.name != "nt", reason="requires Windows anonymous-pipe stdin")
def test_windows_redirected_process_reaches_streaming_then_stops_cleanly():
    child = (
        "import json,sys,threading; "
        "from src.videocam import GuiEventEmitter,_read_gui_commands; "
        "stop=threading.Event(); emitter=GuiEventEmitter(sys.stdout); "
        "emitter.emit('state',state='streaming'); "
        "_read_gui_commands(stop,emitter,sys.stdin); "
        "emitter.emit('stopped',cleanup={'pending':False}); "
        "raise SystemExit(0)"
    )
    process = subprocess.Popen(
        [sys.executable, "-c", child],
        cwd=str(Path(__file__).resolve().parents[1]),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert process.stdout is not None
        assert process.stdin is not None
        assert process.stdout.readline().strip().endswith('"state":"streaming"}')
        process.stdin.write('{"version":1,"command":"stop"}\n')
        process.stdin.flush()
        stopped_line = process.stdout.readline().strip()
        assert stopped_line.endswith('"pending":false}}')
        assert process.wait(timeout=5) == 0
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=5)


class BlockingSocket:
    def __init__(self):
        self.closed = threading.Event()

    def recv(self, _size):
        self.closed.wait(2)
        return b""

    def shutdown(self, _how):
        self.closed.set()

    def close(self):
        self.closed.set()


class StartedSession:
    def __init__(self, sock):
        self.sock = sock

    def start(self):
        return self.sock

    def _device_transport_is_lost(self):
        return False


def test_run_session_closes_stream_on_cooperative_cancel(monkeypatch):
    sock = BlockingSocket()
    cancel = threading.Event()
    cancel.set()

    with pytest.raises(SessionCancelled):
        videocam.run_session(
            StartedSession(sock),
            config=SessionConfig(width=2, height=2, fps=1),
            probe=False,
            cancel_event=cancel,
        )

    assert sock.closed.is_set()


def test_gui_json_emits_versioned_state_stats_and_cleanup(monkeypatch):
    output = io.StringIO()

    class OpenStdin:
        def __iter__(self):
            return self

        def __next__(self):
            threading.Event().wait()
            raise StopIteration

    monkeypatch.setattr(videocam, "sys", type("StdIo", (), {"stdin": OpenStdin(), "stdout": output})())
    monkeypatch.setattr(videocam, "resolve_adb", lambda *_args, **_kwargs: Path("adb.exe"))
    monkeypatch.setattr(
        videocam,
        "wait_for_usb_device",
        lambda *_args, **_kwargs: AdbDevice("private-serial", "device", "usb", "OPD2203"),
    )

    class FakeSession:
        def close(self):
            return CleanupReport(forward_removed=True, process_stopped=True)

    monkeypatch.setattr(videocam, "ScrcpySession", lambda *_args, **_kwargs: FakeSession())
    info = type("Info", (), {"width": 1920, "height": 1080, "codec": "h264"})()

    def fake_run_session(_session, *, event_sink, **_kwargs):
        event_sink(
            {
                "event": "preview_ready",
                "preview": {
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
                },
            }
        )
        event_sink({"event": "state", "state": "streaming", "stream": videocam._stream_payload(info, fps=30)})
        event_sink({"event": "stats", "decoded": 4, "dropped": 1})
        return 4, 1, info

    monkeypatch.setattr(videocam, "run_session", fake_run_session)
    args = videocam.build_parser().parse_args(["--gui-json", "--wait-seconds", "1"])
    assert videocam.run(args) == 0

    events = [json.loads(line) for line in output.getvalue().splitlines()]
    assert [event["event"] for event in events] == [
        "state",
        "state",
        "state",
        "preview_ready",
        "state",
        "stats",
        "state",
        "stopped",
    ]
    assert all(event["version"] == 1 for event in events)
    assert events[1]["state"] == "connected"
    assert events[1]["device"]["name"] == "OnePlus Pad OPD2203"
    assert events[3]["preview"]["pixel_format"] == "BGRA32"
    assert events[4]["state"] == "streaming"
    assert events[5]["decoded"] == 4
    assert events[-1]["cleanup"] == {
        "mapping_removed": True,
        "process_stopped": True,
        "pending": False,
    }
    assert "private-serial" not in output.getvalue()
