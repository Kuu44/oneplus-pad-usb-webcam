"""Command-line entry point for the OnePlus Pad USB camera bridge."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import errno
import json
import os
import sys
from pathlib import Path
import threading
import time
from typing import Any, Callable, TextIO, Sequence

from .decoder import DecoderError, H264Decoder, frame_to_i420
from .devices import (
    AdbError,
    AdbTransportError,
    DeviceSelectionError,
    list_devices,
    resolve_adb,
    select_usb_device,
)
from .frames import LatestFrameQueue
from .protocol import ProtocolError, ScrcpyVideoParser
from .preview import PreviewPipeline
from .session import (
    ScrcpySession,
    SessionConfig,
    SessionError,
    SocketDisconnected,
    StreamDisconnected,
    stop_recorded_session,
)
from .virtualcam import VirtualCameraError, check_obs_camera, open_obs_camera, registered_driver_paths


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RUNTIME = PROJECT_ROOT / "runtime"
DEFAULT_SERVER = DEFAULT_RUNTIME / "scrcpy" / "scrcpy-server"
DEFAULT_STATE = DEFAULT_RUNTIME / "videocam-session.json"
GUI_PROTOCOL_VERSION = 1
DEVICE_NAME = "OnePlus Pad OPD2203"
CAMERA_SOURCE_NAME = "Front camera (Camera2)"
CAMERA_OUTPUT_NAME = "OBS Virtual Camera"
GUI_CONTROL_PIPE_POLL_SECONDS = 0.05
GUI_CONTROL_MAX_LINE_BYTES = 64 * 1024
GUI_CONTROL_READ_CHUNK_BYTES = 4096


class _GuiControlPipeClosed(Exception):
    """Raised when the GUI controller closes its input pipe."""


class _GuiControlPipeFailure(Exception):
    """Raised when a control-pipe operation fails unexpectedly."""


@dataclass
class ReaderState:
    info: Any = None
    error: BaseException | None = None
    done: bool = False
    frames: int = 0


class SessionCancelled(SessionError):
    """Raised when the GUI asks an active session to stop cooperatively."""


class GuiEventEmitter:
    """Serialize GUI protocol events so concurrent workers cannot interleave lines."""

    def __init__(self, stream: TextIO | None = None) -> None:
        self.stream = stream or sys.stdout
        self._lock = threading.Lock()
        self._failed = False

    def emit(self, event: str, **payload: Any) -> bool:
        """Best-effort emit; disable the channel after a closed output pipe."""

        message = {"version": GUI_PROTOCOL_VERSION, "event": event, **payload}
        line = json.dumps(message, ensure_ascii=False, separators=(",", ":"))
        with self._lock:
            if self._failed:
                return False
            try:
                self.stream.write(line + "\n")
                self.stream.flush()
            except (BrokenPipeError, OSError, ValueError):
                # The desktop controller may close stdout while the camera
                # session is still unwinding. Keep finalization independent
                # from the best-effort event channel and do not retry writes.
                self._failed = True
                return False
        return True


def _device_payload(connected: bool) -> dict[str, Any]:
    return {
        "connected": bool(connected),
        "name": DEVICE_NAME if connected else None,
        "transport": "USB",
    }


def _camera_payload() -> dict[str, str]:
    return {"source": CAMERA_SOURCE_NAME, "output": CAMERA_OUTPUT_NAME}


def _stream_payload(info: Any, *, fps: int | None = None) -> dict[str, Any]:
    return {
        "width": int(info.width),
        "height": int(info.height),
        "fps": int(fps) if fps is not None else None,
        "codec": str(info.codec),
        "pixel_format": "I420",
    }


def _safe_error(exc: BaseException) -> tuple[str, str]:
    """Return a stable, serial-free error code and message for UI consumers."""

    if isinstance(exc, AdbTransportError):
        return "usb_transport_lost", "The USB ADB transport was lost. Reconnect the OnePlus Pad."
    if isinstance(exc, DeviceSelectionError):
        detail = str(exc).casefold()
        if detail.startswith("no authorized physical usb"):
            message = (
                "No authorized physical USB ADB device found. Connect the OnePlus Pad, "
                "enable USB debugging, and close other ADB clients that own its USB transport."
            )
        elif detail.startswith("the usb adb device is unauthorized"):
            message = "The USB ADB device is unauthorized. Unlock the tablet and accept the USB debugging prompt."
        elif detail.startswith("the usb adb device is offline"):
            message = "The USB ADB device is offline. Reconnect the cable and restart USB debugging."
        elif detail.startswith("tcp/ip adb"):
            message = "TCP/IP ADB is not allowed. Connect the OnePlus Pad over a physical USB cable."
        elif detail.startswith("multiple authorized"):
            message = "Multiple authorized physical USB ADB devices found. Disconnect all but the OnePlus Pad."
        else:
            message = "The connected USB device does not meet the OnePlus Pad OPD2203 policy."
        return "device_not_ready", message
    if isinstance(exc, AdbError):
        return "adb_unavailable", "ADB could not complete a safe operation. Check USB debugging and the ADB server."
    if isinstance(exc, VirtualCameraError):
        return "virtual_camera_unavailable", "OBS Virtual Camera is not available or could not be opened."
    if isinstance(exc, DecoderError):
        return "decoder_error", "The H.264 frame decoder could not decode the camera stream."
    if isinstance(exc, ProtocolError):
        return "stream_protocol_error", "The camera stream returned invalid video data."
    if isinstance(exc, SessionCancelled):
        return "stopped", "VideoCam stopped by request."
    if isinstance(exc, SessionError):
        return "session_error", "The camera session could not start or stop safely."
    if isinstance(exc, ValueError):
        return "invalid_configuration", "The requested video settings are invalid."
    return "internal_error", "VideoCam encountered an unexpected internal error."


def _raise_reader_error(session: ScrcpySession, error: BaseException) -> None:
    """Promote a socket failure only after the selected ADB transport is checked."""

    if isinstance(error, SocketDisconnected):
        if session._device_transport_is_lost():
            raise StreamDisconnected(
                "The USB camera stream disconnected and ADB confirmed the OnePlus Pad transport was lost. "
                "Reconnect the tablet and keep USB debugging enabled."
            ) from error
        raise SessionError(
            "The USB camera stream ended while the OnePlus Pad remained connected. "
            "Check camera permission, Android camera policy, and the scrcpy server."
        ) from error
    raise error


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Stream the OnePlus Pad front camera to OBS Virtual Camera over USB ADB."
    )
    parser.add_argument("--width", type=int, default=1920, help="Camera width (default: 1920)")
    parser.add_argument("--height", type=int, default=1080, help="Camera height (default: 1080)")
    parser.add_argument("--fps", type=int, default=30, help="Camera frame rate (default: 30)")
    parser.add_argument("--adb", help="Path to adb.exe (vendored runtime is preferred)")
    parser.add_argument("--server", help="Path to the pinned scrcpy-server file")
    parser.add_argument("--bitrate", type=int, default=8_000_000, help="H.264 bitrate in bits/s")
    parser.add_argument(
        "--wait-seconds",
        type=float,
        default=0,
        help="Maximum device-wait time; 0 waits indefinitely (default)",
    )
    parser.add_argument(
        "--no-reconnect",
        action="store_true",
        help="Exit after the first stream disconnect instead of waiting for USB reconnection",
    )
    parser.add_argument("--probe", action="store_true", help="Decode one real frame without opening OBS Virtual Camera")
    parser.add_argument(
        "--check-virtualcam",
        action="store_true",
        help="Check OBS Virtual Camera registration without starting OBS",
    )
    parser.add_argument("--stop", action="store_true", help="Stop this tool's recorded session and reverse mapping")
    parser.add_argument(
        "--status-json",
        action="store_true",
        help="Print one machine-readable device and session status line, then exit",
    )
    parser.add_argument(
        "--gui-json",
        action="store_true",
        help="Run the camera session with a JSONL event and cooperative-stop protocol",
    )
    parser.add_argument(
        "--no-preview",
        action="store_true",
        help="Disable the desktop-app live preview (GUI mode only)",
    )
    return parser


def validate_args(args: argparse.Namespace) -> None:
    if args.width <= 0 or args.height <= 0 or args.width % 2 or args.height % 2:
        raise ValueError("Width and height must be positive even numbers")
    if args.fps <= 0 or args.fps > 120:
        raise ValueError("FPS must be between 1 and 120")
    if args.bitrate <= 0:
        raise ValueError("Bitrate must be positive")
    if args.wait_seconds < 0:
        raise ValueError("--wait-seconds cannot be negative")


def wait_for_usb_device(
    adb: Path,
    *,
    wait_seconds: float,
    reconnect: bool = True,
    announce: bool = True,
    stop_event: threading.Event | None = None,
) -> Any:
    deadline = None if wait_seconds == 0 else time.monotonic() + wait_seconds
    announced = False
    while True:
        if stop_event is not None and stop_event.is_set():
            return None
        try:
            devices = list_devices(adb)
        except AdbTransportError:
            if not reconnect:
                raise
            devices = []
        try:
            return select_usb_device(devices)
        except DeviceSelectionError as exc:
            # Zero devices is the expected initial state for a double-clicked
            # tool. A reported offline device is transient only while
            # reconnect is enabled. Other policy errors are actionable and
            # must fail now.
            message = str(exc)
            retryable = message.startswith("No authorized physical USB") or (
                reconnect and message.startswith("The USB ADB device is offline.")
            )
            if not retryable:
                raise
            if not announced and announce:
                print("Waiting for one authorized physical USB ADB device...", flush=True)
                announced = True
            if stop_event is not None and stop_event.wait(
                max(0.0, min(1.0, (deadline - time.monotonic()) if deadline is not None else 1.0))
            ):
                return None
            if deadline is not None and time.monotonic() >= deadline:
                raise DeviceSelectionError(str(exc))
            if stop_event is None:
                time.sleep(1)


def _decode_reader(
    sock,
    queue: LatestFrameQueue[Any],
    state: ReaderState,
    stop: threading.Event,
    expected: SessionConfig,
    preview_submit: Callable[[Any], bool] | None = None,
) -> None:
    parser = ScrcpyVideoParser()
    decoder: H264Decoder | None = None
    received_data = False
    try:
        while not stop.is_set():
            chunk = sock.recv(64 * 1024)
            if not chunk:
                if stop.is_set():
                    # Probe/teardown closes the socket deliberately. Do not
                    # turn that expected EOF into a reconnect request.
                    break
                if state.info is not None:
                    state.error = SocketDisconnected(
                        "The USB camera stream ended. Check the cable and tablet."
                    )
                    break
                if not received_data:
                    state.error = SocketDisconnected(
                        "The USB camera stream ended before the video header. "
                        "Check the cable and tablet."
                    )
                    break
                parser.finish()
                break
            received_data = True
            encoded_packets = parser.feed(chunk)
            if state.info is None and parser.info is not None:
                state.info = parser.info
                if (parser.info.width, parser.info.height) != (expected.width, expected.height):
                    raise ProtocolError(
                        "Camera returned an unexpected size: "
                        f"{parser.info.width}x{parser.info.height}; requested "
                        f"{expected.width}x{expected.height}"
                    )
                decoder = H264Decoder(parser.info)
            for encoded in encoded_packets:
                if decoder is None:
                    raise ProtocolError("Missing scrcpy video header")
                for frame in decoder.decode(encoded):
                    if preview_submit is not None:
                        # This branch only hands off an already-decoded frame.
                        # It never waits for preview conversion or changes the
                        # camera queue's dropped-frame accounting.
                        preview_submit(frame)
                    queue.put(frame_to_i420(frame, width=parser.info.width, height=parser.info.height))
                    state.frames += 1
        if decoder is not None:
            for frame in decoder.flush():
                if preview_submit is not None:
                    preview_submit(frame)
                queue.put(frame_to_i420(frame, width=expected.width, height=expected.height))
                state.frames += 1
    except OSError as exc:
        if not stop.is_set():
            state.error = SocketDisconnected(
                "The USB camera stream disconnected. Check the cable and tablet."
            )
    except (ProtocolError, DecoderError) as exc:
        if not stop.is_set():
            state.error = exc
    except BaseException as exc:  # preserve unexpected worker failures for the main thread
        state.error = exc
    finally:
        state.done = True


def run_session(
    session: ScrcpySession,
    *,
    config: SessionConfig,
    probe: bool,
    event_sink: Callable[[dict[str, Any]], None] | None = None,
    cancel_event: threading.Event | None = None,
    preview_enabled: bool = False,
) -> tuple[int, int, Any]:
    """Run one session. Return (decoded, dropped, stream-info)."""

    sock = session.start()
    queue: LatestFrameQueue[Any] = LatestFrameQueue()
    preview_pipeline = (
        PreviewPipeline.create(event_sink=event_sink)
        if preview_enabled and not probe
        else None
    )
    state = ReaderState()
    stop = threading.Event()
    reader = threading.Thread(
        target=_decode_reader,
        args=(
            sock,
            queue,
            state,
            stop,
            config,
            preview_pipeline.submit if preview_pipeline is not None else None,
        ),
        name="videocam-decoder",
        daemon=True,
    )
    reader.start()
    cancel_monitor: threading.Thread | None = None

    if cancel_event is not None:
        def stop_reader_on_cancel() -> None:
            cancel_event.wait()
            if not cancel_event.is_set():
                return
            stop.set()
            try:
                sock.shutdown(2)
            except (AttributeError, OSError):
                pass
            try:
                sock.close()
            except (AttributeError, OSError):
                pass

        cancel_monitor = threading.Thread(
            target=stop_reader_on_cancel,
            name="videocam-cancel-monitor",
            daemon=True,
        )
        cancel_monitor.start()
    camera = None
    last_stats = time.monotonic()
    try:
        # Wait for the codec/size header before opening the backend. Probe mode
        # intentionally stops before any virtual-camera constructor is called.
        deadline = time.monotonic() + 15
        while state.info is None and state.error is None and not state.done:
            if cancel_event is not None and cancel_event.is_set():
                raise SessionCancelled()
            if time.monotonic() >= deadline:
                raise SessionError("Timed out waiting for the scrcpy video header")
            time.sleep(0.01)
        if state.error is not None:
            _raise_reader_error(session, state.error)
        if state.info is None:
            if cancel_event is not None and cancel_event.is_set():
                raise SessionCancelled()
            raise ProtocolError("Stream ended before a scrcpy video frame arrived")
        if not probe:
            camera = open_obs_camera(width=state.info.width, height=state.info.height, fps=config.fps)
        if event_sink is not None and not probe:
            event_sink({"event": "state", "state": "streaming", "stream": _stream_payload(state.info, fps=config.fps)})

        first_frame = False
        while True:
            if cancel_event is not None and cancel_event.is_set():
                raise SessionCancelled()
            frame = queue.get(timeout=0.2)
            if frame is None:
                if state.error is not None:
                    _raise_reader_error(session, state.error)
                if state.done:
                    break
                continue
            if probe:
                first_frame = True
                print(
                    f"Probe decoded frame 1: {state.info.width}x{state.info.height} "
                    f"{state.info.codec} -> I420",
                    flush=True,
                )
                stop.set()
                break
            assert camera is not None
            camera.send(frame)
            if event_sink is not None and time.monotonic() - last_stats >= 1.0:
                event_sink(
                    {
                        "event": "stats",
                        "decoded": int(state.frames),
                        "dropped": int(queue.dropped),
                    }
                )
                last_stats = time.monotonic()

        if state.error is not None and not first_frame:
            _raise_reader_error(session, state.error)
        if cancel_event is not None and cancel_event.is_set():
            raise SessionCancelled()
        return state.frames, queue.dropped, state.info
    finally:
        stop.set()
        queue.close()
        if camera is not None:
            try:
                camera.close()
            except Exception:
                pass
        try:
            sock.shutdown(2)
        except (AttributeError, OSError):
            pass
        try:
            sock.close()
        except (AttributeError, OSError):
            pass
        reader.join(timeout=3)
        if preview_pipeline is not None:
            preview_pipeline.close(timeout=3)


def _cleanup_failure(cleanup_error: BaseException | None = None) -> SessionError:
    message = (
        "VideoCam could not complete session cleanup. The recovery state was retained. "
        "Run Stop-VideoCam.cmd and retry cleanup before starting VideoCam again."
    )
    if cleanup_error is not None:
        message += f" Cleanup raised {type(cleanup_error).__name__}: {cleanup_error}"
    return SessionError(message)


def _preserve_operational_error(
    operational_error: BaseException,
    cleanup_error: BaseException | None = None,
) -> BaseException:
    """Keep the terminal operation error while surfacing failed cleanup."""

    operational_error.add_note(str(_cleanup_failure(cleanup_error)))
    return operational_error


def _ensure_no_retained_state() -> None:
    if DEFAULT_STATE.exists():
        raise SessionError(
            "A retained VideoCam session state exists. Run Stop-VideoCam.cmd before starting "
            "VideoCam again; no device or session action was attempted."
        )


def _read_recovery_snapshot(path: Path) -> dict[str, Any]:
    """Read only safe cleanup flags from the recovery file.

    The file also contains a serial for scoped cleanup. This function never
    returns that value to a caller that can publish a UI status event.
    """

    if not path.is_file():
        return {
            "exists": False,
            "active": False,
            "cleanup_pending": False,
        }
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, TypeError, ValueError) as exc:
        raise SessionError(
            "The recorded VideoCam session state is corrupt. Preserve the file and inspect it before retrying."
        ) from exc
    if not isinstance(state, dict) or state.get("owner") != "VideoCam":
        raise SessionError(
            "The recorded session state is not a valid VideoCam state. No cleanup was attempted."
        )
    mapping_active = state.get("mapping_active", True)
    process_active = state.get("process_active", True)
    if not isinstance(mapping_active, bool) or not isinstance(process_active, bool):
        raise SessionError(
            "The recorded VideoCam session state has invalid cleanup flags. No cleanup was attempted."
        )
    return {
        "exists": True,
        "active": mapping_active or process_active,
        "cleanup_pending": True,
    }


def _status_payload(args: argparse.Namespace) -> dict[str, Any]:
    """Build the stable, serial-free status schema used by the Windows app."""

    recovery = _read_recovery_snapshot(DEFAULT_STATE)
    session = {
        "active": bool(recovery["active"]),
        "cleanup_pending": bool(recovery["cleanup_pending"]),
    }
    base: dict[str, Any] = {
        "version": GUI_PROTOCOL_VERSION,
        "status": "disconnected",
        "device": _device_payload(False),
        "camera": _camera_payload(),
        "session": session,
    }

    try:
        adb = resolve_adb(args.adb, runtime_root=DEFAULT_RUNTIME)
        selected = select_usb_device(list_devices(adb))
    except DeviceSelectionError as exc:
        detail = str(exc)
        normal_disconnect = detail.startswith(
            (
                "No authorized physical USB",
                "The USB ADB device is unauthorized",
                "The USB ADB device is offline",
            )
        )
        if normal_disconnect:
            base["status"] = "cleanup_pending" if recovery["exists"] else "disconnected"
            if recovery["exists"]:
                code, message = _safe_error(exc)
                base["error"] = {"code": code, "message": message}
            return base
        base["status"] = "error"
        code, message = _safe_error(exc)
        base["error"] = {"code": code, "message": message}
        return base
    except BaseException as exc:
        code, message = _safe_error(exc)
        base["status"] = "error"
        base["error"] = {"code": code, "message": message}
        return base

    base["device"] = _device_payload(True)
    base["status"] = "cleanup_pending" if recovery["exists"] else "ready"
    return base


def run_status_json(args: argparse.Namespace) -> int:
    """Print exactly one JSON status line, including when status probing fails."""

    try:
        payload = _status_payload(args)
    except BaseException as exc:
        code, message = _safe_error(exc)
        payload = {
            "version": GUI_PROTOCOL_VERSION,
            "status": "error",
            "device": _device_payload(False),
            "camera": _camera_payload(),
            "session": {"active": False, "cleanup_pending": DEFAULT_STATE.exists()},
            "error": {"code": code, "message": message},
        }
    print(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), flush=True)
    return 0 if payload["status"] != "error" else 1


def _emit_malformed_gui_command(emitter: GuiEventEmitter, *, shape_error: bool = False) -> None:
    """Publish one safe command error without echoing controller input."""

    emitter.emit(
        "error",
        code="malformed_command",
        message=(
            "Only the version-1 stop command is accepted."
            if shape_error
            else "The control command was not valid JSON. Send a JSON object with version 1 and command stop."
        ),
    )


def _process_gui_command_line(
    stop_event: threading.Event,
    emitter: GuiEventEmitter,
    line: str | bytes,
) -> bool:
    """Validate one complete command line shared by text and pipe readers."""

    if isinstance(line, bytes):
        try:
            line = line.decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            _emit_malformed_gui_command(emitter)
            return False
    try:
        command = json.loads(line)
    except (TypeError, ValueError, json.JSONDecodeError):
        _emit_malformed_gui_command(emitter)
        return False
    if (
        not isinstance(command, dict)
        or not isinstance(command.get("version"), int)
        or isinstance(command.get("version"), bool)
        or command.get("version") != GUI_PROTOCOL_VERSION
        or command.get("command") != "stop"
    ):
        _emit_malformed_gui_command(emitter, shape_error=True)
        return False
    stop_event.set()
    return True


def _get_windows_pipe_info(stream: TextIO) -> tuple[int, int] | None:
    """Return ``(fd, handle)`` when *stream* is a Windows named/anonymous pipe."""

    if os.name != "nt":
        return None
    try:
        import ctypes
        import msvcrt

        fd = int(stream.fileno())
        handle = int(msvcrt.get_osfhandle(fd))
        if handle == -1:
            return None
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetFileType.argtypes = [ctypes.c_void_p]
        kernel32.GetFileType.restype = ctypes.c_uint32
        file_type = int(kernel32.GetFileType(ctypes.c_void_p(handle)))
        if file_type == 0x00000003:  # FILE_TYPE_PIPE
            return fd, handle
    except (AttributeError, ImportError, OSError, OverflowError, TypeError, ValueError):
        # Console/character streams and test doubles do not expose a usable
        # Windows handle. They use the ordinary text iterator below.
        return None
    return None


def _is_closed_windows_pipe_error(error: int | None) -> bool:
    return error in {
        6,    # ERROR_INVALID_HANDLE
        109,  # ERROR_BROKEN_PIPE
        232,  # ERROR_NO_DATA
        233,  # ERROR_PIPE_NOT_CONNECTED
        995,  # ERROR_OPERATION_ABORTED (controller/process teardown)
        errno.EBADF,
        errno.EINVAL,
    }


def _peek_windows_pipe(handle: int) -> int:
    """Return bytes currently available without blocking on a Windows pipe."""

    import ctypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.PeekNamedPipe.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_uint32),
        ctypes.POINTER(ctypes.c_uint32),
        ctypes.POINTER(ctypes.c_uint32),
    ]
    kernel32.PeekNamedPipe.restype = ctypes.c_int
    available = ctypes.c_uint32(0)
    if not kernel32.PeekNamedPipe(
        ctypes.c_void_p(handle),
        None,
        0,
        None,
        ctypes.byref(available),
        None,
    ):
        error = ctypes.get_last_error()
        if _is_closed_windows_pipe_error(error):
            raise _GuiControlPipeClosed() from None
        raise _GuiControlPipeFailure() from None
    return int(available.value)


def _emit_control_pipe_failure(emitter: GuiEventEmitter) -> None:
    emitter.emit(
        "error",
        code="control_pipe",
        message="The desktop controller pipe failed. VideoCam is stopping safely.",
    )


def _read_gui_pipe(
    stop_event: threading.Event,
    emitter: GuiEventEmitter,
    stream: TextIO,
    *,
    fd: int,
    handle: int,
) -> None:
    """Poll redirected stdin without ever blocking the camera thread on readline."""

    buffer = bytearray()
    try:
        while not stop_event.is_set():
            try:
                available = _peek_windows_pipe(handle)
            except _GuiControlPipeClosed:
                return
            except _GuiControlPipeFailure:
                _emit_control_pipe_failure(emitter)
                return

            if available <= 0:
                stop_event.wait(GUI_CONTROL_PIPE_POLL_SECONDS)
                continue

            try:
                chunk = os.read(fd, min(available, GUI_CONTROL_READ_CHUNK_BYTES))
            except OSError as exc:
                error = getattr(exc, "winerror", None)
                if error is None:
                    error = getattr(exc, "errno", None)
                if _is_closed_windows_pipe_error(error):
                    return
                _emit_control_pipe_failure(emitter)
                return
            if not chunk:
                return
            buffer.extend(chunk)

            while True:
                try:
                    newline = buffer.index(0x0A)
                except ValueError:
                    break
                line = bytes(buffer[:newline])
                del buffer[: newline + 1]
                if line.endswith(b"\r"):
                    line = line[:-1]
                if len(line) > GUI_CONTROL_MAX_LINE_BYTES:
                    _emit_malformed_gui_command(emitter)
                    continue
                if _process_gui_command_line(stop_event, emitter, line):
                    return

            if len(buffer) > GUI_CONTROL_MAX_LINE_BYTES:
                _emit_malformed_gui_command(emitter)
                buffer.clear()
    finally:
        # A controller-owned stdin pipe closing means the GUI can no longer
        # issue a stop command. Cancel the session to avoid orphaning ADB and
        # the virtual camera when the controller crashes or exits.
        stop_event.set()


def _read_gui_commands(
    stop_event: threading.Event,
    emitter: GuiEventEmitter,
    stream: TextIO,
) -> None:
    """Read only the versioned stop command from GUI text or pipe stdin."""

    pipe_info = _get_windows_pipe_info(stream)
    if pipe_info is not None:
        _read_gui_pipe(
            stop_event,
            emitter,
            stream,
            fd=pipe_info[0],
            handle=pipe_info[1],
        )
        return

    try:
        for line in stream:
            if stop_event.is_set():
                return
            if _process_gui_command_line(stop_event, emitter, line):
                return
    finally:
        # EOF on a controller-owned text stream has the same safety meaning
        # as a closed redirected pipe.
        stop_event.set()


def _gui_cleanup_payload(
    report: Any | None,
    *,
    session_started: bool = False,
) -> dict[str, Any]:
    if report is None:
        return {
            "mapping_removed": not session_started,
            "process_stopped": not session_started,
            "pending": bool(session_started),
        }
    mapping_removed = bool(getattr(report, "forward_removed", False))
    process_stopped = bool(getattr(report, "process_stopped", False))
    return {
        "mapping_removed": mapping_removed,
        "process_stopped": process_stopped,
        "pending": not (mapping_removed and process_stopped),
    }


def run_gui(args: argparse.Namespace) -> int:
    """Run one no-reconnect session behind the JSONL desktop-app protocol."""

    emitter = GuiEventEmitter()
    stop_event = threading.Event()
    command_reader = threading.Thread(
        target=_read_gui_commands,
        args=(stop_event, emitter, sys.stdin),
        name="videocam-gui-control",
        daemon=True,
    )
    emitter.emit(
        "state",
        state="connecting",
        device=_device_payload(False),
        camera=_camera_payload(),
        session={"active": False, "cleanup_pending": DEFAULT_STATE.exists()},
    )
    command_reader.start()

    session: ScrcpySession | None = None
    report: Any | None = None
    result: tuple[int, int, Any] | None = None
    operational_error: BaseException | None = None
    try:
        validate_args(args)
        if args.probe or args.check_virtualcam or args.stop:
            raise ValueError("--gui-json accepts video settings and the version-1 stop command only")
        _ensure_no_retained_state()
        adb = resolve_adb(args.adb, runtime_root=DEFAULT_RUNTIME)
        server = Path(args.server).resolve() if args.server else DEFAULT_SERVER
        config = SessionConfig(
            width=args.width,
            height=args.height,
            fps=args.fps,
            video_bit_rate=args.bitrate,
        )
        device = wait_for_usb_device(
            adb,
            wait_seconds=args.wait_seconds,
            reconnect=False,
            announce=False,
            stop_event=stop_event,
        )
        if device is None or stop_event.is_set():
            return 0
        emitter.emit(
            "state",
            state="connected",
            device=_device_payload(True),
            camera=_camera_payload(),
            session={"active": False, "cleanup_pending": False},
        )
        _ensure_no_retained_state()
        session = ScrcpySession(
            adb,
            device.serial,
            server,
            config=config,
            state_path=DEFAULT_STATE,
        )

        emitter.emit(
            "state",
            state="starting_stream",
            device=_device_payload(True),
            camera=_camera_payload(),
            session={"active": True, "cleanup_pending": True},
        )

        def publish_session_event(event: dict[str, Any]) -> None:
            event_name = event.get("event")
            if event_name == "state":
                payload = {
                    "state": event.get("state"),
                    "device": _device_payload(True),
                    "camera": _camera_payload(),
                    "session": {"active": True, "cleanup_pending": True},
                }
                if event.get("stream") is not None:
                    payload["stream"] = event["stream"]
                emitter.emit("state", **payload)
            elif event_name == "stats":
                emitter.emit(
                    "stats",
                    decoded=int(event.get("decoded", 0)),
                    dropped=int(event.get("dropped", 0)),
                )
            elif event_name == "preview_ready":
                preview = event.get("preview")
                if isinstance(preview, dict):
                    emitter.emit("preview_ready", preview=preview)
            elif event_name == "preview_unavailable":
                emitter.emit(
                    "preview_unavailable",
                    code="preview_unavailable",
                    message="Live preview is unavailable. The USB camera output remains active.",
                )

        if stop_event.is_set():
            raise SessionCancelled()
        try:
            result = run_session(
                session,
                config=config,
                probe=False,
                event_sink=publish_session_event,
                cancel_event=stop_event,
                preview_enabled=not args.no_preview,
            )
        except SessionCancelled:
            pass
        except BaseException as exc:
            operational_error = exc
    except BaseException as exc:
        if not isinstance(exc, SessionCancelled):
            operational_error = exc
    finally:
        emitter.emit("state", state="stopping")
        if session is not None:
            try:
                report = session.close()
            except BaseException as exc:
                if operational_error is None:
                    operational_error = exc
        cleanup = _gui_cleanup_payload(
            report,
            session_started=session is not None or DEFAULT_STATE.exists(),
        )
        if operational_error is not None:
            code, message = _safe_error(operational_error)
            emitter.emit("error", code=code, message=message)
        decoded = int(result[0]) if result is not None else 0
        dropped = int(result[1]) if result is not None else 0
        emitter.emit(
            "stopped",
            decoded=decoded,
            dropped=dropped,
            cleanup=cleanup,
            session={
                "active": bool(cleanup["pending"]),
                "cleanup_pending": bool(cleanup["pending"]),
            },
        )
    if operational_error is not None or cleanup["pending"]:
        return 1
    return 0


def run(args: argparse.Namespace) -> int:
    if getattr(args, "status_json", False):
        return run_status_json(args)
    if getattr(args, "gui_json", False):
        return run_gui(args)
    validate_args(args)
    if args.stop:
        found = stop_recorded_session(DEFAULT_STATE)
        print("Stopped the VideoCam session." if found else "No active VideoCam session was recorded.")
        return 0
    if args.check_virtualcam:
        status = check_obs_camera()
        print(status.detail)
        paths = registered_driver_paths()
        if not status.available and paths:
            print("OBS virtual-camera module file found, but registration is not confirmed.")
            print("No elevation or driver registration was attempted by VideoCam.")
        return 0 if status.available else 1

    _ensure_no_retained_state()
    adb = resolve_adb(args.adb, runtime_root=DEFAULT_RUNTIME)
    server = Path(args.server).resolve() if args.server else DEFAULT_SERVER
    config = SessionConfig(
        width=args.width,
        height=args.height,
        fps=args.fps,
        video_bit_rate=args.bitrate,
    )
    reconnect = not args.no_reconnect and not args.probe
    while True:
        _ensure_no_retained_state()
        device = wait_for_usb_device(
            adb,
            wait_seconds=args.wait_seconds,
            reconnect=reconnect,
        )
        _ensure_no_retained_state()
        session = ScrcpySession(
            adb,
            device.serial,
            server,
            config=config,
            state_path=DEFAULT_STATE,
        )
        result: tuple[int, int, Any] | None = None
        operational_error: BaseException | None = None
        interrupted = False
        try:
            result = run_session(session, config=config, probe=args.probe)
        except KeyboardInterrupt:
            interrupted = True
        except BaseException as exc:
            operational_error = exc

        try:
            cleanup = session.close()
        except BaseException as cleanup_error:
            if operational_error is not None:
                raise _preserve_operational_error(operational_error, cleanup_error) from cleanup_error
            raise _cleanup_failure(cleanup_error) from cleanup_error

        cleanup_complete = bool(
            getattr(cleanup, "forward_removed", False)
            and getattr(cleanup, "process_stopped", False)
        )
        if not cleanup_complete:
            if operational_error is not None:
                raise _preserve_operational_error(operational_error)
            raise _cleanup_failure()

        if interrupted:
            print("Stopping VideoCam...", flush=True)
            return 0
        if operational_error is not None:
            if not reconnect or not isinstance(operational_error, StreamDisconnected):
                raise operational_error
            print(f"{operational_error} Waiting for USB reconnection...", flush=True)
            time.sleep(1)
            continue

        assert result is not None
        decoded, dropped, info = result
        print(
            f"VideoCam stopped: decoded={decoded}, dropped={dropped}, "
            f"stream={info.width}x{info.height} {info.codec}",
            flush=True,
        )
        return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return run(args)
    except KeyboardInterrupt:
        print("Stopping VideoCam...", flush=True)
        return 0
    except (AdbError, DeviceSelectionError, SessionError, ProtocolError, DecoderError, VirtualCameraError, ValueError) as exc:
        detail = str(exc)
        notes = getattr(exc, "__notes__", ())
        if notes:
            detail += " " + " ".join(str(note) for note in notes)
        print(f"VideoCam error: {detail}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
