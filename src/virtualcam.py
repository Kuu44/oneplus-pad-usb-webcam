"""The pyvirtualcam OBS backend boundary."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from typing import Any


OBS_VIRTUALCAM_CLSID = "{A3FCE0F5-3493-419F-958A-ABA1250EC20B}"


class VirtualCameraError(RuntimeError):
    """Raised when the OBS virtual-camera backend is unavailable."""


@dataclass(frozen=True)
class VirtualCameraStatus:
    available: bool
    detail: str


def open_obs_camera(*, width: int, height: int, fps: int):
    """Open OBS Virtual Camera without starting OBS itself."""

    try:
        import pyvirtualcam  # type: ignore
    except ImportError as exc:
        raise VirtualCameraError(
            "pyvirtualcam is missing. Run Install.cmd to provision the local runtime."
        ) from exc
    try:
        camera = pyvirtualcam.Camera(
            width=width,
            height=height,
            fps=fps,
            fmt=pyvirtualcam.PixelFormat.I420,
            backend="obs",
            print_fps=False,
        )
    except Exception as exc:
        raise VirtualCameraError(
            "OBS Virtual Camera is not registered or is unavailable. "
            "Run Check-OBSVirtualCamera.cmd and complete the one-time elevated OBS driver registration."
        ) from exc
    return camera


def check_obs_camera() -> VirtualCameraStatus:
    """Probe the backend by opening and immediately closing it.

    This does not start OBS and does not send a frame. The backend constructor
    reports the useful distinction between an installed Python package and a
    missing Windows virtual-camera registration.
    """

    if not registry_registration_present():
        return VirtualCameraStatus(
            available=False,
            detail=(
                "OBS Virtual Camera registration is missing "
                f"(CLSID {OBS_VIRTUALCAM_CLSID})."
            ),
        )
    try:
        camera = open_obs_camera(width=16, height=16, fps=1)
    except VirtualCameraError as exc:
        return VirtualCameraStatus(available=False, detail=str(exc))
    try:
        camera.close()
    except Exception as exc:
        return VirtualCameraStatus(
            available=False,
            detail=f"OBS Virtual Camera closed with an error: {exc}",
        )
    return VirtualCameraStatus(available=True, detail="OBS Virtual Camera backend is registered")


def registry_registration_present() -> bool:
    """Check the 64-bit OBS DirectShow CLSID without changing the registry."""

    try:
        import winreg
    except ImportError:
        return False
    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            rf"SOFTWARE\Classes\CLSID\{OBS_VIRTUALCAM_CLSID}",
            0,
            winreg.KEY_READ | getattr(winreg, "KEY_WOW64_64KEY", 0),
        ):
            return True
    except OSError:
        return False


def registered_driver_paths() -> tuple[str, ...]:
    """Return common OBS module paths for diagnostics only."""

    module = Path("data") / "obs-plugins" / "win-dshow" / "obs-virtualcam-module64.dll"
    candidates: list[Path] = []
    seen: set[str] = set()

    def add(path: Path) -> None:
        key = os.path.normcase(str(path))
        if key not in seen:
            seen.add(key)
            candidates.append(path)

    for variable in ("VIDEOCAM_OBS_STUDIO", "OBS_STUDIO_PATH"):
        value = os.environ.get(variable)
        if value:
            add(Path(value) / module)

    for variable in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)"):
        value = os.environ.get(variable)
        if value:
            add(Path(value) / "obs-studio" / module)

    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        add(Path(local_app_data) / "Programs" / "obs-studio" / module)

    return tuple(str(path) for path in candidates if path.is_file())
