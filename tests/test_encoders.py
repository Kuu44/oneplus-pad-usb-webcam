from pathlib import Path
from types import SimpleNamespace
import hashlib

import pytest

from src.encoders import (
    EncoderDiscoveryError,
    EncoderSelectionError,
    discover_hardware_encoder,
    parse_scrcpy_encoder_output,
    select_hardware_encoder_from_output,
)
import src.encoders as encoder_module
from src.devices import AdbTransportError
from src.session import SessionConfig
import src.videocam as videocam


def test_selects_one_mediaTek_hardware_h264_encoder_from_scrcpy_status():
    output = """
INFO: List of video encoders:
INFO:     --video-codec=h264 --video-encoder=c2.android.avc.encoder (sw)
INFO:     --video-codec=h264 --video-encoder=c2.mtk.avc.encoder              (hw) [vendor]
INFO:     --video-codec=h265 --video-encoder=c2.mtk.hevc.encoder              (hw) [vendor]
"""

    assert select_hardware_encoder_from_output(output) == "c2.mtk.avc.encoder"


def test_names_only_mediTek_candidate_is_rejected_without_explicit_hw_status():
    output = "    --video-codec=h264 --video-encoder=OMX.MTK.VIDEO.ENCODER.AVC"

    with pytest.raises(EncoderSelectionError, match="hardware H.264"):
        select_hardware_encoder_from_output(output)


@pytest.mark.parametrize(
    "line",
    [
        "--video-codec=h264 --video-encoder=c2.android.avc.encoder (hw)",
        "--video-codec=h264 --video-encoder=c2.google.h264.encoder (hw)",
        "--video-codec=h264 --video-encoder=OMX.google.h264.encoder (hw)",
        "--video-codec=h264 --video-encoder=c2.mtk.avc.encoder (sw)",
        "--video-codec=h264 --video-encoder=c2.mtk.avc.encoder (hybrid)",
        "--video-codec=h264 --video-encoder=c2.mtk.avc.encoder (unknown)",
    ],
)
def test_rejects_software_google_or_unknown_encoder_status(line):
    with pytest.raises(EncoderSelectionError, match="hardware H.264"):
        select_hardware_encoder_from_output(line)


def test_missing_and_ambiguous_hardware_results_fail_closed():
    with pytest.raises(EncoderSelectionError, match="did not report"):
        select_hardware_encoder_from_output("List of video encoders:\n")

    output = "\n".join(
        [
            "--video-codec=h264 --video-encoder=c2.mtk.avc.encoder (hw) [vendor]",
            "--video-codec=h264 --video-encoder=OMX.MTK.VIDEO.ENCODER.AVC (hw) [vendor]",
        ]
    )
    with pytest.raises(EncoderSelectionError, match="multiple"):
        select_hardware_encoder_from_output(output)


def test_probe_pins_camera_h264_and_keeps_serial_out_of_errors(tmp_path: Path, monkeypatch):
    server = tmp_path / "scrcpy-server"
    client = tmp_path / "scrcpy.exe"
    server.write_bytes(b"official-server")
    client.write_bytes(b"official-client")
    monkeypatch.setattr(
        encoder_module,
        "SCRCPY_CLIENT_SHA256",
        hashlib.sha256(b"official-client").hexdigest(),
    )
    calls = []
    serial = "private;serial"

    def fake_runner(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(
            returncode=0,
            stdout=b"--video-codec=h264 --video-encoder=c2.mtk.avc.encoder (hw) [vendor]\n",
            stderr=b"device detail includes private;serial but is never returned",
        )

    assert discover_hardware_encoder(
        Path("adb with spaces.exe"),
        serial,
        server,
        runner=fake_runner,
    ) == "c2.mtk.avc.encoder"
    command, kwargs = calls[0]
    assert command == [
        str(client),
        "--serial",
        serial,
        "--list-encoders",
        "--video-codec=h264",
        "--video-source=camera",
        "--camera-facing=front",
        "--no-audio",
        "--no-cleanup",
    ]
    assert kwargs["env"]["ADB"] == "adb with spaces.exe"
    assert kwargs["env"]["ADB_SERVER_PORT"] == str(encoder_module.ADB_SERVER_PORT)
    assert kwargs["env"]["SCRCPY_SERVER_PATH"] == str(server)


def test_probe_failure_is_actionable_without_serial_leakage(tmp_path: Path, monkeypatch):
    server = tmp_path / "scrcpy-server"
    (tmp_path / "scrcpy.exe").write_bytes(b"official-client")
    server.write_bytes(b"official-server")
    monkeypatch.setattr(
        encoder_module,
        "SCRCPY_CLIENT_SHA256",
        hashlib.sha256(b"official-client").hexdigest(),
    )
    serial = "private-serial"

    def fake_runner(_command, **_kwargs):
        return SimpleNamespace(returncode=1, stdout=b"raw output", stderr=serial.encode())

    with pytest.raises(EncoderDiscoveryError) as raised:
        discover_hardware_encoder(Path("adb.exe"), serial, server, runner=fake_runner)
    assert "scrcpy encoder probe failed" in str(raised.value)
    assert serial not in str(raised.value)


def test_probe_transport_loss_is_retryable_without_serial_leakage(tmp_path: Path, monkeypatch):
    server = tmp_path / "scrcpy-server"
    (tmp_path / "scrcpy.exe").write_bytes(b"official-client")
    server.write_bytes(b"official-server")
    monkeypatch.setattr(
        encoder_module,
        "SCRCPY_CLIENT_SHA256",
        hashlib.sha256(b"official-client").hexdigest(),
    )
    serial = "private-serial"

    def fake_runner(_command, **_kwargs):
        return SimpleNamespace(
            returncode=1,
            stdout=b"",
            stderr=f"error: device '{serial}' not found".encode(),
        )

    with pytest.raises(AdbTransportError, match="USB ADB transport") as raised:
        discover_hardware_encoder(Path("adb.exe"), serial, server, runner=fake_runner)

    assert serial not in str(raised.value)


@pytest.mark.parametrize("stderr", [b"error: device unauthorized", b"generic encoder probe failure"])
def test_probe_policy_and_generic_failures_remain_terminal(tmp_path: Path, monkeypatch, stderr):
    server = tmp_path / "scrcpy-server"
    (tmp_path / "scrcpy.exe").write_bytes(b"official-client")
    server.write_bytes(b"official-server")
    monkeypatch.setattr(
        encoder_module,
        "SCRCPY_CLIENT_SHA256",
        hashlib.sha256(b"official-client").hexdigest(),
    )

    def fake_runner(_command, **_kwargs):
        return SimpleNamespace(returncode=1, stdout=b"", stderr=stderr)

    with pytest.raises(EncoderDiscoveryError) as raised:
        discover_hardware_encoder(Path("adb.exe"), "private-serial", server, runner=fake_runner)

    assert not isinstance(raised.value, AdbTransportError)


def test_probe_rejects_tampered_client_before_trusting_encoder_output(tmp_path: Path):
    server = tmp_path / "scrcpy-server"
    client = tmp_path / "scrcpy.exe"
    server.write_bytes(b"official-server")
    client.write_bytes(b"tampered-client")

    def unexpected_runner(*_args, **_kwargs):
        raise AssertionError("tampered scrcpy client must not be launched")

    with pytest.raises(EncoderDiscoveryError, match="client hash") as raised:
        discover_hardware_encoder(
            Path("adb.exe"),
            "private-serial",
            server,
            runner=unexpected_runner,
        )
    assert str(client) not in str(raised.value)
    assert "private-serial" not in str(raised.value)


def test_parser_retains_explicit_alias_target():
    parsed = parse_scrcpy_encoder_output(
        "--video-codec=h264 --video-encoder=OMX.MTK.VIDEO.ENCODER.AVC "
        "(hw) [vendor] (alias for c2.mtk.avc.encoder)\n"
    )

    assert len(parsed) == 1
    assert parsed[0].alias_for == "c2.mtk.avc.encoder"


def test_selector_resolves_hw_alias_to_present_canonical_encoder():
    output = "\n".join(
        [
            "--video-codec=h264 --video-encoder=c2.mtk.avc.encoder (hw) [vendor]",
            "--video-codec=h264 --video-encoder=OMX.MTK.VIDEO.ENCODER.AVC "
            "(hw) [vendor] (alias for c2.mtk.avc.encoder)",
        ]
    )

    assert select_hardware_encoder_from_output(output) == "c2.mtk.avc.encoder"


def test_selector_rejects_alias_without_present_canonical_target():
    output = (
        "--video-codec=h264 --video-encoder=OMX.MTK.VIDEO.ENCODER.AVC "
        "(hw) [vendor] (alias for c2.mtk.avc.encoder)"
    )

    with pytest.raises(EncoderSelectionError, match="canonical target"):
        select_hardware_encoder_from_output(output)


def test_selector_rejects_ambiguous_alias_targets():
    output = "\n".join(
        [
            "--video-codec=h264 --video-encoder=c2.mtk.avc.encoder (hw) [vendor]",
            "--video-codec=h264 --video-encoder=OMX.MTK.VIDEO.ENCODER.AVC "
            "(hw) [vendor] (alias for c2.mtk.avc.encoder)",
            "--video-codec=h264 --video-encoder=OMX.MTK.VIDEO.ENCODER.AVC "
            "(hw) [vendor] (alias for c2.mtk.hevc.encoder)",
        ]
    )

    with pytest.raises(EncoderSelectionError, match="ambiguous"):
        select_hardware_encoder_from_output(output)


def test_parser_retains_hardware_status_without_retaining_unrelated_logs():
    parsed = parse_scrcpy_encoder_output(
        "INFO: Device: [OnePlus] OPD2203\n"
        "INFO: --video-codec=h264 --video-encoder=c2.mtk.avc.encoder (hw) [vendor]\n"
    )

    assert [(item.codec, item.name, item.hardware, item.vendor) for item in parsed] == [
        ("h264", "c2.mtk.avc.encoder", "hw", True)
    ]


def test_camera_facing_is_not_a_cli_or_session_config_override():
    args = videocam.build_parser().parse_args([])
    assert not hasattr(args, "camera_facing")
    assert not hasattr(SessionConfig(), "camera_facing")
    with pytest.raises(SystemExit):
        videocam.build_parser().parse_args(["--camera-facing", "back"])
