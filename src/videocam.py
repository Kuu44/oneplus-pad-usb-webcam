"""Command-line entry point for the OnePlus Pad USB camera bridge."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import sys
from pathlib import Path
import threading
import time
from typing import Any, Sequence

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


@dataclass
class ReaderState:
    info: Any = None
    error: BaseException | None = None
    done: bool = False
    frames: int = 0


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


def wait_for_usb_device(adb: Path, *, wait_seconds: float, reconnect: bool = True) -> Any:
    deadline = None if wait_seconds == 0 else time.monotonic() + wait_seconds
    announced = False
    while True:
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
            if not announced:
                print("Waiting for one authorized physical USB ADB device...", flush=True)
                announced = True
            if deadline is not None and time.monotonic() >= deadline:
                raise DeviceSelectionError(str(exc))
            time.sleep(1)


def _decode_reader(sock, queue: LatestFrameQueue[Any], state: ReaderState, stop: threading.Event, expected: SessionConfig) -> None:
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
                    queue.put(frame_to_i420(frame, width=parser.info.width, height=parser.info.height))
                    state.frames += 1
        if decoder is not None:
            for frame in decoder.flush():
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
) -> tuple[int, int, Any]:
    """Run one session. Return (decoded, dropped, stream-info)."""

    sock = session.start()
    queue: LatestFrameQueue[Any] = LatestFrameQueue()
    state = ReaderState()
    stop = threading.Event()
    reader = threading.Thread(
        target=_decode_reader,
        args=(sock, queue, state, stop, config),
        name="videocam-decoder",
        daemon=True,
    )
    reader.start()
    camera = None
    try:
        # Wait for the codec/size header before opening the backend. Probe mode
        # intentionally stops before any virtual-camera constructor is called.
        deadline = time.monotonic() + 15
        while state.info is None and state.error is None and not state.done:
            if time.monotonic() >= deadline:
                raise SessionError("Timed out waiting for the scrcpy video header")
            time.sleep(0.01)
        if state.error is not None:
            _raise_reader_error(session, state.error)
        if state.info is None:
            raise ProtocolError("Stream ended before a scrcpy video frame arrived")
        if not probe:
            camera = open_obs_camera(width=state.info.width, height=state.info.height, fps=config.fps)

        first_frame = False
        while True:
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

        if state.error is not None and not first_frame:
            _raise_reader_error(session, state.error)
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
        except OSError:
            pass
        try:
            sock.close()
        except OSError:
            pass
        reader.join(timeout=3)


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


def run(args: argparse.Namespace) -> int:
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
