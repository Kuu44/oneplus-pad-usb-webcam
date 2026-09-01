# VideoCam: a bounded USB camera bridge

## One-line summary

VideoCam turns the front camera of a tested OnePlus Pad OPD2203 into an OBS
Virtual Camera on Windows through a local, physical-USB path. The project
adds a wide native USB camera slate/equipment console, an optional local
preview, and notification-area continuity without duplicating the video engine.

This case study describes the public [Kuu44/oneplus-pad-usb-webcam
repository](https://github.com/Kuu44/oneplus-pad-usb-webcam). It does not claim
ownership beyond that public repository, broad Android support, or performance
results that were not measured.

## The problem

The user needed a tablet front camera to appear as a normal camera source on a
Windows PC. The desired path had to be direct, local, quick to start, and
useful with common desktop tools such as OBS. A script could prove the video
route, but it left connection state, device identity, stream state, and safe
stop behavior difficult to read at a glance.

## Constraints

- Release 1 supports exactly the tested OnePlus Pad model `OPD2203`.
- The public release is v1.0.1. Its native shell is 99,840 bytes with
  FileVersion/ProductVersion `1.0.1.0`.
- The tablet must use an authorized physical USB data connection with USB
  debugging enabled. TCP/IP ADB, Wi-Fi video, and LAN streaming are out of
  scope.
- Windows needs 64-bit CPython 3.12 for the pinned PyAV wheel and a separately
  installed and registered 64-bit OBS Virtual Camera driver.
- The source camera is the front Camera2 camera. The stream uses H.264 and the
  local pipeline publishes I420 frames.
- Low latency and low resource use are design goals. A short local preview
  A/B sample is recorded below, but it is not a general CPU, memory, latency,
  or power benchmark.
- The desktop app must expose state and controls without leaking the tablet's
  serial number or making a global ADB change.

## Architecture

```text
OnePlus Pad OPD2203 front Camera2 camera
    -> physical USB ADB
    -> pinned scrcpy 3.3.3 server and hardware H.264
    -> scoped ADB reverse mapping on 127.0.0.1
    -> incremental scrcpy packet parser
    -> PyAV / FFmpeg decode
    -> contiguous NumPy I420 frame
    -> one-frame latest-value queue
    -> pyvirtualcam OBS Virtual Camera
    \-> optional 320x180 BGRA32 sample
        -> local named memory map
        -> native app preview (up to 4 fps)
```

The Python engine remains authoritative for device selection, ADB protocol
preflight, scrcpy startup, video parsing, decoding, frame delivery, reconnect
policy, and cleanup. The native app is a thin presentation and process-control
layer:

- `app/VideoCamApp.cs` is a native .NET Framework 4.8 WinForms shell.
- `src/videocam.py --status-json` supplies a serial-free status snapshot.
- `src/videocam.py --gui-json` emits strict version-1 JSON-lines state and
  stats and accepts only a version-1 JSON object with `command: "stop"`.
  Malformed, missing, fractional, boolean, and unsupported protocol versions
  are rejected.
- `scripts/Build-VideoCamApp.ps1` compiles the shell to
  `dist\VideoCam\VideoCam.exe` and runs the shell self-test.

The final verified shell is 99,840 bytes with FileVersion/ProductVersion
`1.0.1.0`. It deliberately reuses the repository's `runtime\.venv` and `src`
tree. That keeps the GUI small and avoids a second copy of the Python, scrcpy,
and FFmpeg stack. The v1.0.1 artifact is a release bundle, not a standalone
one-file executable: the user must run `Install.cmd` once and keep `runtime\`
and `src\` beside `dist\VideoCam\VideoCam.exe`.

## Reliability and safety decisions

The implementation treats a camera bridge as a resource-ownership problem as
well as a video problem:

- ADB discovery accepts one authorized physical USB device and verifies the
  `OPD2203` model.
- The local ADB endpoint is checked before each relevant operation. VideoCam
  does not kill or replace an incompatible global ADB server.
- The encoder policy is fail-closed. The engine requires an explicit,
  allowlisted MediaTek hardware H.264 encoder and does not silently fall back
  to software or an unknown encoder.
- Each session owns one generated reverse mapping and one recorded server
  process. Cleanup checks process identity and the exact mapping before
  removing anything.
- A retained recovery file blocks a new start until the owned mapping and
  process can be verified. The UI surfaces this as `CLEANUP NEEDED` and points
  to `Stop-VideoCam.cmd` after the tablet is reconnected.
- A controller pipe reaching end-of-file cancels the engine session and closes
  its stream. A GUI crash or closed control pipe therefore does not intentionally
  orphan the ADB session or virtual camera.
- The native shell reads an optional 320 × 180 preview from a fixed-size,
  two-slot named memory map. Preview updates sample already-decoded frames at
  up to 4 fps and remain best effort; preview failure does not change the OBS
  camera path.
- A one-frame latest-value queue drops stale frames when the consumer is slow,
  which bounds queue growth. This is a design property, not a measured latency
  result.
- GUI status and errors redact serial and transport identity details.

## Product and interaction design

The selected interface follows the “USB camera slate” direction in
[`DESIGN.md`](../DESIGN.md): a wide graphite/gunmetal equipment console with an
immersive dark title bar, a brand/status/Settings header, a warm signal panel,
and one clear Device → Front Camera → OBS Camera path. It uses flat native
controls rather than a dashboard of equal cards.

The first viewport shows:

- a written connection state and a semantic status indicator;
- three cream route modules for Device → Front Camera → OBS Virtual Camera;
- a full right-side Actions rail, lower Signal and Preview bays, an About rail,
  and Help/About anchors in the footer;
- the safe device name, source camera, output camera, transport, format, and
  session state;
- a local-only 320 × 180 preview with a written preview status;
- decoded and dropped frame counters;
- Start camera, Stop camera, and Refresh actions;
- notification-area access to Show, Start camera, Stop camera, Options, and Exit;
- an actionable message area for USB, OBS, and recovery guidance.

Every state has text as well as color. `Enter` activates Start or Stop, and
`Ctrl+R` refreshes status. Start is safety orange only after a current verified,
connected, cleanup-safe idle status. When disconnected or otherwise unsafe, it
is dark, muted, disabled, and unfocusable. The form follows Windows display
scaling and keeps the recovery action explicit. Minimize hides the form in the
notification area by default while leaving the bridge active; the window X and
tray Exit share the cleanup-confirming shutdown path.

## v1.0.1 release usage

The v1.0.1 release bundle is available from
<https://github.com/Kuu44/oneplus-pad-usb-webcam/releases/tag/v1.0.1>. Download
and extract it, run `Install.cmd` once, then open
`dist\VideoCam\VideoCam.exe`. This is a release bundle, not a standalone
one-file executable; `runtime\` and `src\` must remain beside the executable.

## Evidence

| Evidence | What it proves | Boundary |
| --- | --- | --- |
| Physical USB OPD2203 engine run | ADB detected the tablet; `--probe` decoded one 1920×1080 H.264 frame to I420 with zero dropped frames. | Smoke proof only; not a latency or resource benchmark. |
| OBS capture | FFmpeg opened `OBS Virtual Camera` at 1920×1080/30 and captured one frame. | Verifies the OBS backend path, not every future app launch. |
| Offline test suite | 125 tests passed for the engine, lifecycle safety, preview transport, strict GUI protocol, output-pipe failure cleanup, and EOF cancellation; the native shell's separate self-test also passed. | Tests do not simulate a physical tablet or the OBS driver. |
| Native build | The Windows build produced the verified 99,840-byte `VideoCam.exe` with FileVersion/ProductVersion `1.0.1.0`. | The artifact still relies on the repository runtime and source. |
| Native self-test | `VideoCam.exe --self-test` completed successfully. | Covers root discovery and protocol fixtures, not a physical stream. |
| Prior native GUI physical run | The exact app reached `STREAMING` with the physical tablet; its live 320 × 180 preview displayed the front-camera input, and the user manually confirmed Start and Stop. A camera-consumer smoke capture opened `OBS Virtual Camera` at 1920 × 1080/30. | Preserved acceptance proof for the tested setup; not a long-duration or cross-device benchmark, and not proof that the redesigned/fixed build was physically streamed in this pass. |
| Preview overhead sample | One short local A/B run measured about 20.6% of one CPU core and 90.7 MiB working set with preview enabled, versus about 18.4% and 85.9 MiB with preview disabled. | Observed delta was about +2.2 percentage points of one core and +4.8 MiB; one local sample, not a general performance guarantee. |
| Selected slate-console visual review | The redesigned wide equipment-console render follows the documented dark title bar, route modules, Actions rail, Signal/Preview bays, About rail, Help/About footer, and accessibility rules. | Visual composition evidence only; the render was not physically streamed. |

The engine smoke proof and the native GUI build/self-test are intentionally
separate claims. The prior GUI Start path was physically exercised on the tested
tablet and displayed a fresh preview frame; the user also confirmed the GUI
Stop action. The redesigned/fixed build has visual review evidence but has not
been physically streamed in this pass. The app's Stop and window-close paths use bounded waits for
known engine and cleanup helper processes, drain their redirected pipes, and
require cleanup-confirming state before automatic close. A timeout produces a
recovery warning; it does not authorize killing an unknown process or changing
global ADB state. If a close-state change invalidates an in-flight final status
poll, the app reruns that final check exactly once. Cleanup timeout state is
remembered and carried into later Close decisions until safe cleanup is
confirmed.

## Tradeoffs

### Narrow support versus a predictable path

OPD2203-only support makes identity checks and encoder policy honest. It avoids
pretending that every Android vendor exposes the same Camera2, encoder, and
USB behavior. The cost is obvious: other tablets are rejected until they are
separately tested and intentionally supported.

### Tiny native shell versus a self-contained installer

The native .NET Framework shell starts with little GUI overhead and reuses the
already-installed engine. The cost is packaging friction. Users need the
Python runtime and source tree, and the project does not yet ship a single
portable installer.

### Scoped cleanup versus aggressive recovery

VideoCam may leave a recovery state when it cannot prove ownership after a
disconnect. That is slower than killing processes and resetting ADB, but it
prevents the tool from disrupting another Android client or deleting an
unrelated mapping.

### One-frame queue versus buffering

The latest-value queue favors freshness over replay. Frames can be dropped
when the consumer falls behind, but an unbounded buffer cannot silently turn a
camera into a delayed recording.

### Optional preview versus the direct camera path

The preview is a bounded diagnostic branch from already-decoded frames. It is
limited to 320 × 180 and up to 4 fps, and crosses a local named memory map so
the native shell does not duplicate ADB, scrcpy, or H.264 work. The short local
A/B sample showed a small observed overhead, but it is not enough to claim a
stable performance number across hosts.

## SuperDisplay investigation

The installed SuperDisplay 1.2.2 client bundles ADB 1.0.40 (protocol 40), while
VideoCam and Iriun use protocol-41 ADB clients. Local logs show SuperDisplay
reporting a protocol mismatch and attempting to kill the shared server. A
single compatible ADB server could multiplex VideoCam's reverse mapping and
SuperDisplay's forward mapping in principle; the current client behavior makes
that shared-server arrangement unstable.

The safe ranking is: use a vendor-supported protocol-41 SuperDisplay update
with AOAP disabled; investigate official USB tethering/RNDIS plus ADB as
separate transports; use an OEM-exposed accessory+ADB composite mode only if
the tablet officially provides it; reject two ADB servers and driver/binary
hacks; or use the practical fallback of SuperDisplay over Wi-Fi and VideoCam
over USB. See the full evidence and sources in
[`SUPERDISPLAY-USB-COEXISTENCE.md`](SUPERDISPLAY-USB-COEXISTENCE.md).

## What remains unverified

- Sustained SuperDisplay + VideoCam same-cable operation with a vendor-updated
  SuperDisplay client.
- USB tethering/RNDIS availability on this OnePlus Pad firmware.
- Support for any tablet other than the tested OPD2203.
- Quantified startup time, end-to-end latency, sustained CPU and memory use,
  thermal behavior, and long-duration drop rate. The preview A/B numbers above
  are one short local sample only.
- A single-file installer or a build that carries the Python runtime.
