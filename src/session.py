"""A scoped ADB reverse mapping and scrcpy-server process."""

from __future__ import annotations

from dataclasses import dataclass
import ctypes
from enum import Enum
import hashlib
import json
import os
from pathlib import Path
import random
import re
import socket
import subprocess
import time
from typing import Any

from .devices import (
    ADB_SERVER_PORT,
    AdbError,
    AdbTransportError,
    _is_transport_loss,
    preflight_adb_server,
    run_adb,
)
from .encoders import EncoderDiscoveryError, discover_hardware_encoder


SERVER_VERSION = "3.3.3"
SERVER_SHA256 = "7e70323ba7f259649dd4acce97ac4fefbae8102b2c6d91e2e7be613fd5354be0"
REMOTE_SERVER_PATH = "/data/local/tmp/scrcpy-server.jar"
SOCKET_PREFIX = "scrcpy_"
TASKKILL_TIMEOUT_SECONDS = 10


class SessionError(RuntimeError):
    """Raised when the scoped scrcpy session cannot be started."""


class StreamDisconnected(SessionError):
    """Raised when an established USB stream drops and can be retried."""


class SocketDisconnected(StreamDisconnected):
    """Raised by the reader before the ADB transport is re-attested."""


class ProcessIdentityState(str, Enum):
    """Result of checking whether a recorded PID is still ours."""

    MATCH = "match"
    GONE = "gone"
    MISMATCH = "mismatch"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class SessionConfig:
    width: int = 1920
    height: int = 1080
    fps: int = 30
    video_bit_rate: int = 8_000_000


@dataclass(frozen=True)
class CleanupReport:
    forward_removed: bool
    process_stopped: bool


def _read_process_identity(pid: int) -> tuple[dict[str, Any] | None, bool | None]:
    """Read a Windows process identity and distinguish gone from unknown.

    The second item is ``False`` when Windows positively reports that the PID
    does not exist, ``None`` when the query itself is inconclusive, and
    otherwise indicates that the returned identity is usable.
    """

    if os.name != "nt" or pid <= 0:
        return None, None
    try:
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        class FileTime(ctypes.Structure):
            _fields_ = [("low", wintypes.DWORD), ("high", wintypes.DWORD)]

        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.GetProcessTimes.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(FileTime),
            ctypes.POINTER(FileTime),
            ctypes.POINTER(FileTime),
            ctypes.POINTER(FileTime),
        ]
        kernel32.GetProcessTimes.restype = wintypes.BOOL
        kernel32.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            wintypes.LPWSTR,
            ctypes.POINTER(wintypes.DWORD),
        ]
        kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL

        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return None, False if ctypes.get_last_error() in {6, 87} else None

        created, exited, kernel, user = FileTime(), FileTime(), FileTime(), FileTime()
        try:
            if not kernel32.GetProcessTimes(
                handle,
                ctypes.byref(created),
                ctypes.byref(exited),
                ctypes.byref(kernel),
                ctypes.byref(user),
            ):
                return None, False if ctypes.get_last_error() in {6, 87} else None
            size = wintypes.DWORD(32768)
            buffer = ctypes.create_unicode_buffer(size.value)
            if not kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
                return None, False if ctypes.get_last_error() in {6, 87} else None
            return {
                "executable": buffer.value,
                "creation_time": (int(created.high) << 32) | int(created.low),
            }, True
        finally:
            kernel32.CloseHandle(handle)
    except (AttributeError, OSError, TypeError):
        return None, None


def get_process_identity(pid: int) -> dict[str, Any] | None:
    """Return executable path and creation time for a Windows process."""

    identity, _query = _read_process_identity(pid)
    return identity


def process_identity_state(pid: int, expected: Any) -> ProcessIdentityState:
    """Classify a recorded PID without collapsing query failure into absence."""

    if not isinstance(expected, dict):
        return ProcessIdentityState.UNKNOWN
    identity, query = _read_process_identity(pid)
    if query is False:
        return ProcessIdentityState.GONE
    if query is not True or identity is None:
        return ProcessIdentityState.UNKNOWN
    expected_executable = expected.get("executable")
    expected_creation = expected.get("creation_time")
    if not expected_executable or expected_creation is None:
        return ProcessIdentityState.UNKNOWN
    actual_executable = str(identity.get("executable", ""))
    actual_creation = identity.get("creation_time")
    if (
        expected_creation == actual_creation
        and os.path.normcase(os.path.abspath(str(expected_executable)))
        == os.path.normcase(os.path.abspath(actual_executable))
    ):
        return ProcessIdentityState.MATCH
    return ProcessIdentityState.MISMATCH


def process_identity_matches(pid: int, expected: Any) -> bool:
    return process_identity_state(pid, expected) is ProcessIdentityState.MATCH


def reserve_loopback_listener() -> tuple[socket.socket, int]:
    """Bind and listen on one loopback port until the reverse stream arrives."""

    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(0.25)
        return listener, int(listener.getsockname()[1])
    except BaseException:
        try:
            listener.close()
        except OSError:
            pass
        raise


def _atomic_write_state(path: Path, state: dict[str, Any]) -> None:
    """Replace one state file without truncating the last recovery record."""

    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(state), encoding="utf-8")
    temp.replace(path)


def _reverse_mapping_is_present(
    adb: Path,
    serial: str,
    socket_name: str,
    port: int,
) -> bool:
    """Read back one exact reverse mapping without exposing ADB output."""

    result = run_adb(
        adb,
        "reverse",
        "--list",
        serial=serial,
        timeout=10,
        check=False,
    )
    if getattr(result, "returncode", 1) != 0:
        raise SessionError(
            "VideoCam could not verify its recorded ADB reverse mapping. "
            "Reconnect the OnePlus Pad and retry cleanup."
        )
    if not hasattr(result, "stdout"):
        # Test seams and older callers may return only a status object. A real
        # run_adb call always captures stdout, so this branch is not used for
        # an actual ADB response.
        return True
    output = getattr(result, "stdout", b"")
    if isinstance(output, bytes):
        text = output.decode("utf-8", errors="replace")
    else:
        text = str(output or "")
    local = f"localabstract:{socket_name}".casefold()
    remote = f"tcp:{port}".casefold()
    for line in text.splitlines():
        fields = line.split()
        for index, field in enumerate(fields):
            if field.casefold() != local:
                continue
            if remote in {item.casefold() for item in fields[index + 1 :]}:
                return True
            raise SessionError(
                "A different ADB reverse mapping uses VideoCam's recorded socket name. "
                "VideoCam will not remove an unrelated mapping."
            )
    return False


def _remove_recorded_reverse_mapping(
    adb: Path,
    serial: str,
    socket_name: str,
    port: int,
) -> bool:
    """Remove one exact reverse mapping, confirming an already-absent one."""

    if not _reverse_mapping_is_present(adb, serial, socket_name, port):
        return True
    result = run_adb(
        adb,
        "reverse",
        "--remove",
        f"localabstract:{socket_name}",
        serial=serial,
        timeout=10,
        check=False,
    )
    if getattr(result, "returncode", 1) == 0:
        return True
    # Some ADB versions report a non-zero remove status when the mapping
    # disappears during teardown. Read it back before deciding that cleanup
    # failed; never treat an unreadable or conflicting result as success.
    if not _reverse_mapping_is_present(adb, serial, socket_name, port):
        return True
    raise SessionError(
        "VideoCam could not remove its recorded ADB reverse mapping. "
        "The recovery state was retained for another cleanup attempt."
    )


def _remove_legacy_forward_mapping(adb: Path, serial: str, port: int) -> bool:
    """Remove the exact forward mapping from a pre-reverse state file."""

    result = run_adb(
        adb,
        "forward",
        "--remove",
        f"tcp:{port}",
        serial=serial,
        timeout=10,
        check=False,
    )
    if getattr(result, "returncode", 1) != 0:
        raise SessionError(
            "VideoCam could not remove its recorded legacy ADB forward mapping. "
            "The recovery state was retained for another cleanup attempt."
        )
    return True


class ScrcpySession:
    """Push and run one pinned scrcpy server over one ADB USB device."""

    def __init__(
        self,
        adb: Path,
        serial: str,
        server: Path,
        *,
        config: SessionConfig | None = None,
        state_path: Path | None = None,
        connect_timeout: float = 12.0,
        verify_server: bool = True,
    ) -> None:
        self.adb = Path(adb)
        self.serial = serial
        self.server = Path(server)
        self.config = config or SessionConfig()
        self.state_path = state_path
        self.connect_timeout = connect_timeout
        self.verify_server = verify_server
        self.scid = random.SystemRandom().randrange(1, 0x7FFFFFFF)
        self.local_port: int | None = None
        self.listener: socket.socket | None = None
        self._reverse_active = False
        self.process: subprocess.Popen[bytes] | None = None
        self._process_pid: int | None = None
        self.socket: socket.socket | None = None
        self.video_encoder: str | None = None
        self._closed = False

    @property
    def socket_name(self) -> str:
        return f"{SOCKET_PREFIX}{self.scid:08x}"

    def start(self) -> socket.socket:
        if self.socket is not None:
            return self.socket
        if not self.server.is_file():
            raise SessionError(
                "The pinned scrcpy server is missing. Run Install.cmd before starting VideoCam."
            )
        if self.verify_server and self._server_hash() != SERVER_SHA256:
            raise SessionError(
                "The scrcpy server hash is not the pinned v3.3.3 release. Run Install.cmd again."
            )

        try:
            # Keep the host listener open before ADB creates the reverse
            # mapping. This removes the startup race where a forward accepts
            # a host connection before the Android localabstract socket exists.
            self.listener, self.local_port = reserve_loopback_listener()
            run_adb(
                self.adb,
                "push",
                str(self.server),
                REMOTE_SERVER_PATH,
                serial=self.serial,
                timeout=30,
            )
            self.video_encoder = discover_hardware_encoder(
                self.adb,
                self.serial,
                self.server,
            )
            run_adb(
                self.adb,
                "reverse",
                f"localabstract:{self.socket_name}",
                f"tcp:{self.local_port}",
                serial=self.serial,
                timeout=15,
            )
            self._reverse_active = True
            self.process = self._start_server_process()
            self._process_pid = self.process.pid
            self._write_state()
            self.socket = self._connect()
            return self.socket
        except AdbTransportError as exc:
            self.close()
            raise StreamDisconnected(str(exc)) from exc
        except AdbError:
            self.close()
            raise
        except (OSError, SessionError) as exc:
            self.close()
            if isinstance(exc, SessionError):
                raise
            raise SessionError(
                "The scrcpy camera session could not start. Check USB debugging and camera permission."
            ) from exc
        except EncoderDiscoveryError as exc:
            self.close()
            raise SessionError(str(exc)) from exc
        except Exception:
            self.close()
            raise

    def _server_hash(self) -> str:
        digest = hashlib.sha256()
        with self.server.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def _start_server_process(self) -> subprocess.Popen[bytes]:
        if not self.video_encoder:
            raise SessionError(
                "No verified hardware H.264 encoder is selected. "
                "VideoCam refuses to start without an explicit encoder."
            )
        command = [
            str(self.adb),
            "-P",
            str(ADB_SERVER_PORT),
            "-s",
            self.serial,
            "shell",
            f"CLASSPATH={REMOTE_SERVER_PATH}",
            "app_process",
            "/",
            "com.genymobile.scrcpy.Server",
            SERVER_VERSION,
            f"scid={self.scid:08x}",
            "log_level=info",
            "video=true",
            "audio=false",
            "control=false",
            "video_codec=h264",
            f"video_encoder={self.video_encoder}",
            "video_source=camera",
            "camera_facing=front",
            f"camera_size={self.config.width}x{self.config.height}",
            f"camera_fps={self.config.fps}",
            f"video_bit_rate={self.config.video_bit_rate}",
            "send_device_meta=false",
            "send_frame_meta=true",
            "send_codec_meta=true",
        ]
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        environment = os.environ.copy()
        environment["ADB_SERVER_PORT"] = str(ADB_SERVER_PORT)
        try:
            preflight_adb_server()
            return subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=flags,
                env=environment,
            )
        except OSError as exc:
            raise SessionError("The ADB scrcpy server process could not be started.") from exc

    def _connect(self) -> socket.socket:
        if self.process is not None and self.process.poll() is not None:
            if self._device_transport_is_lost():
                raise StreamDisconnected(
                    "The USB ADB transport was lost before the camera stream opened. "
                    "Reconnect the OnePlus Pad and keep USB debugging enabled."
                )
            raise SessionError(
                "The scrcpy server exited before the camera stream opened. "
                "Check Android 12+, camera permission, and USB debugging."
            )
        listener = self.listener
        if listener is None:
            raise SessionError("The local scrcpy reverse listener was not created.")
        deadline = time.monotonic() + self.connect_timeout
        last_error: OSError | None = None
        try:
            listener.settimeout(min(0.25, max(0.01, self.connect_timeout)))
        except OSError as exc:
            raise SessionError("The local scrcpy reverse listener could not be prepared.") from exc
        while time.monotonic() < deadline:
            if self.process is not None and self.process.poll() is not None:
                if self._device_transport_is_lost():
                    raise StreamDisconnected(
                        "The USB ADB transport was lost before the camera stream opened. "
                        "Reconnect the OnePlus Pad and keep USB debugging enabled."
                    )
                raise SessionError(
                    "The scrcpy server exited before the camera stream opened. "
                    "Check Android 12+, camera permission, and USB debugging."
                )
            try:
                stream, _address = listener.accept()
                stream.settimeout(None)
                try:
                    listener.close()
                except OSError:
                    pass
                self.listener = None
                return stream
            except socket.timeout as exc:
                last_error = exc
            except OSError as exc:
                last_error = exc
            if time.monotonic() < deadline:
                time.sleep(0.05)
        raise SessionError(
            "Timed out waiting for the scrcpy reverse video stream on 127.0.0.1."
        ) from last_error

    def _device_transport_is_lost(self) -> bool:
        """Confirm a dropped device after an early scrcpy shell exit."""

        try:
            result = run_adb(
                self.adb,
                "get-state",
                serial=self.serial,
                timeout=5,
                check=False,
            )
        except AdbTransportError:
            return True
        except AdbError:
            return False

        output = getattr(result, "stdout", b"")
        if isinstance(output, bytes):
            state = output.decode("utf-8", errors="replace").strip().casefold()
        else:
            state = str(output or "").strip().casefold()
        if state in {"offline", "unknown"}:
            return True
        if getattr(result, "returncode", 1) == 0:
            return False

        error = getattr(result, "stderr", b"")
        if isinstance(error, bytes):
            detail = error.decode("utf-8", errors="replace").casefold()
        else:
            detail = str(error or "").casefold()
        return _is_transport_loss(detail)

    def _write_state(self) -> None:
        if self.state_path is None or self.local_port is None or self.process is None:
            return
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        state = {
            "owner": "VideoCam",
            "pid": self.process.pid,
            "process_identity": get_process_identity(self.process.pid),
            "port": self.local_port,
            "mapping": "reverse",
            "mapping_active": True,
            "process_active": True,
            "reverse_socket": self.socket_name,
            "serial": self.serial,
            "adb": str(self.adb),
            "scid": f"{self.scid:08x}",
        }
        _atomic_write_state(self.state_path, state)

    def _mark_state_resource_inactive(self, resource: str) -> None:
        """Persist one successful cleanup result without erasing recovery."""

        if self.state_path is None or not self.state_path.is_file():
            return
        try:
            state = json.loads(self.state_path.read_text(encoding="utf-8"))
            if state.get("owner") != "VideoCam":
                return
            state[resource] = False
            _atomic_write_state(self.state_path, state)
        except (OSError, ValueError, TypeError):
            # The owned process/mapping is already handled. Keep the previous
            # state record so a later --stop can confirm and retry safely.
            return

    def close(self) -> CleanupReport:
        if self._closed:
            return CleanupReport(
                forward_removed=not self._reverse_active,
                process_stopped=self.process is None,
            )
        if self.socket is not None:
            try:
                self.socket.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                self.socket.close()
            except OSError:
                pass
            self.socket = None
        if self.listener is not None:
            try:
                self.listener.close()
            except OSError:
                pass
            self.listener = None

        process_stopped = True
        if self.process is not None:
            process_stopped = self._stop_process(self.process)
            if process_stopped:
                self.process = None
                self._mark_state_resource_inactive("process_active")

        reverse_removed = True
        if self._reverse_active:
            try:
                reverse_removed = _remove_recorded_reverse_mapping(
                    self.adb,
                    self.serial,
                    self.socket_name,
                    self.local_port,
                )
            except (AdbError, SessionError):
                # The tablet may already be unplugged. The local process and
                # socket are still cleaned, and the next run gets a fresh ID.
                reverse_removed = False
            if reverse_removed:
                self._reverse_active = False
                self._mark_state_resource_inactive("mapping_active")

        self._closed = process_stopped and reverse_removed and self.process is None and not self._reverse_active
        if self._closed:
            self._remove_state_if_owned(self._process_pid)
        return CleanupReport(
            forward_removed=reverse_removed,
            process_stopped=process_stopped,
        )

    @staticmethod
    def _stop_process(process: subprocess.Popen[bytes]) -> bool:
        if process.poll() is not None:
            return True
        try:
            process.terminate()
            process.wait(timeout=3)
            return True
        except (OSError, subprocess.TimeoutExpired):
            try:
                process.kill()
                process.wait(timeout=3)
                return True
            except (OSError, subprocess.TimeoutExpired):
                return False

    def _remove_state_if_owned(self, owner_pid: int | None) -> None:
        if self.state_path is None or not self.state_path.is_file():
            return
        try:
            state = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if owner_pid is not None and state.get("pid") == owner_pid:
            try:
                self.state_path.unlink()
            except OSError:
                pass


def stop_recorded_session(state_path: Path) -> bool:
    """Stop only the process and reverse mapping recorded by VideoCam."""

    if not state_path.is_file():
        return False
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError) as exc:
        raise SessionError(
            "The recorded VideoCam session state is corrupt. Preserve the file and inspect it before retrying."
        ) from exc
    if not isinstance(state, dict) or state.get("owner") != "VideoCam":
        raise SessionError(
            "The recorded session state is not a valid VideoCam state. No cleanup was attempted."
        )
    try:
        pid = int(state["pid"])
        serial_value = state["serial"]
        adb_value = state["adb"]
        if not isinstance(serial_value, str) or not serial_value:
            raise SessionError(
                "The recorded VideoCam session serial is invalid. No cleanup was attempted."
            )
        if not isinstance(adb_value, str) or not adb_value:
            raise SessionError(
                "The recorded VideoCam ADB path is invalid. No cleanup was attempted."
            )
        serial = serial_value
        adb = Path(adb_value)
        process_identity = state.get("process_identity")
        mapping = str(state["mapping"]).casefold() if "mapping" in state else "forward"
        if mapping not in {"forward", "reverse"}:
            raise SessionError(
                "The recorded VideoCam session state has an unknown mapping type. No cleanup was attempted."
            )
        mapping_active = state.get("mapping_active", True)
        process_active = state.get("process_active", True)
        if not isinstance(mapping_active, bool) or not isinstance(process_active, bool):
            raise SessionError(
                "The recorded VideoCam session state has invalid cleanup flags. No cleanup was attempted."
            )
        if mapping == "reverse":
            reverse_socket = str(state.get("reverse_socket", ""))
            port = int(state["port"]) if "port" in state else 0
            if mapping_active:
                if not re.fullmatch(rf"{re.escape(SOCKET_PREFIX)}[0-9a-fA-F]{{8}}", reverse_socket):
                    raise SessionError(
                        "The recorded VideoCam reverse socket is invalid. No cleanup was attempted."
                    )
                if not 1 <= port <= 65535:
                    raise SessionError(
                        "The recorded VideoCam reverse port is invalid. No cleanup was attempted."
                    )
            remove_mapping = (
                lambda: _remove_recorded_reverse_mapping(adb, serial, reverse_socket, port)
            )
        else:
            port = int(state["port"]) if "port" in state else 0
            if mapping_active and not 1 <= port <= 65535:
                raise SessionError(
                    "The recorded VideoCam forward port is invalid. No cleanup was attempted."
                )
            remove_mapping = lambda: _remove_legacy_forward_mapping(adb, serial, port)
    except SessionError:
        raise
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise SessionError(
            "The recorded VideoCam session state is corrupt. Preserve the file and inspect it before retrying."
        ) from exc

    errors: list[str] = []
    if mapping_active:
        if not adb.is_file():
            errors.append("The recorded ADB executable is missing; mapping cleanup was not attempted.")
        else:
            try:
                remove_mapping()
            except (AdbError, SessionError) as exc:
                errors.append(str(exc))
            else:
                mapping_active = False
                state["mapping_active"] = False
                try:
                    _atomic_write_state(state_path, state)
                except OSError:
                    errors.append(
                        "VideoCam cleaned the reverse mapping but could not persist that progress; "
                        "the state was retained for retry."
                    )

    if process_active:
        if pid <= 0 or pid == os.getpid():
            errors.append("The recorded process identity is unsafe to terminate; no process was touched.")
        else:
            identity_state = process_identity_state(pid, process_identity)
            if identity_state is ProcessIdentityState.GONE:
                process_active = False
            elif identity_state is ProcessIdentityState.MISMATCH:
                errors.append("The recorded process PID belongs to a different process; no process was touched.")
            elif identity_state is ProcessIdentityState.UNKNOWN:
                errors.append("The recorded process identity could not be verified; no process was touched.")
            else:
                try:
                    result = subprocess.run(
                        ["taskkill.exe", "/PID", str(pid), "/T", "/F"],
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=TASKKILL_TIMEOUT_SECONDS,
                        check=False,
                    )
                except (OSError, subprocess.TimeoutExpired):
                    errors.append("VideoCam could not start process cleanup; the state was retained for retry.")
                else:
                    if getattr(result, "returncode", 0) == 0:
                        process_active = False
                    else:
                        errors.append("VideoCam could not stop its recorded process; the state was retained for retry.")
    if not process_active:
        state["process_active"] = False
        try:
            _atomic_write_state(state_path, state)
        except OSError:
            errors.append(
                "VideoCam cleared the recorded process but could not persist that progress; "
                "the state was retained for retry."
            )

    if errors or mapping_active or process_active:
        detail = " ".join(errors) if errors else "One or more owned resources remain."
        raise SessionError(
            f"VideoCam could not complete session cleanup; recovery state was retained. {detail}"
        )
    try:
        state_path.unlink()
    except OSError as exc:
        raise SessionError(
            "VideoCam completed resource cleanup but could not remove its recovery state. Retry --stop."
        ) from exc
    return True
