# Product

<!-- impeccable:product-schema 1 -->

## Platform

windows

## Users

The primary user is a Windows user with a OnePlus Pad OPD2203 who wants to use
the tablet's front camera as an OBS Virtual Camera through a physical USB
connection. The user needs a quick, low-overhead local workflow with clear
connection, stream, and recovery state.

## Product Purpose

VideoCam provides a native Windows GUI and `.exe` for starting and monitoring
the OPD2203 front-camera bridge. It publishes the camera as OBS Virtual Camera
over a physical USB path, with minimal latency and resource use as design goals.
The v1.0.1 GUI is a wide USB camera slate/equipment console with an immersive
dark title bar, brand/status/Settings header, three route modules, a right
Actions rail, lower Signal and Preview bays, an About rail, and Help/About
footer anchors. It also provides an optional local 320×180 preview sampled at
up to 4 fps and can minimize to the Windows notification area while leaving an
active camera session running. Success means that the user can identify the
authorized tablet, select and start the front-camera stream, see its state and
errors, and stop it safely.

## Positioning

VideoCam is a narrow, device-specific Windows USB bridge, not a general Android
camera product. Its tested mechanism is Camera2 on the OnePlus Pad, scrcpy
H.264 over physical USB ADB, local PyAV decoding, contiguous NumPy I420 frames,
and the pyvirtualcam OBS Virtual Camera backend. The product's position is an
honest, fail-closed OPD2203 workflow with bounded local processing rather than
generic Android, Wi-Fi, or screen-mirroring coverage.

## Operating Context

The product runs on Windows 10/11 x64 and targets 64-bit CPython 3.12 through
the installed local runtime. The user connects one authorized OnePlus Pad
OPD2203 with a physical USB data cable and USB debugging enabled. OBS Studio's
Virtual Camera driver is a separately installed and registered Windows
component; OBS does not need to be open for VideoCam to remain useful for
connection, device, stream, and diagnostic status. The GUI is packaged as a
native `.exe` and reuses the installed local runtime. The final v1.0.1 native
shell is 99,840 bytes with FileVersion/ProductVersion 1.0.1.0.

## v1.0.1 Release usage

The v1.0.1 release bundle is available from
<https://github.com/Kuu44/oneplus-pad-usb-webcam/releases/tag/v1.0.1>. Download
and extract it, run `Install.cmd` once, then open
`dist\VideoCam\VideoCam.exe`. This is a release bundle, not a standalone
one-file executable; `runtime\` and `src\` must remain beside the executable.

## Capabilities and Constraints

- Show connection state, a safe device name and model without a serial number,
  the front-camera name, OBS camera name and registration state, stream
  settings and status, errors, and explicit start/stop controls.
- Show an optional local 320×180 preview at up to 4 fps through a bounded named
  memory-map channel. Preview failure must not stop or alter the OBS camera
  path, and the preview must not create a second camera stream.
- Use the selected wide equipment-console hierarchy: brand/status/Settings
  header, Device -> Front Camera -> OBS Virtual Camera route modules, right
  Actions rail, lower Signal/Preview bays, About rail, Help/About footer, and
  immersive dark title bar.
- Keep the active bridge available from the notification area. The tray menu
  exposes status, Show VideoCam, Start camera, Stop camera, Options, and Exit. Minimize and
  tray Exit use the same cleanup-confirming lifecycle as the window X.
- Keep Start's visual state truthful: a verified connected-and-idle session
  uses the safety-orange enabled treatment; status checks, transitions,
  streaming, and recovery use the neutral disabled treatment and remove focus
  from the action.
- Release 1 is locked to exactly one tested device model: OnePlus Pad
  `OPD2203`. Device selection remains physical USB ADB only. The product must
  not claim broad Android support.
- Preserve the existing Python engine as authoritative: protocol-41 ADB
  preflight, fail-closed MediaTek hardware H.264 encoder selection, a one-frame
  latest-value queue, scoped process and reverse-mapping cleanup, and no global
  ADB reset.
- The native GUI accepts only strict protocol version 1 status and event JSON:
  missing, fractional, non-integer, or unsupported versions fail closed.
- Status and recovery work uses bounded waits and scoped helpers. On window
  close, the GUI cooperatively stops an active engine and completes only after
  terminal cleanup and a safe status are confirmed; otherwise it blocks close
  and gives the user an explicit recovery choice. The status query, scoped
  recovery, and process/pipe waits have finite time limits.
- Keep the app useful when OBS is not open by exposing local diagnostics and
  stream state independently from OBS availability.
- If a stale recovery state exists, it must be surfaced, handled, and
  recoverable. It must not be hidden or removed by an unscoped cleanup action.
- Cleanup failures are remembered by the GUI and retained session state stays
  visible until scoped cleanup succeeds. A remembered failure blocks a new
  Start and requires the documented reconnect-and-cleanup recovery path.
- SuperDisplay coexistence is not a release 1 compatibility promise. Research
  found that the installed SuperDisplay client uses ADB 1.0.40 while the
  shared local ADB server used by VideoCam and Iriun is protocol 41; the older
  client can kill and restart that shared server. Stable same-cable ADB
  coexistence therefore requires a vendor-supported SuperDisplay client
  update, or a separate network transport such as USB tethering. The supported
  release 1 fallback is SuperDisplay over Wi-Fi and VideoCam over USB.

## Brand Commitments

- The product name is **VideoCam**.
- The voice is technical, calm, and direct.
- Claims must stay grounded in observed behavior. Do not invent performance
  metrics, compatibility, adoption, or other proof.

## Evidence on Hand

- The current source and offline verification record contains 125 passing tests.
- A connected physical-tablet session was verified in this session: ADB saw the
  OPD2203 over physical USB, VideoCam decoded one 1920x1080 H.264 frame into
  I420 with zero drops, and FFmpeg captured one frame from OBS Virtual Camera
  at 1920x1080/30. This is a smoke proof, not a latency or resource benchmark.
- The exact native Windows app reached `STREAMING` with the physical tablet;
  its 320×180 preview displayed the front-camera input, and the user manually
  confirmed Start and Stop. This is acceptance evidence for the tested setup,
  not a long-duration benchmark.
- The final native Windows build produced `dist\VideoCam\VideoCam.exe` at
  99,840 bytes with FileVersion/ProductVersion 1.0.1.0. This is the
  application shell; the installed Python runtime remains a separate
  dependency.
- The selected slate-console render was reviewed as a visual artifact. The
  redesigned/fixed build has not been physically streamed in this pass, so the
  prior camera and preview evidence does not establish physical streaming for
  this build.
- The final audit found no retained recovery state. If one appears in a later
  session, the conditional recovery behavior above applies.
- One short local A/B sample measured about 20.6% of one CPU core and 90.7 MiB
  working set with preview enabled, versus about 18.4% and 85.9 MiB with
  preview disabled. The observed delta was about +2.2 percentage points of one
  core and +4.8 MiB. This sample is directional, not a general performance
  guarantee.
- The public source repository is
  [Kuu44/oneplus-pad-usb-webcam](https://github.com/Kuu44/oneplus-pad-usb-webcam).
- The evidence does not provide a latency benchmark or a sustained resource,
  thermal, or long-duration drop-rate benchmark. Future work must not present
  the short A/B sample as a completed general performance result.

## Product Principles

- Prefer a direct physical-USB path with bounded local work.
- Fail closed when device identity, transport protocol, encoder policy, or
  cleanup ownership cannot be verified.
- Make connection, stream, OBS, error, and recovery state visible and
  actionable.
- Keep the supported scope honest: OPD2203 in release 1, with no invented
  Android compatibility.
- Give the user explicit control over start, stop, and safe scoped cleanup.
- Keep optional preview work bounded and local so it cannot add a second camera
  path or hide an OBS failure.

## Accessibility & Inclusion

The GUI must be keyboard operable, maintain readable contrast, and never encode
state by color alone. It must respect Windows display scaling and remain usable
at supported Windows scaling settings.
