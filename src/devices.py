"""ADB discovery and the USB-only device policy."""

from __future__ import annotations

from dataclasses import dataclass, replace
import errno
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
from typing import Any, Callable, Sequence


# Keep a final relative fallback for callers that place ``adb.exe`` beside the
# project.  The installed scrcpy copy and explicit environment paths are
# preferred before this value.
FALLBACK_ADB = Path("adb.exe")
ADB_SERVER_HOST = "127.0.0.1"
ADB_SERVER_PORT = 5037
ADB_PROTOCOL_VERSION = 41
HOST_PORT = re.compile(r"^(?:[^:]+|\[[0-9A-Fa-f:]+\]):\d+$")
DEVICE_NOT_FOUND = re.compile(
    r"\bdevice\s+(?:'[^']*'|\"[^\"]*\"|\S+)\s+not\s+found\b"
)
ADB_DEVICE_NOT_FOUND = re.compile(
    r"\bcould\s+not\s+find\s+any\s+adb\s+device\b"
    r"|\bcould\s+not\s+find\s+adb\s+device\s+(?:'[^']*'|\"[^\"]*\"|[^:\s]+)\s*:"
)


class AdbError(RuntimeError):
    """Raised when a scoped ADB operation fails."""


class AdbTransportError(AdbError):
    """Raised when a scoped ADB operation loses the device transport."""


class DeviceSelectionError(RuntimeError):
    """Raised when the USB-only device policy cannot select one device."""


def _adb_server_error(detail: str) -> AdbError:
    return AdbError(
        f"VideoCam could not verify the ADB server on {ADB_SERVER_HOST}:{ADB_SERVER_PORT}: {detail} "
        "VideoCam did not stop or replace it. Close the owning Android tool or ADB daemon, then retry."
    )


def _recv_exact(connection: Any, size: int) -> bytes:
    data = bytearray()
    while len(data) < size:
        chunk = connection.recv(size - len(data))
        if not chunk:
            raise ValueError("ADB smart-socket response ended early")
        data.extend(chunk)
    return bytes(data)


def preflight_adb_server(
    *,
    timeout: float = 1.0,
    socket_factory: Callable[..., Any] | None = None,
) -> int | None:
    """Check the local ADB server protocol without invoking adb.exe.

    ``None`` means no listener accepted the connection, so the bundled client
    may start its own server. A connected server must return the pinned smart
    socket protocol version; incompatible or malformed responses fail closed.
    """

    factory = socket_factory or socket.create_connection
    try:
        connection = factory((ADB_SERVER_HOST, ADB_SERVER_PORT), timeout=timeout)
    except ConnectionRefusedError:
        return None
    except OSError as exc:
        if exc.errno in {errno.ECONNREFUSED, 10061}:
            return None
        raise _adb_server_error("the listener could not be checked safely") from exc

    try:
        try:
            connection.settimeout(timeout)
        except AttributeError:
            pass
        request = b"host:version"
        connection.sendall(f"{len(request):04x}".encode("ascii") + request)
        status = _recv_exact(connection, 4)
        if status != b"OKAY":
            raise ValueError("ADB smart-socket status was not OKAY")
        length_text = _recv_exact(connection, 4)
        if not re.fullmatch(rb"[0-9a-fA-F]{4}", length_text):
            raise ValueError("ADB smart-socket length was malformed")
        length = int(length_text, 16)
        if length <= 0 or length > 16:
            raise ValueError("ADB smart-socket version length was invalid")
        version_text = _recv_exact(connection, length)
        if not re.fullmatch(rb"[0-9a-fA-F]+", version_text):
            raise ValueError("ADB smart-socket version was malformed")
        version = int(version_text, 16)
        if version != ADB_PROTOCOL_VERSION:
            raise _adb_server_error(
                f"it reported protocol {version}, but VideoCam requires protocol {ADB_PROTOCOL_VERSION}."
            )
        return version
    except AdbError:
        raise
    except (AttributeError, OSError, TypeError, ValueError, UnicodeError) as exc:
        raise _adb_server_error("the listener returned an invalid or untrusted protocol response") from exc
    finally:
        try:
            connection.close()
        except (AttributeError, OSError):
            pass


@dataclass(frozen=True)
class AdbDevice:
    serial: str
    status: str
    transport: str
    model: str | None = None


def parse_adb_devices(output: str) -> list[AdbDevice]:
    """Parse ``adb devices -l`` without printing or logging serials."""

    devices: list[AdbDevice] = []
    for line in output.splitlines():
        line = line.strip()
        if not line or line.startswith("List of devices attached"):
            continue
        fields = line.split()
        if len(fields) < 2:
            continue
        serial, status = fields[0], fields[1]
        details = fields[2:]
        transport = "usb" if any(item.startswith("usb:") for item in details) else "unknown"
        if HOST_PORT.match(serial):
            transport = "tcpip"
        model = next(
            (item.removeprefix("model:") for item in details if item.startswith("model:")),
            None,
        )
        devices.append(AdbDevice(serial=serial, status=status, transport=transport, model=model))
    return devices


def select_usb_device(devices: Sequence[AdbDevice]) -> AdbDevice:
    """Return exactly one authorized physical USB device.

    The serial stays inside the process and is never included in an error.
    """

    tcpip = [device for device in devices if device.transport == "tcpip"]
    if tcpip:
        raise DeviceSelectionError(
            "TCP/IP ADB is not allowed. Connect the OnePlus Pad over a physical USB cable."
        )

    unauthorized = [device for device in devices if device.status == "unauthorized"]
    if unauthorized:
        raise DeviceSelectionError(
            "The USB ADB device is unauthorized. Unlock the tablet and accept the USB debugging prompt."
        )

    offline = [device for device in devices if device.status == "offline"]
    if offline:
        raise DeviceSelectionError(
            "The USB ADB device is offline. Reconnect the cable and restart USB debugging."
        )

    ready = [
        device
        for device in devices
        if device.status == "device" and device.transport == "usb"
    ]
    if not ready:
        raise DeviceSelectionError(
            "No authorized physical USB ADB device found. Connect the OnePlus Pad, enable USB debugging, "
            "and close other ADB clients that own its USB transport."
        )
    if len(ready) > 1:
        raise DeviceSelectionError(
            "Multiple authorized physical USB ADB devices found. Disconnect all but the OnePlus Pad."
        )
    selected = ready[0]
    if not selected.model:
        raise DeviceSelectionError(
            "The authorized USB ADB device model could not be verified as OnePlus Pad OPD2203. "
            "Reconnect the OnePlus Pad and enable USB debugging."
        )
    if selected.model.casefold() != "opd2203":
        raise DeviceSelectionError(
            f"The authorized USB ADB device reports model {selected.model!r}, not the required "
            "OnePlus Pad OPD2203. Disconnect it and connect the OnePlus Pad."
        )
    return selected


def resolve_adb(explicit: str | None = None, *, runtime_root: Path | None = None) -> Path:
    """Resolve an explicit, vendored, or common local ADB executable."""

    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    env_adb = os.environ.get("VIDEOCAM_ADB")
    if env_adb:
        candidates.append(Path(env_adb))
    if runtime_root:
        candidates.append(runtime_root / "scrcpy" / "adb.exe")
    else:
        candidates.append(Path(__file__).resolve().parents[1] / "runtime" / "scrcpy" / "adb.exe")
    candidates.extend(_portable_adb_candidates())
    candidates.append(FALLBACK_ADB)
    path_adb = shutil.which("adb.exe")
    if path_adb:
        candidates.append(Path(path_adb))
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    raise AdbError(
        "ADB was not found. Run Install.cmd, or pass --adb with the path to adb.exe."
    )


def _portable_adb_candidates() -> list[Path]:
    """Return common Windows SDK locations without assuming one machine path."""

    candidates: list[Path] = []
    seen: set[str] = set()

    def add(path: Path) -> None:
        key = os.path.normcase(str(path))
        if key not in seen:
            seen.add(key)
            candidates.append(path)

    for variable in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        value = os.environ.get(variable)
        if value:
            root = Path(value)
            add(root / "platform-tools" / "adb.exe")
            add(root / "adb.exe")

    program_roots: list[Path] = []
    for variable in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)"):
        value = os.environ.get(variable)
        if value:
            root = Path(value)
            key = os.path.normcase(str(root))
            if key not in {os.path.normcase(str(item)) for item in program_roots}:
                program_roots.append(root)

    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        add(Path(local_app_data) / "Android" / "Sdk" / "platform-tools" / "adb.exe")

    for root in program_roots:
        for sdk_parts in (("Android", "Sdk"), ("Android", "android-sdk")):
            add(root.joinpath(*sdk_parts, "platform-tools", "adb.exe"))

        # Unity Hub installs Android SDKs below a versioned Editor directory.
        # Select candidates in deterministic order, without embedding one
        # developer's drive or Unity version in the project.
        editor_root = root / "Unity" / "Hub" / "Editor"
        try:
            editor_dirs = sorted(
                (item for item in editor_root.iterdir() if item.is_dir()),
                key=lambda item: item.name,
                reverse=True,
            )
        except OSError:
            editor_dirs = []
        for editor in editor_dirs:
            add(
                editor
                / "Editor"
                / "Data"
                / "PlaybackEngines"
                / "AndroidPlayer"
                / "SDK"
                / "platform-tools"
                / "adb.exe"
            )

    return candidates


def run_adb(
    adb: Path,
    *args: str,
    serial: str | None = None,
    timeout: float = 15,
    check: bool = True,
) -> subprocess.CompletedProcess[bytes]:
    """Run one ADB command without exposing command output or serials."""

    command = [str(adb), "-P", str(ADB_SERVER_PORT)]
    if serial is not None:
        command += ["-s", serial]
    command += list(args)
    environment = os.environ.copy()
    environment["ADB_SERVER_PORT"] = str(ADB_SERVER_PORT)
    try:
        preflight_adb_server()
        result = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            check=False,
            env=environment,
        )
    except FileNotFoundError as exc:
        raise AdbError("ADB executable could not be started. Run Install.cmd.") from exc
    except subprocess.TimeoutExpired as exc:
        raise AdbError("ADB command timed out. Check the USB connection.") from exc
    if check and result.returncode != 0:
        stderr = result.stderr
        if isinstance(stderr, bytes):
            detail = stderr.decode("utf-8", errors="replace").casefold()
        else:
            detail = str(stderr or "").casefold()
        if _is_transport_loss(detail):
            raise AdbTransportError(
                "The USB ADB transport was lost. Reconnect the OnePlus Pad and keep USB debugging enabled."
            )
        raise AdbError("ADB command failed. Check the USB connection and tablet authorization.")
    return result


def _is_transport_loss(detail: str) -> bool:
    """Recognize only ADB errors that indicate a dropped device transport."""

    if "unauthorized" in detail or "more than one device" in detail:
        return False
    if DEVICE_NOT_FOUND.search(detail) or ADB_DEVICE_NOT_FOUND.search(detail):
        return True
    return any(
        marker in detail
        for marker in (
            "device offline",
            "device disconnected",
            "device not found",
            "no devices/emulators found",
            "error: closed",
            "transport endpoint is not connected",
            "connection reset",
            "connection aborted",
            "failed to read command",
        )
    )


def list_devices(adb: Path) -> list[AdbDevice]:
    result = run_adb(adb, "devices", "-l")
    devices = parse_adb_devices(result.stdout.decode("utf-8", errors="replace"))
    # Recent Windows ADB builds may omit the ``usb:`` detail even for a
    # cabled device. Ask ADB's transport selector for the serial instead of
    # guessing from the human-readable details. ``get-serialno`` fails when
    # there is no unique USB device, which is the safe result here.
    if any(device.transport == "unknown" for device in devices):
        usb_serial, multiple_usb = _adb_usb_serial(adb)
        if usb_serial:
            devices = [
                replace(device, transport="usb") if device.serial == usb_serial else device
                for device in devices
            ]
        elif multiple_usb:
            # ADB confirmed that more than one USB transport is present, but
            # intentionally did not reveal a unique serial. Marking the
            # unknown authorized entries as USB lets the normal selector emit
            # its safe multiple-device error.
            devices = [
                replace(device, transport="usb")
                if device.transport == "unknown" and device.status == "device"
                else device
                for device in devices
            ]
    ready = [
        device
        for device in devices
        if device.status == "device" and device.transport == "usb"
    ]
    if len(ready) == 1 and not ready[0].model:
        model = _adb_usb_model(adb)
        if model:
            devices = [
                replace(device, model=model) if device.serial == ready[0].serial else device
                for device in devices
            ]
    return devices


def _adb_usb_serial(adb: Path) -> tuple[str | None, bool]:
    result = run_adb(adb, "-d", "get-serialno", timeout=10, check=False)
    if result.returncode != 0:
        error = getattr(result, "stderr", b"").decode("utf-8", errors="replace").lower()
        return None, "more than one device" in error or "more than one" in error
    for line in result.stdout.decode("utf-8", errors="replace").splitlines():
        serial = line.strip()
        if serial and serial.lower() not in {"unknown", "no permissions"}:
            return serial, False
    return None, False


def _adb_usb_model(adb: Path) -> str | None:
    """Read only the unique USB device model when ``adb devices`` omits it."""

    result = run_adb(adb, "-d", "shell", "getprop", "ro.product.model", timeout=10, check=False)
    if result.returncode != 0:
        return None
    for line in result.stdout.decode("utf-8", errors="replace").splitlines():
        model = line.strip()
        if model:
            return model
    return None
