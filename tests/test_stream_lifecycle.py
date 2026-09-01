from pathlib import Path
import struct
import threading

import pytest

import src.videocam as videocam
from src.frames import LatestFrameQueue
from src.protocol import ProtocolError
from src.session import CleanupReport, SessionConfig, SessionError, StreamDisconnected


@pytest.fixture(autouse=True)
def isolate_default_state(tmp_path, monkeypatch):
    """Keep the physical machine's recovery file out of unit-test decisions."""

    monkeypatch.setattr(videocam, "DEFAULT_STATE", tmp_path / "videocam-session.json")


class ScriptedSocket:
    def __init__(self, *chunks):
        self.chunks = list(chunks)

    def recv(self, _size):
        return self.chunks.pop(0) if self.chunks else b""


class StopBeforeEofSocket(ScriptedSocket):
    def __init__(self, stop, *chunks):
        super().__init__(*chunks)
        self.stop = stop

    def recv(self, size):
        chunk = super().recv(size)
        if not chunk:
            self.stop.set()
        return chunk


class HeaderOnlyDecoder:
    def __init__(self, _info):
        pass

    def flush(self):
        return []


class SessionSocket(ScriptedSocket):
    def shutdown(self, _how):
        pass

    def close(self):
        pass


class FakeSession:
    def __init__(self, sock, *, transport_lost):
        self.sock = sock
        self.transport_lost = transport_lost
        self.transport_checks = 0

    def start(self):
        return self.sock

    def _device_transport_is_lost(self):
        self.transport_checks += 1
        return self.transport_lost


class RunSession:
    def __init__(self, cleanup):
        self.cleanup = cleanup
        self.close_calls = 0

    def close(self):
        self.close_calls += 1
        return self.cleanup


def _patch_run_dependencies(monkeypatch, session, *, wait_calls=None):
    monkeypatch.setattr(videocam, "resolve_adb", lambda *_args, **_kwargs: Path("adb.exe"))
    monkeypatch.setattr(
        videocam,
        "wait_for_usb_device",
        lambda *_args, **_kwargs: (wait_calls.append(True) if wait_calls is not None else None)
        or type("Device", (), {"serial": "private"})(),
    )
    monkeypatch.setattr(videocam, "ScrcpySession", lambda *_args, **_kwargs: session)


def test_run_refuses_to_touch_a_retained_state(tmp_path, monkeypatch):
    state = tmp_path / "videocam-session.json"
    retained = b'{"owner":"VideoCam","mapping_active":false,"process_active":true}'
    state.write_bytes(retained)
    monkeypatch.setattr(videocam, "DEFAULT_STATE", state)
    actions = []
    monkeypatch.setattr(
        videocam,
        "resolve_adb",
        lambda *_args, **_kwargs: actions.append("resolve_adb") or Path("adb.exe"),
    )
    monkeypatch.setattr(
        videocam,
        "wait_for_usb_device",
        lambda *_args, **_kwargs: actions.append("wait_for_usb_device"),
    )
    monkeypatch.setattr(
        videocam,
        "ScrcpySession",
        lambda *_args, **_kwargs: actions.append("ScrcpySession"),
    )

    args = videocam.build_parser().parse_args(["--probe", "--wait-seconds", "1"])
    with pytest.raises(SessionError, match=r"Stop-VideoCam\.cmd"):
        videocam.run(args)

    assert state.read_bytes() == retained
    assert actions == []


def test_run_uses_normal_session_path_when_state_is_absent(tmp_path, monkeypatch):
    session = RunSession(CleanupReport(forward_removed=True, process_stopped=True))
    _patch_run_dependencies(monkeypatch, session)
    monkeypatch.setattr(videocam, "DEFAULT_STATE", tmp_path / "videocam-session.json")
    calls = []
    monkeypatch.setattr(videocam, "resolve_adb", lambda *_args, **_kwargs: calls.append("resolve") or Path("adb.exe"))
    monkeypatch.setattr(
        videocam,
        "wait_for_usb_device",
        lambda *_args, **_kwargs: calls.append("wait") or type("Device", (), {"serial": "private"})(),
    )
    info = type("Info", (), {"width": 2, "height": 2, "codec": "h264"})()
    monkeypatch.setattr(videocam, "run_session", lambda *_args, **_kwargs: (1, 0, info))

    args = videocam.build_parser().parse_args(["--probe", "--wait-seconds", "1"])
    assert videocam.run(args) == 0
    assert calls == ["resolve", "wait"]
    assert session.close_calls == 1


def test_unexpected_clean_eof_after_header_is_retryable(monkeypatch):
    monkeypatch.setattr(videocam, "H264Decoder", HeaderOnlyDecoder)
    header = struct.pack(">4sII", b"h264", 2, 2)
    state = videocam.ReaderState()
    stop = threading.Event()
    queue = LatestFrameQueue()

    videocam._decode_reader(ScriptedSocket(header, b""), queue, state, stop, SessionConfig(2, 2, 1))

    assert isinstance(state.error, StreamDisconnected)
    assert "stream ended" in str(state.error)
    assert state.done is True


def test_unexpected_clean_eof_before_header_is_retryable():
    state = videocam.ReaderState()
    stop = threading.Event()
    queue = LatestFrameQueue()

    videocam._decode_reader(ScriptedSocket(b""), queue, state, stop, SessionConfig(2, 2, 1))

    assert isinstance(state.error, StreamDisconnected)
    assert "before the video header" in str(state.error)
    assert state.done is True


def test_partial_header_eof_remains_protocol_error():
    state = videocam.ReaderState()
    stop = threading.Event()
    queue = LatestFrameQueue()

    videocam._decode_reader(ScriptedSocket(b"\x00"), queue, state, stop, SessionConfig(2, 2, 1))

    assert isinstance(state.error, ProtocolError)
    assert "partial scrcpy video header" in str(state.error)
    assert not isinstance(state.error, StreamDisconnected)
    assert state.done is True


@pytest.mark.parametrize("failure", ["eof", "oserror"])
@pytest.mark.parametrize("transport_lost", [True, False])
def test_reverse_socket_failure_requires_adb_transport_confirmation(
    monkeypatch,
    failure,
    transport_lost,
):
    monkeypatch.setattr(videocam, "H264Decoder", HeaderOnlyDecoder)
    header = struct.pack(">4sII", b"h264", 2, 2)

    class FailingSocket(SessionSocket):
        def __init__(self):
            super().__init__(header)

        def recv(self, size):
            if self.chunks:
                return super().recv(size)
            if failure == "eof":
                return b""
            raise ConnectionResetError("simulated forwarded-socket loss")

    session = FakeSession(FailingSocket(), transport_lost=transport_lost)
    config = SessionConfig(2, 2, 1)

    expected_error = StreamDisconnected if transport_lost else SessionError
    with pytest.raises(expected_error) as raised:
        videocam.run_session(session, config=config, probe=True)

    assert session.transport_checks == 1
    if not transport_lost:
        assert not isinstance(raised.value, StreamDisconnected)
        assert "remained connected" in str(raised.value)


def test_eof_after_intentional_shutdown_is_clean(monkeypatch):
    monkeypatch.setattr(videocam, "H264Decoder", HeaderOnlyDecoder)
    state = videocam.ReaderState()
    stop = threading.Event()
    queue = LatestFrameQueue()
    header = struct.pack(">4sII", b"h264", 2, 2)

    videocam._decode_reader(
        StopBeforeEofSocket(stop, header, b""),
        queue,
        state,
        stop,
        SessionConfig(2, 2, 1),
    )

    assert state.error is None
    assert state.done is True


def test_run_does_not_report_success_when_cleanup_is_partial(monkeypatch, capsys):
    session = RunSession(CleanupReport(forward_removed=False, process_stopped=True))
    _patch_run_dependencies(monkeypatch, session)
    monkeypatch.setattr(
        videocam,
        "run_session",
        lambda *_args, **_kwargs: (1, 0, type("Info", (), {"width": 2, "height": 2, "codec": "h264"})()),
    )

    args = videocam.build_parser().parse_args(["--probe", "--wait-seconds", "1"])
    with pytest.raises(SessionError, match=r"Stop-VideoCam\.cmd"):
        videocam.run(args)

    assert session.close_calls == 1
    assert "VideoCam stopped" not in capsys.readouterr().out


def test_run_does_not_reconnect_when_retryable_error_cleanup_is_partial(monkeypatch, capsys):
    session = RunSession(CleanupReport(forward_removed=True, process_stopped=False))
    wait_calls = []
    _patch_run_dependencies(monkeypatch, session, wait_calls=wait_calls)
    original = StreamDisconnected("USB stream dropped")
    monkeypatch.setattr(
        videocam,
        "run_session",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(original),
    )

    args = videocam.build_parser().parse_args(["--wait-seconds", "15"])
    with pytest.raises(StreamDisconnected) as raised:
        videocam.run(args)

    assert raised.value is original
    notes = " ".join(str(note) for note in getattr(raised.value, "__notes__", ()))
    assert "USB stream dropped" in str(raised.value)
    assert "could not complete session cleanup" in notes
    assert "recovery state was retained" in notes
    assert "Stop-VideoCam.cmd" in notes
    assert session.close_calls == 1
    assert len(wait_calls) == 1
    assert "Waiting for USB reconnection" not in capsys.readouterr().out


def test_main_surfaces_retryable_error_when_cleanup_raises(monkeypatch, capsys):
    session = RunSession(None)
    wait_calls = []
    _patch_run_dependencies(monkeypatch, session, wait_calls=wait_calls)
    original = StreamDisconnected("USB stream dropped")

    def fail_cleanup():
        session.close_calls += 1
        raise SessionError("reverse mapping cleanup failed")

    monkeypatch.setattr(session, "close", fail_cleanup)
    monkeypatch.setattr(
        videocam,
        "run_session",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(original),
    )

    assert videocam.main(["--wait-seconds", "15"]) == 1

    captured = capsys.readouterr()
    assert "USB stream dropped" in captured.err
    assert "could not complete session cleanup" in captured.err
    assert "recovery state was retained" in captured.err
    assert "Stop-VideoCam.cmd" in captured.err
    assert "Waiting for USB reconnection" not in captured.out
    assert wait_calls == [True]


def test_run_preserves_terminal_error_and_surfaces_cleanup_failure(monkeypatch):
    session = RunSession(CleanupReport(forward_removed=False, process_stopped=False))
    _patch_run_dependencies(monkeypatch, session)
    original = ProtocolError("malformed video header")
    monkeypatch.setattr(
        videocam,
        "run_session",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(original),
    )

    args = videocam.build_parser().parse_args(["--probe", "--wait-seconds", "1"])
    with pytest.raises(ProtocolError) as raised:
        videocam.run(args)

    assert raised.value is original
    notes = " ".join(str(note) for note in getattr(raised.value, "__notes__", ()))
    assert "could not complete session cleanup" in notes
    assert "recovery state was retained" in notes
    assert "Stop-VideoCam.cmd" in notes
    assert session.close_calls == 1


def test_main_prints_terminal_error_and_cleanup_note(monkeypatch, capsys):
    original = ProtocolError("malformed video header")
    original.add_note(
        "VideoCam could not complete session cleanup. The recovery state was retained. "
        "Run Stop-VideoCam.cmd and retry cleanup before starting VideoCam again."
    )
    monkeypatch.setattr(videocam, "run", lambda _args: (_ for _ in ()).throw(original))

    assert videocam.main([]) == 1
    assert capsys.readouterr().err == (
        "VideoCam error: malformed video header "
        "VideoCam could not complete session cleanup. The recovery state was retained. "
        "Run Stop-VideoCam.cmd and retry cleanup before starting VideoCam again.\n"
    )


def test_run_keyboard_interrupt_requires_complete_cleanup(monkeypatch, capsys):
    session = RunSession(CleanupReport(forward_removed=True, process_stopped=False))
    _patch_run_dependencies(monkeypatch, session)
    monkeypatch.setattr(
        videocam,
        "run_session",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(KeyboardInterrupt()),
    )

    args = videocam.build_parser().parse_args(["--probe", "--wait-seconds", "1"])
    with pytest.raises(SessionError, match=r"Stop-VideoCam\.cmd"):
        videocam.run(args)

    assert session.close_calls == 1
    assert "Stopping VideoCam" not in capsys.readouterr().out


def test_run_reports_success_only_after_complete_cleanup(monkeypatch, capsys):
    session = RunSession(CleanupReport(forward_removed=True, process_stopped=True))
    _patch_run_dependencies(monkeypatch, session)
    info = type("Info", (), {"width": 2, "height": 2, "codec": "h264"})()
    monkeypatch.setattr(videocam, "run_session", lambda *_args, **_kwargs: (1, 0, info))

    args = videocam.build_parser().parse_args(["--probe", "--wait-seconds", "1"])
    assert videocam.run(args) == 0
    assert session.close_calls == 1
    assert "VideoCam stopped: decoded=1" in capsys.readouterr().out


def test_run_reconnects_only_after_complete_cleanup(monkeypatch, capsys):
    sessions = [
        RunSession(CleanupReport(forward_removed=True, process_stopped=True)),
        RunSession(CleanupReport(forward_removed=True, process_stopped=True)),
    ]
    created_sessions = sessions.copy()
    wait_calls = []
    monkeypatch.setattr(videocam, "resolve_adb", lambda *_args, **_kwargs: Path("adb.exe"))
    monkeypatch.setattr(
        videocam,
        "wait_for_usb_device",
        lambda *_args, **_kwargs: wait_calls.append(True)
        or type("Device", (), {"serial": "private"})(),
    )
    monkeypatch.setattr(videocam, "ScrcpySession", lambda *_args, **_kwargs: sessions.pop(0))
    info = type("Info", (), {"width": 2, "height": 2, "codec": "h264"})()
    outcomes = iter([
        StreamDisconnected("USB stream dropped"),
        (1, 0, info),
    ])

    def fake_run_session(*_args, **_kwargs):
        outcome = next(outcomes)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    monkeypatch.setattr(videocam, "run_session", fake_run_session)
    monkeypatch.setattr(videocam.time, "sleep", lambda *_args, **_kwargs: None)

    args = videocam.build_parser().parse_args(["--wait-seconds", "15"])
    assert videocam.run(args) == 0
    assert len(wait_calls) == 2
    assert all(session.close_calls == 1 for session in created_sessions)
    output = capsys.readouterr().out
    assert "Waiting for USB reconnection" in output
    assert "VideoCam stopped: decoded=1" in output


def test_run_keyboard_interrupt_succeeds_after_complete_cleanup(monkeypatch, capsys):
    session = RunSession(CleanupReport(forward_removed=True, process_stopped=True))
    _patch_run_dependencies(monkeypatch, session)
    monkeypatch.setattr(
        videocam,
        "run_session",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(KeyboardInterrupt()),
    )

    args = videocam.build_parser().parse_args(["--probe", "--wait-seconds", "1"])
    assert videocam.run(args) == 0
    assert session.close_calls == 1
    assert capsys.readouterr().out == "Stopping VideoCam...\n"
