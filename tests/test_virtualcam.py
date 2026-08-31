from pathlib import Path


from src.virtualcam import registered_driver_paths


def test_registered_driver_paths_uses_portable_obs_install_root(tmp_path: Path, monkeypatch):
    program_files = tmp_path / "Program Files"
    module = program_files / "obs-studio" / "data" / "obs-plugins" / "win-dshow" / "obs-virtualcam-module64.dll"
    module.parent.mkdir(parents=True)
    module.write_bytes(b"module")

    monkeypatch.delenv("VIDEOCAM_OBS_STUDIO", raising=False)
    monkeypatch.delenv("OBS_STUDIO_PATH", raising=False)
    monkeypatch.setenv("ProgramFiles", str(program_files))
    monkeypatch.delenv("ProgramW6432", raising=False)
    monkeypatch.delenv("ProgramFiles(x86)", raising=False)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)

    assert registered_driver_paths() == (str(module),)


def test_registered_driver_paths_accepts_explicit_obs_root_override(tmp_path: Path, monkeypatch):
    obs_root = tmp_path / "OBS"
    module = obs_root / "data" / "obs-plugins" / "win-dshow" / "obs-virtualcam-module64.dll"
    module.parent.mkdir(parents=True)
    module.write_bytes(b"module")

    monkeypatch.setenv("VIDEOCAM_OBS_STUDIO", str(obs_root))
    monkeypatch.setenv("ProgramFiles", str(tmp_path / "missing-program-files"))
    monkeypatch.delenv("ProgramW6432", raising=False)
    monkeypatch.delenv("ProgramFiles(x86)", raising=False)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)

    assert registered_driver_paths() == (str(module),)
