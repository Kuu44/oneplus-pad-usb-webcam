# Third-party metadata

VideoCam downloads and verifies these upstream components at install time.
The exact URLs, versions, and SHA-256 values are recorded in
`requirements.lock` and `scripts/Install-VideoCam.ps1`.

| Component | Version | Upstream license | Use |
| --- | --- | --- | --- |
| scrcpy | 3.3.3 | Apache License 2.0 | Official Android Camera2 server and USB ADB binaries |
| PyAV | 15.0.0 | BSD 3-Clause | FFmpeg H.264 decode |
| NumPy | 2.2.6 | BSD 3-Clause | Contiguous I420 frame buffers |
| pyvirtualcam | 0.14.0 | GNU General Public License v2 (GPLv2) | Windows OBS Virtual Camera backend |

The scrcpy archive contains its own upstream notices. VideoCam does not modify
the Android server or ship a custom APK. OBS remains a separately installed
system component; VideoCam never elevates to register its driver.
