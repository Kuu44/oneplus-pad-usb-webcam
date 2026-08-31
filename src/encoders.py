"""Hardware H.264 encoder discovery for the fixed OnePlus Pad target.

The official scrcpy server reports ``(hw)``, ``(sw)``, or ``(hybrid)`` for
Android 10 and newer.  The status comes from Android's ``MediaCodecInfo``.
VideoCam accepts only an explicit ``(hw)`` result from one of the two
MediaTek vendor naming families used by the OPD2203.  Names-only output is
not sufficient evidence, and no generic or software encoder is selected.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import subprocess
from typing import Any

from .devices import ADB_SERVER_PORT, AdbTransportError, _is_transport_loss, preflight_adb_server


HARDWARE_ENCODER_PREFIXES = ("c2.mtk.", "omx.mtk.")
SCRCPY_CLIENT_SHA256 = "0dddd69d062c112034c17e685cfa6f9d160938483ae6a318e163b87dd6c94575"
SOFTWARE_ENCODER_PREFIXES = (
    "c2.android.",
    "c2.google.",
    "omx.google.",
    "omx.ffmpeg.",
)


class EncoderDiscoveryError(RuntimeError):
    """Raised when a safe explicit hardware encoder cannot be established."""


class EncoderSelectionError(EncoderDiscoveryError):
    """Raised when scrcpy reports no single usable hardware encoder."""


@dataclass(frozen=True)
class EncoderCandidate:
    """One video/audio encoder entry reported by official scrcpy output."""

    codec: str
    name: str
    hardware: str | None = None
    vendor: bool = False
    alias_for: str | None = None


_ENCODER_LINE = re.compile(
    r"--(?P<kind>video|audio)-codec=(?P<codec>\S+)\s+"
    r"--(?P=kind)-encoder=(?P<name>\S+)(?P<details>.*)$",
    re.IGNORECASE,
)
_STATUS = re.compile(r"\(\s*(?P<status>hw|sw|hybrid)\s*\)", re.IGNORECASE)
_PARENTHETICAL = re.compile(r"\((?P<value>[^)]*)\)")
_ALIAS = re.compile(r"\(\s*alias\s+for\s+(?P<name>[^)]*?)\s*\)", re.IGNORECASE)
_VENDOR = re.compile(r"\[\s*vendor\s*\]", re.IGNORECASE)
_SOFTWARE_TOKEN = re.compile(r"(?:^|[._-])(?:software|sw)(?:$|[._-])")


def parse_scrcpy_encoder_output(output: str) -> tuple[EncoderCandidate, ...]:
    """Parse encoder lines without retaining unrelated device/log text.

    scrcpy prepends log severity text on some versions, so matching starts at
    the ``--video-codec`` token instead of requiring a line prefix.  Missing
    hardware annotations are represented as ``None`` and rejected by
    :func:`select_hardware_encoder`.
    """

    candidates: list[EncoderCandidate] = []
    for line in output.splitlines():
        match = _ENCODER_LINE.search(line)
        if match is None:
            continue
        details = match.group("details")
        status_match = _STATUS.search(details)
        alias_match = _ALIAS.search(details)
        status: str | None
        if status_match is not None:
            status = status_match.group("status").casefold()
        else:
            # An unrecognised parenthetical status is not evidence of hardware.
            parenthetical = _PARENTHETICAL.search(details)
            status = None
            if parenthetical is not None and not parenthetical.group("value").strip().casefold().startswith("alias for"):
                status = "unknown"
        candidates.append(
            EncoderCandidate(
                codec=match.group("codec"),
                name=match.group("name"),
                hardware=status,
                vendor=_VENDOR.search(details) is not None,
                alias_for=alias_match.group("name").strip() if alias_match else None,
            )
        )
    return tuple(candidates)


def _is_allowed_name(name: str) -> bool:
    normalized = name.casefold()
    if normalized.startswith(SOFTWARE_ENCODER_PREFIXES):
        return False
    if _SOFTWARE_TOKEN.search(normalized):
        return False
    return normalized.startswith(HARDWARE_ENCODER_PREFIXES)


def select_hardware_encoder(candidates: Iterable[EncoderCandidate]) -> str:
    """Return one explicit OPD2203 H.264 encoder or fail closed.

    Only an allowlisted MediaTek H.264 name with an explicit ``hw`` status is
    accepted.  Duplicate lines for one encoder are harmless, but missing or
    conflicting status lines and more than one distinct usable name are
    rejected as ambiguous.
    """

    by_name: dict[str, tuple[str, set[str], bool, set[str]]] = {}
    for candidate in candidates:
        if candidate.codec.casefold() != "h264" or not _is_allowed_name(candidate.name):
            continue
        key = candidate.name.casefold()
        if key not in by_name:
            by_name[key] = (candidate.name, set(), False, set())
        status = candidate.hardware
        if status is not None:
            by_name[key][1].add(status.casefold())
        else:
            by_name[key] = (by_name[key][0], by_name[key][1], True, by_name[key][3])
        if candidate.alias_for is not None:
            by_name[key][3].add(candidate.alias_for.casefold())

    canonical_names: set[str] = set()
    aliases: list[tuple[str, str, set[str], bool]] = []
    for key, (name, statuses, missing_status, alias_targets) in by_name.items():
        if {"hw", "sw"}.issubset(statuses) or {"hw", "hybrid"}.issubset(statuses):
            raise EncoderSelectionError(
                "scrcpy reported conflicting hardware status for the H.264 encoder; "
                "VideoCam refuses to guess."
            )
        if not alias_targets:
            canonical_names.add(key)
        else:
            aliases.append((key, name, statuses, missing_status))
    resolved_aliases: set[str] = set()
    for alias_key, alias_name, statuses, missing_status in aliases:
        alias_targets = by_name[alias_key][3]
        if missing_status or statuses != {"hw"}:
            raise EncoderSelectionError(
                f"scrcpy reported an unusable status for the approved H.264 encoder alias {alias_name}; "
                "VideoCam refuses to guess."
            )
        if len(alias_targets) != 1:
            raise EncoderSelectionError(
                "scrcpy reported an ambiguous H.264 encoder alias; VideoCam refuses to guess."
            )
        target_key = next(iter(alias_targets))
        if target_key not in canonical_names:
            raise EncoderSelectionError(
                "scrcpy reported an H.264 encoder alias without its canonical target; "
                "VideoCam refuses to guess."
            )
        target_statuses = by_name[target_key][1]
        target_missing_status = by_name[target_key][2]
        if target_missing_status or target_statuses != {"hw"}:
            raise EncoderSelectionError(
                "scrcpy reported an H.264 encoder alias whose canonical target is not verified hardware; "
                "VideoCam refuses to guess."
            )
        resolved_aliases.add(target_key)

    approved_targets = {
        key for key in canonical_names if by_name[key][1] == {"hw"} and not by_name[key][2]
    }
    approved_targets.update(resolved_aliases)
    if len(approved_targets) == 1:
        target_key = next(iter(approved_targets))
        return by_name[target_key][0]

    if len(approved_targets) > 1:
        raise EncoderSelectionError(
            "scrcpy reported multiple approved MediaTek H.264 hardware encoders; "
            "VideoCam refuses to choose one implicitly."
        )
    raise EncoderSelectionError(
        "scrcpy did not report one approved MediaTek hardware H.264 encoder. "
        "Reconnect the OnePlus Pad and verify its USB debugging state; "
        "VideoCam refuses to start without explicit hardware encoder status."
    )


def select_hardware_encoder_from_output(output: str) -> str:
    """Parse official scrcpy output and select its one safe H.264 encoder."""

    return select_hardware_encoder(parse_scrcpy_encoder_output(output))


def _decode_output(value: Any) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, str):
        return value
    return ""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def query_scrcpy_encoders(
    adb: Path,
    serial: str,
    server: Path,
    *,
    timeout: float = 15,
    runner: Any | None = None,
) -> str:
    """Capture the pinned official scrcpy encoder listing without printing it."""

    client = server.parent / "scrcpy.exe"
    if not client.is_file():
        raise EncoderDiscoveryError(
            "The pinned scrcpy client is missing. Run Install.cmd before starting VideoCam."
        )
    try:
        client_hash = _sha256(client)
    except OSError as exc:
        raise EncoderDiscoveryError(
            "The pinned scrcpy client could not be verified. Run Install.cmd before starting VideoCam."
        ) from exc
    if client_hash != SCRCPY_CLIENT_SHA256:
        raise EncoderDiscoveryError(
            "The scrcpy client hash is not the pinned v3.3.3 release. "
            "Run Install.cmd before starting VideoCam."
        )

    command = [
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
    environment = os.environ.copy()
    # Use the same ADB and server that the actual session uses.  Passing an
    # argument list and environment values avoids shell quoting and leakage.
    environment["ADB"] = str(adb)
    environment["ADB_SERVER_PORT"] = str(ADB_SERVER_PORT)
    environment["SCRCPY_SERVER_PATH"] = str(server)
    process_runner = runner or subprocess.run
    if runner is None:
        preflight_adb_server()
    try:
        result = process_runner(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            check=False,
            env=environment,
        )
    except FileNotFoundError as exc:
        raise EncoderDiscoveryError(
            "The pinned scrcpy client could not be started. Run Install.cmd before starting VideoCam."
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise EncoderDiscoveryError(
            "The scrcpy encoder probe timed out. Reconnect the OnePlus Pad and check USB debugging."
        ) from exc
    except OSError as exc:
        raise EncoderDiscoveryError(
            "The scrcpy encoder probe could not run. Check the pinned runtime and USB connection."
        ) from exc

    if getattr(result, "returncode", 1) != 0:
        probe_output = _decode_output(getattr(result, "stdout", None)) + "\n" + _decode_output(
            getattr(result, "stderr", None)
        )
        if _is_transport_loss(probe_output.casefold()):
            raise AdbTransportError(
                "The USB ADB transport was lost while probing encoders. "
                "Reconnect the OnePlus Pad and keep USB debugging enabled."
            )
        raise EncoderDiscoveryError(
            "The scrcpy encoder probe failed. Reconnect the OnePlus Pad and check USB debugging; "
            "VideoCam refuses to start without verified hardware encoder status."
        )
    return _decode_output(getattr(result, "stdout", None)) + "\n" + _decode_output(
        getattr(result, "stderr", None)
    )


def discover_hardware_encoder(
    adb: Path,
    serial: str,
    server: Path,
    *,
    timeout: float = 15,
    runner: Any | None = None,
) -> str:
    """Probe official scrcpy and return a single explicit hardware encoder."""

    output = query_scrcpy_encoders(
        adb,
        serial,
        server,
        timeout=timeout,
        runner=runner,
    )
    return select_hardware_encoder_from_output(output)
