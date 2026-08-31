from pathlib import Path
from types import SimpleNamespace

import pytest

import src.videocam as videocam
from src.devices import (
    ADB_SERVER_PORT,
    AdbDevice,
    AdbError,
    AdbTransportError,
    DeviceSelectionError,
    list_devices,
    parse_adb_devices,
    preflight_adb_server,
    resolve_adb,
    run_adb,
    select_usb_device,
)


def test_parse_adb_devices_marks_usb_and_tcpip_without_losing_status():
    devices = parse_adb_devices(
        """List of devices attached
USB123\tdevice usb:1-1 product:foo model:OnePlus_Pad
192.0.2.5:5555\tdevice product:foo model:OnePlus_Pad
OFFLINE\toffline usb:2-1
"""
    )
    assert devices == [
        AdbDevice("USB123", "device", "usb", "OnePlus_Pad"),
        AdbDevice("192.0.2.5:5555", "device", "tcpip", "OnePlus_Pad"),
        AdbDevice("OFFLINE", "offline", "usb", None),
    ]


def test_select_one_authorized_physical_usb_device():
    device = select_usb_device([AdbDevice("hidden", "device", "usb", "OPD2203")])
    assert device.status == "device"
    assert device.transport == "usb"
    assert device.model == "OPD2203"


@pytest.mark.parametrize("model", ["Pixel_9", None])
def test_selection_rejects_wrong_or_missing_model_without_serial_leakage(model):
    device = AdbDevice("private-serial", "device", "usb", model)

    with pytest.raises(DeviceSelectionError, match="OPD2203") as raised:
        select_usb_device([device])

    assert device.serial not in str(raised.value)


def test_windows_adb_without_usb_detail_uses_d_transport_selector(monkeypatch):
    calls = []

    def fake_run_adb(_adb, *args, **kwargs):
        calls.append(args)
        if args == ("devices", "-l"):
            return SimpleNamespace(
                returncode=0,
                stdout=b"List of devices attached\nPAD123\tdevice product:foo transport_id:1\n",
            )
        if args == ("-d", "get-serialno"):
            return SimpleNamespace(returncode=0, stdout=b"PAD123\n")
        if args == ("-d", "shell", "getprop", "ro.product.model"):
            return SimpleNamespace(returncode=0, stdout=b"OPD2203\n")
        raise AssertionError(args)

    monkeypatch.setattr("src.devices.run_adb", fake_run_adb)
    devices = list_devices(Path("adb.exe"))

    assert select_usb_device(devices).status == "device"
    assert devices[0].transport == "usb"
    assert devices[0].model == "OPD2203"
    assert ("-d", "get-serialno") in calls
    assert ("-d", "shell", "getprop", "ro.product.model") in calls


def test_model_fallback_failure_rejects_device_without_serial_leakage(monkeypatch):
    serial = "private-serial"

    def fake_run_adb(_adb, *args, **kwargs):
        if args == ("devices", "-l"):
            return SimpleNamespace(
                returncode=0,
                stdout=f"List of devices attached\n{serial}\tdevice usb:1-1 product:foo\n".encode(),
            )
        if args == ("-d", "get-serialno"):
            return SimpleNamespace(returncode=0, stdout=f"{serial}\n".encode())
        if args == ("-d", "shell", "getprop", "ro.product.model"):
            return SimpleNamespace(returncode=1, stdout=b"", stderr=b"not available")
        raise AssertionError(args)

    monkeypatch.setattr("src.devices.run_adb", fake_run_adb)
    devices = list_devices(Path("adb.exe"))

    with pytest.raises(DeviceSelectionError, match="OPD2203") as raised:
        select_usb_device(devices)
    assert serial not in str(raised.value)


def test_model_fallback_rejects_wrong_model_without_serial_leakage(monkeypatch):
    serial = "private-serial"

    def fake_run_adb(_adb, *args, **kwargs):
        if args == ("devices", "-l"):
            return SimpleNamespace(
                returncode=0,
                stdout=f"List of devices attached\n{serial}\tdevice usb:1-1 product:foo\n".encode(),
            )
        if args == ("-d", "get-serialno"):
            return SimpleNamespace(returncode=0, stdout=f"{serial}\n".encode())
        if args == ("-d", "shell", "getprop", "ro.product.model"):
            return SimpleNamespace(returncode=0, stdout=b"Pixel_9\n")
        raise AssertionError(args)

    monkeypatch.setattr("src.devices.run_adb", fake_run_adb)
    devices = list_devices(Path("adb.exe"))

    with pytest.raises(DeviceSelectionError, match="OPD2203") as raised:
        select_usb_device(devices)
    assert serial not in str(raised.value)


@pytest.mark.parametrize(
    "devices, message",
    [
        ([], "No authorized physical USB"),
        ([AdbDevice("hidden", "unauthorized", "usb")], "unauthorized"),
        ([AdbDevice("hidden", "offline", "usb")], "offline"),
        ([AdbDevice("hidden", "device", "tcpip")], "TCP/IP ADB"),
        (
            [AdbDevice("one", "device", "usb"), AdbDevice("two", "device", "usb")],
            "Multiple authorized",
        ),
    ],
)
def test_selection_errors_are_actionable_and_do_not_expose_serial(devices, message):
    with pytest.raises(DeviceSelectionError) as raised:
        select_usb_device(devices)
    text = str(raised.value)
    assert message in text
    assert all(device.serial not in text for device in devices)


def test_resolve_adb_reports_install_command_when_no_candidate_exists(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("src.devices.FALLBACK_ADB", tmp_path / "missing-adb.exe")
    with pytest.raises(AdbError, match="Install.cmd"):
        resolve_adb(runtime_root=tmp_path)


def test_resolve_adb_uses_android_sdk_environment_path(tmp_path: Path, monkeypatch):
    sdk = tmp_path / "Android" / "Sdk"
    adb = sdk / "platform-tools" / "adb.exe"
    adb.parent.mkdir(parents=True)
    adb.write_bytes(b"adb")
    monkeypatch.delenv("VIDEOCAM_ADB", raising=False)
    monkeypatch.setenv("ANDROID_HOME", str(sdk))
    monkeypatch.delenv("ANDROID_SDK_ROOT", raising=False)
    monkeypatch.setattr("src.devices.FALLBACK_ADB", tmp_path / "missing-adb.exe")

    assert resolve_adb(runtime_root=tmp_path / "runtime") == adb.resolve()


def test_resolve_adb_discovers_versioned_unity_sdk_below_program_files(tmp_path: Path, monkeypatch):
    program_files = tmp_path / "Program Files"
    adb = (
        program_files
        / "Unity"
        / "Hub"
        / "Editor"
        / "6000.3.13f1"
        / "Editor"
        / "Data"
        / "PlaybackEngines"
        / "AndroidPlayer"
        / "SDK"
        / "platform-tools"
        / "adb.exe"
    )
    adb.parent.mkdir(parents=True)
    adb.write_bytes(b"adb")
    monkeypatch.delenv("VIDEOCAM_ADB", raising=False)
    monkeypatch.delenv("ANDROID_HOME", raising=False)
    monkeypatch.delenv("ANDROID_SDK_ROOT", raising=False)
    monkeypatch.setenv("ProgramFiles", str(program_files))
    monkeypatch.delenv("ProgramW6432", raising=False)
    monkeypatch.delenv("ProgramFiles(x86)", raising=False)
    monkeypatch.setattr("src.devices.FALLBACK_ADB", tmp_path / "missing-adb.exe")

    assert resolve_adb(runtime_root=tmp_path / "runtime") == adb.resolve()


def test_wait_for_usb_device_retries_transient_offline_when_reconnect_enabled(monkeypatch):
    devices = iter(
        [
            [AdbDevice("private-serial", "offline", "usb", "OPD2203")],
            [AdbDevice("private-serial", "device", "usb", "OPD2203")],
        ]
    )
    sleeps = []
    monkeypatch.setattr(videocam, "list_devices", lambda _adb: next(devices))
    monkeypatch.setattr(videocam.time, "sleep", lambda seconds: sleeps.append(seconds))

    selected = videocam.wait_for_usb_device(
        Path("adb.exe"),
        wait_seconds=1,
        reconnect=True,
    )

    assert selected.model == "OPD2203"
    assert sleeps == [1]


def test_wait_for_usb_device_rejects_offline_without_reconnect(monkeypatch):
    monkeypatch.setattr(
        videocam,
        "list_devices",
        lambda _adb: [AdbDevice("private-serial", "offline", "usb", "OPD2203")],
    )
    monkeypatch.setattr(videocam.time, "sleep", lambda _seconds: pytest.fail("unexpected retry"))

    with pytest.raises(DeviceSelectionError, match="offline") as raised:
        videocam.wait_for_usb_device(Path("adb.exe"), wait_seconds=1, reconnect=False)

    assert "private-serial" not in str(raised.value)


def test_run_adb_classifies_device_transport_loss_without_serial_leakage(monkeypatch):
    monkeypatch.setattr("src.devices.preflight_adb_server", lambda: 41)

    def fake_run(*_args, **_kwargs):
        return SimpleNamespace(returncode=1, stdout=b"", stderr=b"error: device offline")

    monkeypatch.setattr("src.devices.subprocess.run", fake_run)

    with pytest.raises(AdbTransportError, match="USB ADB transport") as raised:
        run_adb(Path("adb.exe"), "push", "server", "remote", serial="private-serial")

    assert "private-serial" not in str(raised.value)


def test_run_adb_classifies_quoted_serial_not_found_without_leaking_serial(monkeypatch):
    serial = "private-serial"
    monkeypatch.setattr("src.devices.preflight_adb_server", lambda: 41)

    monkeypatch.setattr(
        "src.devices.subprocess.run",
        lambda *_args, **_kwargs: SimpleNamespace(
            returncode=1,
            stdout=b"",
            stderr=f"error: device '{serial}' not found".encode(),
        ),
    )

    with pytest.raises(AdbTransportError, match="USB ADB transport") as raised:
        run_adb(Path("adb.exe"), "forward", "tcp:1234", serial=serial)

    assert serial not in str(raised.value)


@pytest.mark.parametrize(
    "stderr",
    [
        b"ERROR: Could not find any ADB device",
        b"ERROR: Could not find ADB device 'private-serial':",
    ],
)
def test_run_adb_classifies_scrcpy_no_device_phrases_without_raw_output(monkeypatch, stderr):
    monkeypatch.setattr("src.devices.preflight_adb_server", lambda: 41)

    monkeypatch.setattr(
        "src.devices.subprocess.run",
        lambda *_args, **_kwargs: SimpleNamespace(returncode=1, stdout=b"", stderr=stderr),
    )

    with pytest.raises(AdbTransportError, match="USB ADB transport") as raised:
        run_adb(Path("adb.exe"), "shell", "true", serial="private-serial")

    assert "private-serial" not in str(raised.value)


def test_run_adb_uses_standard_server_port_and_preflights(monkeypatch):
    calls = []
    monkeypatch.setattr("src.devices.preflight_adb_server", lambda: 41)

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

    monkeypatch.setattr("src.devices.subprocess.run", fake_run)

    run_adb(Path("adb.exe"), "devices", "-l")

    command, kwargs = calls[0]
    assert command[:2] == ["adb.exe", "-P"]
    assert command[2] == str(ADB_SERVER_PORT)
    assert kwargs["env"]["ADB_SERVER_PORT"] == str(ADB_SERVER_PORT)


class FakeSmartSocket:
    def __init__(self, response: bytes):
        self.response = bytearray(response)
        self.sent = []
        self.closed = False
        self.timeout = None

    def settimeout(self, timeout):
        self.timeout = timeout

    def sendall(self, data):
        self.sent.append(data)

    def recv(self, size):
        data = bytes(self.response[:size])
        del self.response[:size]
        return data

    def close(self):
        self.closed = True


def test_preflight_adb_server_accepts_pinned_protocol_and_uses_read_only_request():
    connection = FakeSmartSocket(b"OKAY00040029")

    assert preflight_adb_server(
        timeout=0.25,
        socket_factory=lambda address, timeout: connection,
    ) == 41
    assert connection.sent == [b"000chost:version"]
    assert connection.timeout == 0.25
    assert connection.closed is True


def test_preflight_adb_server_allows_no_listener_without_invoking_adb():
    def refused(*_args, **_kwargs):
        raise ConnectionRefusedError()

    assert preflight_adb_server(socket_factory=refused) is None


@pytest.mark.parametrize(
    "response",
    [
        b"OKAY00040028",  # protocol 40, not the pinned protocol 41
        b"NOPE00040029",  # untrusted status
        b"OKAY0003abc",  # malformed length
        b"OKAY0004002",  # truncated version
    ],
)
def test_preflight_adb_server_rejects_incompatible_or_malformed_listener(response):
    connection = FakeSmartSocket(response)

    with pytest.raises(AdbError, match="did not stop or replace it") as raised:
        preflight_adb_server(socket_factory=lambda address, timeout: connection)

    assert "serial" not in str(raised.value).casefold()
    assert connection.closed is True
