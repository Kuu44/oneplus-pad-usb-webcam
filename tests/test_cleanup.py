from pathlib import Path
from types import SimpleNamespace
import json

import pytest

import src.session as session_module
import src.videocam as videocam
from src.devices import ADB_SERVER_PORT, AdbTransportError
from src.session import (
    ProcessIdentityState,
    ScrcpySession,
    SessionConfig,
    SessionError,
    StreamDisconnected,
    stop_recorded_session,
)


class FakeSocket:
    def __init__(self):
        self.closed = False

    def shutdown(self, _how):
        pass

    def settimeout(self, _timeout):
        pass

    def close(self):
        self.closed = True


class FakeListener:
    def __init__(self, stream=None):
        self.stream = stream
        self.closed = False
        self.timeout = None

    def settimeout(self, timeout):
        self.timeout = timeout

    def accept(self):
        if self.stream is None:
            raise TimeoutError()
        return self.stream, ("127.0.0.1", 12345)

    def close(self):
        self.closed = True


class FakeProcess:
    pid = 4242

    def __init__(self):
        self.terminated = False
        self.killed = False

    def poll(self):
        return None if not self.terminated and not self.killed else 0

    def terminate(self):
        self.terminated = True

    def kill(self):
        self.killed = True

    def wait(self, timeout=None):
        return 0


class RetryingProcess(FakeProcess):
    def __init__(self):
        super().__init__()
        self.wait_attempts = 0

    def poll(self):
        return 0 if self.terminated else None

    def wait(self, timeout=None):
        self.wait_attempts += 1
        if self.wait_attempts < 3:
            raise session_module.subprocess.TimeoutExpired("fake-process", timeout)
        self.terminated = True
        return 0


class ExitedProcess:
    pid = 4243

    def poll(self):
        return 1


def test_session_close_removes_only_its_reverse_and_process(tmp_path, monkeypatch):
    server = tmp_path / "scrcpy-server"
    server.write_bytes(b"server")
    adb_calls = []

    def fake_adb(_adb, *args, **kwargs):
        adb_calls.append((args, kwargs))
        return SimpleNamespace(returncode=0)

    fake_process = FakeProcess()
    fake_socket = FakeSocket()
    fake_listener = FakeListener(fake_socket)
    monkeypatch.setattr(session_module, "run_adb", fake_adb)
    monkeypatch.setattr(
        session_module,
        "discover_hardware_encoder",
        lambda *_args, **_kwargs: "c2.mtk.avc.encoder",
    )
    popen_calls = []
    monkeypatch.setattr(
        session_module.subprocess,
        "Popen",
        lambda *a, **k: popen_calls.append((a, k)) or fake_process,
    )
    monkeypatch.setattr(session_module, "reserve_loopback_listener", lambda: (fake_listener, 45678))
    monkeypatch.setattr(session_module, "preflight_adb_server", lambda: 41)

    target = tmp_path / "session.json"
    session = ScrcpySession(
        Path("adb.exe"),
        "private-serial",
        server,
        config=SessionConfig(width=2, height=2, fps=1),
        state_path=target,
        verify_server=False,
    )
    assert session.start() is fake_socket
    saved_state = json.loads(target.read_text(encoding="utf-8"))
    assert saved_state["mapping"] == "reverse"
    assert saved_state["reverse_socket"] == session.socket_name
    report = session.close()
    assert report.forward_removed is True
    assert report.process_stopped is True
    assert fake_socket.closed is True
    assert fake_listener.closed is True
    assert fake_process.terminated is True
    assert any(
        call[0][:3] == ("reverse", f"localabstract:{session.socket_name}", "tcp:45678")
        for call in adb_calls
    )
    assert any(
        call[0][:2] == ("reverse", "--remove")
        and call[0][2].startswith("localabstract:scrcpy_")
        for call in adb_calls
    )
    assert "video_encoder=c2.mtk.avc.encoder" in popen_calls[0][0][0]
    assert "tunnel_forward=true" not in popen_calls[0][0][0]
    assert "send_dummy_byte=true" not in popen_calls[0][0][0]
    assert popen_calls[0][0][0][1:3] == ["-P", str(ADB_SERVER_PORT)]
    assert popen_calls[0][1]["env"]["ADB_SERVER_PORT"] == str(ADB_SERVER_PORT)
    assert session.close().process_stopped is True


def test_session_start_reports_startup_adb_transport_loss_as_retryable(tmp_path, monkeypatch):
    server = tmp_path / "scrcpy-server"
    server.write_bytes(b"server")

    def fake_adb(_adb, *args, **_kwargs):
        assert args[0] == "push"
        raise AdbTransportError(
            "The USB ADB transport was lost. Reconnect the OnePlus Pad and keep USB debugging enabled."
        )

    monkeypatch.setattr(session_module, "run_adb", fake_adb)
    monkeypatch.setattr(session_module, "reserve_loopback_listener", lambda: (FakeListener(), 45678))

    session = ScrcpySession(
        Path("adb.exe"),
        "private-serial",
        server,
        config=SessionConfig(width=2, height=2, fps=1),
        verify_server=False,
    )

    with pytest.raises(StreamDisconnected, match="transport") as raised:
        session.start()

    assert "private-serial" not in str(raised.value)


def test_early_shell_exit_maps_to_retryable_only_after_transport_confirmation(monkeypatch):
    session = ScrcpySession(
        Path("adb.exe"),
        "private-serial",
        Path("scrcpy-server"),
        verify_server=False,
        connect_timeout=0.1,
    )
    session.local_port = 45678
    session.process = ExitedProcess()
    calls = []

    def fake_adb(_adb, *args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(
            returncode=1,
            stdout=b"",
            stderr=b"error: device 'private-serial' not found",
        )

    monkeypatch.setattr(session_module, "run_adb", fake_adb)

    with pytest.raises(StreamDisconnected, match="transport") as raised:
        session._connect()

    assert "private-serial" not in str(raised.value)
    assert calls[0][0] == ("get-state",)
    assert calls[0][1]["check"] is False


def test_early_shell_exit_with_authorized_transport_remains_terminal(monkeypatch):
    session = ScrcpySession(
        Path("adb.exe"),
        "private-serial",
        Path("scrcpy-server"),
        verify_server=False,
        connect_timeout=0.1,
    )
    session.local_port = 45678
    session.process = ExitedProcess()

    monkeypatch.setattr(
        session_module,
        "run_adb",
        lambda *_args, **_kwargs: SimpleNamespace(
            returncode=0,
            stdout=b"device\n",
            stderr=b"",
        ),
    )

    with pytest.raises(SessionError) as raised:
        session._connect()

    assert not isinstance(raised.value, StreamDisconnected)
    assert "scrcpy server exited" in str(raised.value)


def test_process_identity_state_distinguishes_match_gone_mismatch_unknown(monkeypatch):
    expected = {"executable": "adb.exe", "creation_time": 7}
    cases = [
        (({"executable": "adb.exe", "creation_time": 7}, True), ProcessIdentityState.MATCH),
        ((None, False), ProcessIdentityState.GONE),
        (({"executable": "other.exe", "creation_time": 7}, True), ProcessIdentityState.MISMATCH),
        ((None, None), ProcessIdentityState.UNKNOWN),
    ]
    for result, expected_state in cases:
        monkeypatch.setattr(session_module, "_read_process_identity", lambda _pid, result=result: result)
        assert session_module.process_identity_state(4242, expected) is expected_state
def test_stop_recorded_session_scopes_taskkill_and_legacy_forward(tmp_path, monkeypatch):
    state = tmp_path / "videocam-session.json"
    state.write_text(
        '{"owner": "VideoCam", "pid": 4242, "port": 45678, "serial": "private", "adb": "adb.exe"}',
        encoding="utf-8",
    )
    calls = []
    monkeypatch.setattr(session_module, "run_adb", lambda *args, **kwargs: calls.append((args, kwargs)) or SimpleNamespace(returncode=0))
    monkeypatch.setattr(session_module.subprocess, "run", lambda *args, **kwargs: calls.append((args, kwargs)))
    monkeypatch.setattr(session_module, "process_identity_state", lambda *_args: ProcessIdentityState.MATCH)
    state.write_text(
        '{"owner": "VideoCam", "pid": 4242, "port": 45678, "serial": "private", "adb": "adb.exe", '
        '"process_identity": {"executable": "adb.exe", "creation_time": 7}}',
        encoding="utf-8",
    )
    original_is_file = Path.is_file
    monkeypatch.setattr(Path, "is_file", lambda self: True if str(self) == "adb.exe" else original_is_file(self))

    assert stop_recorded_session(state) is True
    assert not state.exists()
    assert any("--remove" in call[0] and "tcp:45678" in call[0] for call in calls if call[0])
    assert any(
        call[0] and isinstance(call[0][0], list) and "taskkill.exe" in call[0][0] and "/PID" in call[0][0]
        for call in calls
    )
    taskkill_call = next(
        call for call in calls if call[0] and isinstance(call[0][0], list) and "taskkill.exe" in call[0][0]
    )
    assert taskkill_call[1]["timeout"] == session_module.TASKKILL_TIMEOUT_SECONDS


def test_stop_recorded_session_retains_state_when_taskkill_times_out(tmp_path, monkeypatch):
    state = tmp_path / "videocam-session.json"
    state.write_text(
        '{"owner": "VideoCam", "pid": 4242, "port": 45678, "serial": "private", "adb": "adb.exe", '
        '"process_identity": {"executable": "adb.exe", "creation_time": 7}}',
        encoding="utf-8",
    )
    taskkill_calls = []
    monkeypatch.setattr(session_module, "run_adb", lambda *args, **kwargs: SimpleNamespace(returncode=0))
    monkeypatch.setattr(session_module, "process_identity_state", lambda *_args: ProcessIdentityState.MATCH)

    def timeout_taskkill(*args, **kwargs):
        taskkill_calls.append((args, kwargs))
        raise session_module.subprocess.TimeoutExpired(args[0], kwargs["timeout"])

    monkeypatch.setattr(session_module.subprocess, "run", timeout_taskkill)
    original_is_file = Path.is_file
    monkeypatch.setattr(Path, "is_file", lambda self: True if str(self) == "adb.exe" else original_is_file(self))

    with pytest.raises(SessionError, match="could not start process cleanup"):
        stop_recorded_session(state)

    assert state.exists()
    saved = json.loads(state.read_text(encoding="utf-8"))
    assert saved.get("process_active", True) is True
    assert len(taskkill_calls) == 1
    assert taskkill_calls[0][1]["timeout"] == session_module.TASKKILL_TIMEOUT_SECONDS


def test_stop_refuses_a_reused_pid_and_only_removes_scoped_state(tmp_path, monkeypatch):
    state = tmp_path / "videocam-session.json"
    state.write_text(
        '{"owner": "VideoCam", "pid": 4242, "port": 45678, "serial": "private", "adb": "adb.exe", '
        '"process_identity": {"executable": "adb.exe", "creation_time": 7}}',
        encoding="utf-8",
    )
    calls = []
    monkeypatch.setattr(
        session_module,
        "run_adb",
        lambda *args, **kwargs: calls.append((args, kwargs)) or SimpleNamespace(returncode=0),
    )
    monkeypatch.setattr(session_module, "process_identity_state", lambda *_args: ProcessIdentityState.MISMATCH)
    monkeypatch.setattr(session_module.subprocess, "run", lambda *args, **kwargs: calls.append((args, kwargs)))
    original_is_file = Path.is_file
    monkeypatch.setattr(Path, "is_file", lambda self: True if str(self) == "adb.exe" else original_is_file(self))

    with pytest.raises(SessionError, match="different process"):
        stop_recorded_session(state)
    assert state.exists()
    assert any("--remove" in call[0] and "tcp:45678" in call[0] for call in calls if call[0])
    assert not any(
        call[0] and isinstance(call[0][0], list) and "taskkill.exe" in call[0][0]
        for call in calls
    )


def test_stop_recorded_session_removes_only_recorded_reverse_mapping(tmp_path, monkeypatch):
    state = tmp_path / "videocam-session.json"
    state.write_text(
        '{"owner": "VideoCam", "pid": 4242, "port": 45678, '
        '"mapping": "reverse", "reverse_socket": "scrcpy_1234abcd", '
        '"serial": "private", "adb": "adb.exe", '
        '"process_identity": {"executable": "adb.exe", "creation_time": 7}}',
        encoding="utf-8",
    )
    calls = []
    monkeypatch.setattr(
        session_module,
        "run_adb",
        lambda *args, **kwargs: calls.append((args, kwargs)) or SimpleNamespace(returncode=0),
    )
    monkeypatch.setattr(session_module, "process_identity_state", lambda *_args: ProcessIdentityState.GONE)
    monkeypatch.setattr(session_module.subprocess, "run", lambda *args, **kwargs: calls.append((args, kwargs)))
    original_is_file = Path.is_file
    monkeypatch.setattr(Path, "is_file", lambda self: True if str(self) == "adb.exe" else original_is_file(self))

    assert stop_recorded_session(state) is True
    assert any(
        list(call[0][:4]) == [Path("adb.exe"), "reverse", "--remove", "localabstract:scrcpy_1234abcd"]
        for call in calls
        if call[0]
    )
    assert not any(call[0] and call[0][1] == "forward" for call in calls if call[0])


def test_close_retains_failed_process_for_a_later_retry(tmp_path, monkeypatch):
    server = tmp_path / "scrcpy-server"
    server.write_bytes(b"server")
    fake_socket = FakeSocket()
    fake_listener = FakeListener(fake_socket)
    process = RetryingProcess()
    remove_attempts = []

    def fake_adb(_adb, *args, **kwargs):
        if args[:2] == ("reverse", "--remove"):
            remove_attempts.append(args)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(session_module, "run_adb", fake_adb)
    monkeypatch.setattr(session_module, "discover_hardware_encoder", lambda *_args, **_kwargs: "c2.mtk.avc.encoder")
    monkeypatch.setattr(session_module, "preflight_adb_server", lambda: 41)
    monkeypatch.setattr(session_module, "reserve_loopback_listener", lambda: (fake_listener, 45678))
    monkeypatch.setattr(session_module.subprocess, "Popen", lambda *_args, **_kwargs: process)
    state = tmp_path / "session.json"
    session = ScrcpySession(Path("adb.exe"), "private-serial", server, state_path=state, verify_server=False)
    session.start()

    first = session.close()
    assert first.process_stopped is False
    assert first.forward_removed is True
    assert session.process is process
    assert session._closed is False
    assert state.exists()

    second = session.close()
    assert second.process_stopped is True
    assert second.forward_removed is True
    assert session.process is None
    assert session._closed is True
    assert not state.exists()
    assert len(remove_attempts) == 1


def test_close_retains_failed_reverse_mapping_for_a_later_retry(tmp_path, monkeypatch):
    server = tmp_path / "scrcpy-server"
    server.write_bytes(b"server")
    fake_socket = FakeSocket()
    fake_listener = FakeListener(fake_socket)
    process = FakeProcess()
    remove_attempts = []

    def fake_adb(_adb, *args, **kwargs):
        if args[:2] == ("reverse", "--remove"):
            remove_attempts.append(args)
            return SimpleNamespace(returncode=1 if len(remove_attempts) == 1 else 0)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(session_module, "run_adb", fake_adb)
    monkeypatch.setattr(session_module, "discover_hardware_encoder", lambda *_args, **_kwargs: "c2.mtk.avc.encoder")
    monkeypatch.setattr(session_module, "preflight_adb_server", lambda: 41)
    monkeypatch.setattr(session_module, "reserve_loopback_listener", lambda: (fake_listener, 45678))
    monkeypatch.setattr(session_module.subprocess, "Popen", lambda *_args, **_kwargs: process)
    state = tmp_path / "session.json"
    session = ScrcpySession(Path("adb.exe"), "private-serial", server, state_path=state, verify_server=False)
    session.start()

    first = session.close()
    assert first.forward_removed is False
    assert first.process_stopped is True
    assert session._reverse_active is True
    assert session._closed is False
    assert state.exists()

    second = session.close()
    assert second.forward_removed is True
    assert second.process_stopped is True
    assert session._reverse_active is False
    assert session._closed is True
    assert not state.exists()
    assert len(remove_attempts) == 2


def test_stop_recorded_session_persists_reverse_success_when_process_stop_fails(tmp_path, monkeypatch):
    state = tmp_path / "videocam-session.json"
    state.write_text(
        '{"owner": "VideoCam", "pid": 4242, "port": 45678, "mapping": "reverse", '
        '"reverse_socket": "scrcpy_1234abcd", "serial": "private", '
        '"adb": "adb.exe", "process_identity": {"executable": "adb.exe", "creation_time": 7}}',
        encoding="utf-8",
    )
    adb_attempts = []
    kill_attempts = []

    monkeypatch.setattr(
        session_module,
        "run_adb",
        lambda *args, **kwargs: adb_attempts.append((args, kwargs))
        or SimpleNamespace(
            returncode=0,
            stdout=(
                b"localabstract:scrcpy_1234abcd tcp:45678\n"
                if args[1:3] == ("reverse", "--list")
                else b""
            ),
        ),
    )
    monkeypatch.setattr(session_module, "process_identity_state", lambda *_args: ProcessIdentityState.MATCH)
    monkeypatch.setattr(
        session_module.subprocess,
        "run",
        lambda *args, **kwargs: kill_attempts.append((args, kwargs))
            or SimpleNamespace(returncode=1 if len(kill_attempts) == 1 else 0),
    )
    original_is_file = Path.is_file
    monkeypatch.setattr(Path, "is_file", lambda self: True if str(self) == "adb.exe" else original_is_file(self))

    with pytest.raises(SessionError, match="could not complete"):
        stop_recorded_session(state)
    assert state.exists()
    saved = json.loads(state.read_text(encoding="utf-8"))
    assert saved["mapping_active"] is False
    assert saved.get("process_active", True) is True
    assert stop_recorded_session(state) is True
    assert not state.exists()
    assert sum(item[0][1:3] == ("reverse", "--list") for item in adb_attempts) == 1
    assert sum(item[0][1:3] == ("reverse", "--remove") for item in adb_attempts) == 1
    assert len(kill_attempts) == 2


def test_stop_recorded_session_persists_process_success_when_reverse_removal_fails(tmp_path, monkeypatch):
    state = tmp_path / "videocam-session.json"
    state.write_text(
        '{"owner": "VideoCam", "pid": 4242, "port": 45678, "mapping": "reverse", '
        '"reverse_socket": "scrcpy_1234abcd", "serial": "private", '
        '"adb": "adb.exe", "process_identity": {"executable": "adb.exe", "creation_time": 7}}',
        encoding="utf-8",
    )
    adb_attempts = []
    kill_attempts = []

    def fake_adb(*args, **kwargs):
        adb_attempts.append((args, kwargs))
        if args[1:3] == ("reverse", "--list"):
            result = b"localabstract:scrcpy_1234abcd tcp:45678\n"
            return SimpleNamespace(returncode=0, stdout=result)
        remove_count = sum(item[0][1:3] == ("reverse", "--remove") for item in adb_attempts)
        return SimpleNamespace(returncode=1 if remove_count == 1 else 0, stdout=b"")

    monkeypatch.setattr(session_module, "run_adb", fake_adb)
    monkeypatch.setattr(session_module, "process_identity_state", lambda *_args: ProcessIdentityState.MATCH)
    monkeypatch.setattr(
        session_module.subprocess,
        "run",
        lambda *args, **kwargs: kill_attempts.append((args, kwargs)) or SimpleNamespace(returncode=0),
    )
    original_is_file = Path.is_file
    monkeypatch.setattr(Path, "is_file", lambda self: True if str(self) == "adb.exe" else original_is_file(self))

    with pytest.raises(SessionError, match="could not complete"):
        stop_recorded_session(state)
    assert state.exists()
    saved = json.loads(state.read_text(encoding="utf-8"))
    assert saved.get("mapping_active", True) is True
    assert saved["process_active"] is False
    assert len(kill_attempts) == 1

    assert stop_recorded_session(state) is True
    assert not state.exists()
    assert sum(item[0][1:3] == ("reverse", "--list") for item in adb_attempts) == 3
    assert sum(item[0][1:3] == ("reverse", "--remove") for item in adb_attempts) == 2
    assert len(kill_attempts) == 1


def test_stop_recorded_session_accepts_already_absent_reverse_mapping_only_after_readback(tmp_path, monkeypatch):
    state = tmp_path / "videocam-session.json"
    state.write_text(
        '{"owner": "VideoCam", "pid": 4242, "port": 45678, "mapping": "reverse", '
        '"reverse_socket": "scrcpy_1234abcd", "serial": "private", '
        '"adb": "adb.exe", "process_identity": {"executable": "adb.exe", "creation_time": 7}}',
        encoding="utf-8",
    )
    adb_attempts = []
    monkeypatch.setattr(
        session_module,
        "run_adb",
        lambda *args, **kwargs: adb_attempts.append((args, kwargs))
        or SimpleNamespace(returncode=0, stdout=b""),
    )
    monkeypatch.setattr(session_module, "process_identity_state", lambda *_args: ProcessIdentityState.GONE)
    original_is_file = Path.is_file
    monkeypatch.setattr(Path, "is_file", lambda self: True if str(self) == "adb.exe" else original_is_file(self))

    assert stop_recorded_session(state) is True
    assert not state.exists()
    assert len(adb_attempts) == 1
    assert adb_attempts[0][0][1:3] == ("reverse", "--list")


def test_stop_recorded_session_rejects_explicit_unknown_mapping_without_commands(tmp_path, monkeypatch):
    state = tmp_path / "videocam-session.json"
    state.write_text(
        '{"owner": "VideoCam", "pid": 4242, "mapping": "mystery", '
        '"port": 45678, "serial": "private", "adb": "adb.exe"}',
        encoding="utf-8",
    )
    calls = []
    monkeypatch.setattr(session_module, "run_adb", lambda *args, **kwargs: calls.append((args, kwargs)))
    monkeypatch.setattr(session_module.subprocess, "run", lambda *args, **kwargs: calls.append((args, kwargs)))

    with pytest.raises(SessionError, match="unknown mapping"):
        stop_recorded_session(state)
    assert state.exists()
    assert calls == []


def test_stop_command_reports_cleanup_failure_without_no_active(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(videocam, "DEFAULT_STATE", tmp_path / "videocam-session.json")
    monkeypatch.setattr(
        videocam,
        "stop_recorded_session",
        lambda _path: (_ for _ in ()).throw(SessionError("recovery state was retained")),
    )

    assert videocam.main(["--stop"]) == 1
    captured = capsys.readouterr()
    assert "recovery state was retained" in captured.err
    assert "No active" not in captured.out
