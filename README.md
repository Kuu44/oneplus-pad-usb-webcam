# VideoCam: OnePlus Pad Camera to OBS Virtual Camera

![VideoCam USB camera slate interface reference](docs/assets/videocam-slate-reference.png)

VideoCam is a small Windows USB camera bridge for the **front camera of a
OnePlus Pad OPD2203**. It turns the tablet into a local `OBS Virtual Camera`
by sending Camera2 H.264 video over physical USB ADB, decoding it on the PC,
and publishing I420 frames through the pyvirtualcam OBS backend.

The repository now includes a native Windows control app. The app keeps the
operator-facing surface small and quick while reusing the existing Python
camera engine, so the video path has one implementation and one set of safety
checks. It can also show an optional small local preview and can remain in the
Windows notification area while the camera stays active. This is still a
narrow bridge for one tested tablet model, not a general Android camera
solution. It does not build an Android APK, mirror the tablet screen, use
Wi-Fi, or expose a LAN video service.

## Windows app

The v1.0.1 Windows release bundle is the recommended way to run VideoCam.
Download it from
<https://github.com/Kuu44/oneplus-pad-usb-webcam/releases/tag/v1.0.1>, extract
it, open a terminal in the extracted directory, and run:

```powershell
Install.cmd
.\dist\VideoCam\VideoCam.exe
```

Run `Install.cmd` once before opening the app. This is a release bundle, not a
standalone one-file executable: keep `runtime\` and `src\` beside
`dist\VideoCam\VideoCam.exe`. The final native .NET Framework 4.8 WinForms
shell is **99,840 bytes** with FileVersion/ProductVersion **1.0.1.0**.

The v1.0.1 patch contains six focused native-shell fixes: strict status
validation; cleanup-memory recovery after a verified safe status; focused Enter
behavior that activates only the enabled action with focus; Start gating while
a status poll is active; truthful Refresh state while status or session work is
in flight; and disposal of temporary GDI brushes. The redesigned/fixed build
was not physically streamed in this pass; the physical run described below is
prior acceptance evidence for the tested setup.

For a source checkout, run `Install.cmd`, build with
`powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\Build-VideoCamApp.ps1`,
then open `dist\VideoCam\VideoCam.exe`.

The selected interface is a wide USB camera slate/equipment console with an
immersive dark title bar. It shows:

- a brand, written status, and Settings header with connection state labels such
  as `CONNECTED`, `STREAMING`, `WAITING FOR USB`, and `CLEANUP NEEDED`;
- three route modules that make the `Device -> Front Camera -> OBS Virtual
  Camera` path explicit;
- a full right-side Actions rail, lower Signal and Preview bays, an About rail,
  and Help/About anchors in the footer;
- the safe device name `OnePlus Pad OPD2203` without displaying the tablet
  serial number;
- source camera `Front camera (Camera2)` and output camera `OBS Virtual Camera`;
- USB/ADB transport, 1920×1080 / 30 fps / H.264 format, session state, and
  decoded/dropped frame counters;
- an optional **320×180 live preview sampled at up to 4 fps**. The preview is
  local to this PC, uses a small named memory map, and does not create a second
  camera stream;
- `Start camera`, `Stop camera`, and `Refresh` controls;
- a notification-area menu with status, **Show VideoCam**, **Start camera** or
  **Stop camera**, **Options…**, and **Exit**.

`Enter` activates the focused enabled action, and `Ctrl+R` refreshes device
status. Start is safety orange only after a current verified connected,
cleanup-safe idle status. When disconnected or otherwise unsafe, Start is dark,
muted, disabled, and unfocusable. Refresh is enabled only while the app is idle;
it stays disabled during status checks and session changes. Stop sends a strict
version-1 cooperative command to the engine. The app waits for
the terminal cleanup report, observes the known engine process exit, and runs
a final status check before it treats the session as idle. If a USB disconnect
leaves the owned process or reverse mapping unverifiable, the app keeps the
recovery state, disables Start, and tells you to reconnect the tablet and run
`Stop-VideoCam.cmd`. Closing the window while a session is active follows the
same cleanup-confirming path; a bounded wait that cannot prove cleanup leaves
an explicit warning instead of silently closing. The app never performs global
ADB cleanup. If an in-flight final status poll is invalidated by a close-state
change, the app reruns that final check exactly once before deciding whether
automatic close is safe. A cleanup timeout is remembered and carried into later
Close decisions until safe cleanup is confirmed.

The Start action now mirrors its real state. While the tablet status is still
being checked, the engine is transitioning, or cleanup is unresolved, the
button uses the neutral disabled treatment and cannot receive keyboard focus.
After a verified connected-and-idle status, it becomes safety orange, receives
focus, and the message reads `READY — click Start camera`. This keeps the
button's color, enabled state, and actionability aligned.

With **Minimize to notification area** enabled (the default), minimizing hides
the window from the taskbar but leaves the camera bridge running. Double-click
the tray icon or choose **Show VideoCam** to restore it. The window X and tray
**Exit** both use the cleanup-confirming shutdown path; they do not bypass
cleanup checks. **Options…** can change the minimize behavior and can enable or
disable the preview while the camera is idle. Preview changes apply on the next
Start.

The command-line wrappers remain available for diagnostics and for systems
that do not need the GUI. See [Diagnostics and options](#diagnostics-and-options)
and [Safety and privacy boundaries](#safety-and-privacy-boundaries).

## What it does

The normal path is:

```text
OnePlus Pad Camera2
    -> USB ADB and scrcpy 3.3.3 hardware H.264
    -> scoped ADB reverse mapping on 127.0.0.1
    -> incremental scrcpy parser
    -> PyAV/FFmpeg H.264 decode
    -> contiguous NumPy I420 frame
    -> one-frame latest-value queue
    -> pyvirtualcam OBS backend
    \-> optional 320x180 BGRA32 sample
        -> local named memory map
        -> native app preview (up to 4 fps)
```

The default camera request is 1920x1080 at 30 frames per second. Width,
height, frame rate, and bitrate can be changed with the command-line options,
but the device, front-facing camera, H.264 codec, and hardware-encoder policy
are fixed.

## Quick start

### Requirements

- Windows with 64-bit CPython 3.12. The installer uses the `py` launcher when
  available and requires a 64-bit interpreter because the pinned PyAV wheel is
  for CPython 3.12 x64.
- .NET Framework 4.8 for the native WinForms shell. The build uses the
  Windows-installed framework compiler and does not download a GUI runtime.
- `curl.exe` for the first install. Windows 10/11 normally includes it.
- A OnePlus Pad OPD2203 with Developer options and USB debugging enabled.
- A USB data cable. TCP/IP ADB serials are intentionally rejected.
- OBS Studio with its 64-bit Virtual Camera module installed and registered.

### Install

Open a terminal in the repository directory and run:

```powershell
Install.cmd
```

The installer downloads only the pinned scrcpy archive and Python wheels,
checks every SHA-256 value before use, and stores the local runtime under
`runtime/`. The first run needs network access. A later run can reuse the
verified downloads and install the wheels offline. The installer does not
start OBS, elevate, register a driver, or stop the global ADB server.

### Check OBS once

Run the read-only check before the first camera session:

```powershell
Check-OBSVirtualCamera.cmd
```

The check reads the 64-bit DirectShow registration. When registration is
present, it opens then closes the pyvirtualcam backend without sending a frame
or starting OBS. If registration is missing, use the `virtualcam-install.bat`
supplied by the OBS installation as a separate, administrator-approved action.
Then run the check again.

### Start and stop

Unlock the tablet and accept its USB debugging prompt, then run:

```powershell
# GUI path (after building the native shell)
.\dist\VideoCam\VideoCam.exe

# CLI path
VideoCam.cmd
```

The GUI waits for exactly one authorized physical USB ADB device, verifies
that its model is `OPD2203`, probes an explicit MediaTek hardware H.264
encoder, and starts the front Camera2 stream when you select **Start camera**.
Select **Stop** to send the cooperative stop command and clean up the owned
reverse mapping. The optional preview consumes already-decoded frames through
a latest-value local channel and is isolated from the OBS path if preview
access fails. Use **Refresh** to query connection and recovery status without
starting a stream.

The CLI waits for the same device and starts the same engine. Press `Ctrl+C`
to stop. By default, a dropped USB transport is cleaned up and the process
waits for a safe reconnection. Use `--no-reconnect` to exit after the first
disconnect.

If a session leaves recovery state behind, run:

```powershell
Stop-VideoCam.cmd
```

That command removes only the reverse mapping and process recorded by
VideoCam. It never performs global ADB cleanup.

## Diagnostics and options

These commands are useful when setting up or investigating a session:

```powershell
VideoCam.cmd --probe
VideoCam.cmd --probe --width 1280 --height 720 --fps 30
VideoCam.cmd --check-virtualcam
VideoCam.cmd --status-json
VideoCam.cmd --adb "C:/path/to/adb.exe"
VideoCam.cmd --server "C:/path/to/scrcpy-server"
VideoCam.cmd --wait-seconds 30
VideoCam.cmd --no-reconnect
```

`--probe` starts the real tablet stream, receives and decodes the first real
H.264 frame, and exits without constructing the OBS virtual-camera backend.
It is the right diagnostic when OBS registration is not ready. It still
requires the tablet, USB debugging, the pinned scrcpy runtime, and an
approved hardware encoder.

`--check-virtualcam` is equivalent to the wrapper check. `--adb` supplies an
explicit `adb.exe`; `--server` supplies the pinned `scrcpy-server` file and
still requires its hash to match. `--wait-seconds 0` (the default) waits
indefinitely for a device. `--bitrate` sets the H.264 bitrate in bits per
second. The GUI's **Show live preview** option controls the optional preview;
the engine's `--no-preview` switch disables that branch for GUI-mode runs.

`--status-json` prints one serial-free JSON status line for the desktop app or
other local tooling. `--gui-json` is the app's JSON-lines engine mode. Status
and event objects use a strict integer `version` value of `1`; the control pipe
accepts only a version-1 JSON object with `command: "stop"` and rejects
malformed, missing, fractional, boolean, or unsupported versions. If the
controller pipe reaches end-of-file, the engine cancels the session and closes
its stream so a crashed or closed GUI does not orphan ADB or the virtual
camera. The native shell owns the presentation and delegates device, stream,
and cleanup decisions to this engine boundary.

### ADB resolution

Unless overridden, VideoCam prefers its verified copy at
`runtime/scrcpy/adb.exe`. The complete resolution order is:

1. `--adb`.
2. The `VIDEOCAM_ADB` environment variable.
3. The installed `runtime/scrcpy/adb.exe`.
4. An SDK under `ANDROID_HOME` or `ANDROID_SDK_ROOT`.
5. Common Windows Android SDK and Unity Hub locations below
   `LOCALAPPDATA`, `ProgramW6432`, `ProgramFiles`, or `ProgramFiles(x86)`.
6. A project-local `adb.exe`.
7. An `adb.exe` found on `PATH`.

The standard ADB server endpoint is `127.0.0.1:5037`. Before every ADB or
scrcpy subprocess, VideoCam performs a read-only smart-socket protocol check.
A compatible protocol-41 server is reused. An incompatible, malformed, or
untrusted listener is never stopped or replaced; close the Android tool or
ADB daemon that owns it and retry.

For a non-standard OBS installation, set `VIDEOCAM_OBS_STUDIO` or
`OBS_STUDIO_PATH` to its installation root before running the diagnostic. The
registry check remains authoritative.

## Related project notes

- [SuperDisplay USB coexistence research](docs/SUPERDISPLAY-USB-COEXISTENCE.md)
  explains why the installed SuperDisplay client is not currently a stable
  same-cable companion and ranks safe experiments and fallbacks.
- [Portfolio case study](docs/PORTFOLIO-CASE-STUDY.md) records the problem,
  architecture, safety decisions, evidence, tradeoffs, and open validation
  work.
- [Interview pack](docs/INTERVIEW-PACK.md) contains a short pitch,
  walkthrough, technical questions, and an evidence checklist.

## Safety and privacy boundaries

VideoCam is designed to keep the data path local and scoped:

- The tablet connection is physical USB ADB only. Serial values are not
  included in error messages or logs.
- The only video listener is a loopback socket on `127.0.0.1`. One session
  creates one ADB reverse mapping with a generated `scrcpy_` socket name and
  removes that exact mapping during normal teardown or `--stop`.
- The scrcpy server runs with video enabled, audio disabled, control disabled,
  and device metadata disabled. No screen/window capture or Android APK is
  involved.
- ADB commands use port 5037 and never stop or replace the global ADB server.
- A recovery file at `runtime/videocam-session.json` records the owned process,
  mapping, local port, serial, ADB path, and process identity. It is used to
  make cleanup recoverable and is ignored by Git. If process identity or the
  exact mapping cannot be verified, cleanup fails closed and retains the state.
- The installer verifies the pinned archive and wheel hashes before extraction
  or installation. No credentials or hosted runtime service are required.

### Fail-closed encoder policy

Before opening the camera stream, VideoCam asks the same pinned official
scrcpy client for the tablet's H.264 encoder list. It accepts only one
allowlisted MediaTek vendor name beginning with `c2.mtk.` or `omx.mtk.` and an
explicit `(hw)` status. Software, hybrid, unknown, missing, conflicting, and
ambiguous results stop the session. An official scrcpy alias is accepted only
when its canonical target is also present and verified as hardware. VideoCam
never uses scrcpy's implicit default encoder or falls back to Android, Google,
software, or unknown encoders.

## Pinned components

The installer uses these exact artifacts. The hashes are also recorded in
`requirements.lock` and `scripts/Install-VideoCam.ps1`; keep all three records
consistent when reviewing a dependency update.

| Artifact | Origin | SHA-256 |
| --- | --- | --- |
| `scrcpy-win64-v3.3.3.zip` | [official Genymobile release](https://github.com/Genymobile/scrcpy/releases/tag/v3.3.3) | `4b458d33d0436688c69875cd267cae6fa8be08aa3c17772edf3a940a3dc4b17e` |
| `scrcpy.exe` member used for encoder attestation | [official Genymobile release](https://github.com/Genymobile/scrcpy/releases/tag/v3.3.3) | `0dddd69d062c112034c17e685cfa6f9d160938483ae6a318e163b87dd6c94575` |
| `scrcpy-server` member extracted from that archive | [official Genymobile release](https://github.com/Genymobile/scrcpy/releases/tag/v3.3.3) | `7e70323ba7f259649dd4acce97ac4fefbae8102b2c6d91e2e7be613fd5354be0` |
| `av` 15.0.0, CPython 3.12 x64 | [PyPI](https://pypi.org/project/av/15.0.0/) | `383f1b57520d790069d85fc75f43cfa32fca07f5fb3fb842be37bd596638602c` |
| `numpy` 2.2.6, CPython 3.12 x64 | [PyPI](https://pypi.org/project/numpy/2.2.6/) | `c1f9540be57940698ed329904db803cf7a402f3fc200bfe599334c9bd84a40b2` |
| `pyvirtualcam` 0.14.0, CPython 3.12 x64 | [PyPI](https://pypi.org/project/pyvirtualcam/0.14.0/) | `7191e7ed01494962b263e5b2f044b7bf15de19b7d2213d67595adcdc8cd5a1f5` |

## Architecture

The Python package is intentionally small:

- `src/devices.py` parses ADB output, enforces the USB-only `OPD2203` device
  policy, resolves `adb.exe`, and checks the local ADB protocol.
- `src/encoders.py` parses official scrcpy output and selects one explicit
  MediaTek hardware H.264 encoder.
- `src/session.py` pushes the pinned server, creates the scoped reverse
  mapping, starts the server, records recovery state, and performs identity-
  checked cleanup.
- `src/protocol.py` incrementally parses scrcpy's big-endian video header and
  packet framing. It rejects unsupported codecs, invalid dimensions, empty
  payloads, oversized packets, and truncated end-of-stream data.
- `src/decoder.py` decodes H.264 with PyAV and converts frames to contiguous
  I420 NumPy arrays.
- `src/frames.py` keeps one pending frame. A slow consumer drops an older frame
  instead of building latency.
- `src/virtualcam.py` is the OBS registration and pyvirtualcam backend boundary.
- `src/videocam.py` owns the CLI, reader thread, reconnect policy, and probe
  mode, plus the serial-free status and JSON-lines control protocol used by
  the desktop shell. The protocol is strict version 1, and controller-pipe
  EOF cancels the engine session.
- `app/VideoCamApp.cs` is the native .NET Framework 4.8 WinForms shell. It
  renders the status surface, starts and stops the Python engine, and keeps
  process output from exposing ADB identity details. It uses bounded waits for
  the known engine/recovery child and its redirected output before deciding
  whether shutdown is confirmed. It also owns the 320×180 preview reader and
  the notification-area menu; the preview is best effort and never changes the
  OBS camera path.
- `src/preview.py` samples already-decoded frames into a fixed-size, two-slot
  named memory map. The 4-fps branch is optional, bounded, and independent of
  the latest-value I420 queue used by OBS.
- `scripts/Build-VideoCamApp.ps1` compiles the shell to
  `dist\VideoCam\VideoCam.exe` and runs its offline self-test. It does not
  bundle Python, scrcpy, or OBS.

## Troubleshooting

**VideoCam is not installed.** Run `Install.cmd` from the repository root.
Confirm that 64-bit CPython 3.12 and `curl.exe` are available. Do not mix a
different Python interpreter with the pinned runtime.

**ADB is missing or the install hash check fails.** Re-run `Install.cmd` and
let it repair the ignored `runtime/` directory. You can provide a known-good
`adb.exe` with `--adb` or `VIDEOCAM_ADB`.

**The ADB server protocol is incompatible or malformed.** VideoCam deliberately
does not kill or replace that listener. Close the Android tool or ADB daemon
that owns `127.0.0.1:5037`, then retry. No ADB server mutation was attempted.

**No authorized physical USB ADB device is found.** Use a USB data cable,
unlock the tablet, enable USB debugging, and accept the tablet's authorization
prompt. Close other Android tools that may own the USB transport.

**The device is unauthorized or offline.** Revoke and accept the USB debugging
prompt again, reconnect the cable, and retry. The default reconnect loop only
retries the safe no-device and transient-offline cases.

**TCP/IP ADB or multiple devices are reported.** VideoCam intentionally
rejects `host:port` serials and more than one authorized USB device. Disconnect
other Android devices and use a physical USB connection.

**The model is not `OPD2203`, or the model cannot be verified.** Connect the
OnePlus Pad OPD2203 and ensure USB debugging is authorized. VideoCam does not
guess from an unverified model.

**The camera stream or scrcpy server exits.** Camera mode requires Android 12
or newer in the target environment. Check camera permission, close apps that
hold the camera, and keep USB debugging enabled.

**No approved MediaTek hardware H.264 encoder is found.** Reconnect the
tablet and retry. VideoCam requires an explicit `(hw)` result from one
allowlisted MediaTek naming family and will not silently fall back to a
software or ambiguous encoder.

**OBS Virtual Camera is not registered.** Run `Check-OBSVirtualCamera.cmd`.
If the module is installed but the 64-bit DirectShow registration is missing,
run the vendor `virtualcam-install.bat` as a separate administrator-approved
step, then repeat the read-only check. OBS itself does not need to be running.

**Cleanup leaves a retained state file.** Do not delete it by hand. Run
`Stop-VideoCam.cmd` so VideoCam can verify and remove only its recorded process
and reverse mapping. If verification fails, the state remains for a safe retry.

## Tests and verification status

Run the offline suite with the development interpreter:

```powershell
py -m pytest -q
```

The tests cover exact big-endian scrcpy framing, arbitrary TCP fragmentation,
clean and truncated end-of-stream handling, codec and size validation, USB-
only device selection, portable ADB/OBS discovery, latest-frame dropping,
scoped cleanup, process identity checks, and fail-closed MediaTek hardware
encoder selection. Offline tests do not simulate a physical tablet or OBS
driver.

The verification record is intentionally bounded:

- **Offline source verification:** 125 tests passed in the current
  verification run for the engine, lifecycle safety, preview transport, GUI
  protocol, and EOF cancellation. The native shell's own self-test also
  passed. The suite does not replace a physical tablet or OBS check.
- **Current engine smoke proof:** with the physical USB OnePlus Pad OPD2203
  connected, ADB detected the tablet, `--probe` decoded one 1920x1080 H.264
  frame into I420 with zero dropped frames, and FFmpeg opened `OBS Virtual
  Camera` at 1920x1080/30 and captured one frame. This is a smoke proof, not a
  latency or resource benchmark.
- **Native GUI artifact:** the build script produced the verified
  99,840-byte `dist\VideoCam\VideoCam.exe` with FileVersion/ProductVersion
  `1.0.1.0`, and its `--self-test` completed successfully. The native surface
  was reviewed against [`DESIGN.md`](DESIGN.md). The artifact remains a shell
  that reuses the installed runtime and source.
- **Prior GUI physical path:** with the tablet connected over physical USB, the
  exact native app reached `STREAMING`; its live 320×180 preview displayed the
  physical front-camera input, and the user manually confirmed Start and Stop.
  A camera-consumer smoke capture also opened `OBS Virtual Camera` at
  1920×1080/30. This is preserved acceptance proof for the tested setup, not a
  long-duration or cross-device benchmark. It does not prove that the selected
  redesigned/fixed build was physically streamed in this pass.
- **Selected slate-console render:** the redesigned wide equipment-console
  composition, dark title bar, route modules, Actions rail, Signal/Preview bays,
  About rail, and Help/About footer were reviewed visually. This render is not
  physical camera-stream evidence for the redesigned/fixed build.
- **Preview overhead sample:** in one short local A/B run, preview enabled
  measured about 20.6% of one CPU core and 90.7 MiB working set; preview
  disabled measured about 18.4% and 85.9 MiB. The observed delta was about
  **+2.2 percentage points of one core and +4.8 MiB**. Treat this as one local
  sample, not a general performance guarantee.

## Third-party notices and project licensing

See [`third_party/README.md`](third_party/README.md) for the upstream
components, versions, uses, and license notices. In summary:

| Component | Version | Upstream license | Use |
| --- | --- | --- | --- |
| scrcpy | 3.3.3 | Apache License 2.0 | Official Android Camera2 server and USB ADB binaries |
| PyAV | 15.0.0 | BSD 3-Clause | FFmpeg H.264 decode |
| NumPy | 2.2.6 | BSD 3-Clause | Contiguous I420 frame buffers |
| pyvirtualcam | 0.14.0 | GNU General Public License v2 (GPLv2) | Windows OBS Virtual Camera backend |

The scrcpy archive contains its own upstream notices. OBS is a separately
installed system component. This repository does **not** currently declare a
project license and does not grant a license by implication; no project
`LICENSE` file is included here.
