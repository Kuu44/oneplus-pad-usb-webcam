# VideoCam interview pack

This pack is an evidence-grounded way to explain the public
[Kuu44/oneplus-pad-usb-webcam](https://github.com/Kuu44/oneplus-pad-usb-webcam)
project. Keep the boundaries in the answers. Do not turn a tested OPD2203
bridge into a claim of universal Android support.

## 30-second pitch

“VideoCam turns a OnePlus Pad OPD2203 front camera into an OBS Virtual Camera
on Windows over physical USB. I kept the video engine in Python because it
already owns the scrcpy, H.264, PyAV, NumPy, and pyvirtualcam path, then added
a 99,840-byte native .NET Framework 4.8 WinForms shell, FileVersion/ProductVersion
1.0.1.0, and a wide USB camera slate with a brand/status/Settings header, route
modules, Actions rail, Signal/Preview bays, About rail, and Help/About footer.
The design is intentionally narrow and fail-closed: it checks the USB device
and hardware encoder, owns only its reverse mapping, redacts serials, and
refuses to guess when cleanup is not verifiable. Prior physical GUI evidence
includes a fresh 320 × 180 preview and user-confirmed Start/Stop; the
redesigned/fixed build was visually reviewed but not physically streamed in
this pass. The evidence
does not claim a general performance benchmark or a standalone one-file
executable.”

## Two-minute walkthrough

1. **State the user outcome.** “The tablet appears to Windows applications as
   `OBS Virtual Camera`, using the front camera and a USB cable.”
2. **Show the preconditions.** Run `Install.cmd`, connect one authorized
   OPD2203 with USB debugging enabled, and verify the separately installed OBS
   Virtual Camera registration with `Check-OBSVirtualCamera.cmd`.
3. **Use the v1.0.1 bundle.** Download the Windows bundle from
   <https://github.com/Kuu44/oneplus-pad-usb-webcam/releases/tag/v1.0.1>, extract
   it, run `Install.cmd` once, then open `dist\VideoCam\VideoCam.exe`. Explain
   that this is a release bundle, not a standalone one-file executable: keep
   `runtime\` and `src\` beside the executable.
   For a source checkout, build with
   `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\Build-VideoCamApp.ps1`.
4. **Read the first viewport.** Point to the immersive dark title bar, the
   brand/status/Settings header, the written connection status, `OnePlus Pad
   OPD2203`, `Front camera (Camera2)`, `OBS Virtual Camera`, and the
   `Device -> Front Camera -> OBS Virtual Camera` route modules. Then point to
   the right Actions rail, lower Signal and Preview bays, About rail,
   Help/About footer, `USB / ADB`, the 1920×1080 / 30 fps / H.264 format, session
   state, and decoded/dropped counters. Point out the local-only 320 × 180
   preview and its up-to-4-fps diagnostic label.
5. **Start the route.** Select **Start camera**. The Python engine verifies
   the physical device, checks the explicit MediaTek hardware encoder, pushes
   the pinned scrcpy server, decodes H.264, and opens the OBS backend.
6. **Explain freshness.** The one-frame latest-value queue drops an old frame
   when the consumer falls behind instead of accumulating an unbounded delay.
   The preview is a separate bounded branch from already-decoded frames; it
   does not create another camera stream.
7. **Stop safely.** Select **Stop camera**. The shell sends a strict version-1
   cooperative stop command and waits for the terminal cleanup report, known
   engine-process exit, and final status check to confirm that the owned
   process and reverse mapping are gone. If the identity check fails, the app
   surfaces `CLEANUP NEEDED` and directs the user to reconnect the tablet and
   run `Stop-VideoCam.cmd`.
8. **Show background behavior.** Minimize the window. With the default option,
   the form leaves the taskbar while the camera stays active. Use the tray menu
   to show the app, Start camera or Stop camera, open Options, or Exit. Explain that tray Exit
   and the window X both require cleanup confirmation.
9. **Close with the boundary.** “The prior proof covers the tested physical
   setup and a short local preview overhead sample. The selected slate render
   has visual review evidence, not physical-stream evidence. The release is a
   bundle, not a standalone one-file installer.”

## Technical deep-dive prompts and honest answers

### Why use a native shell over a Python GUI?

The shell provides a small native Windows surface and keeps idle GUI overhead
low. It does not duplicate the video pipeline. The Python engine remains the
single owner of ADB, scrcpy, decode, frame delivery, and cleanup. The native
shell reads the optional 320 × 180 preview through a fixed-size local named
memory map, samples at up to 4 fps, and keeps preview failure separate from
the OBS path. The shell also owns notification-area continuity while the
engine remains unchanged. It uses bounded waits for known engine/recovery
helper processes and their redirected pipes. If the controller pipe reaches
EOF, the engine cancels the session and closes its stream. The tradeoff is
that the executable needs the repository's installed runtime and source; it is
not self-contained.

### How does the native shell trust the engine protocol?

The shell accepts only strict protocol version 1. Status and event objects
must carry an integer `version: 1`. The control pipe accepts only a JSON object
with integer version 1 and `command: "stop"`; malformed, missing, fractional,
boolean, and unsupported versions are rejected. This keeps a future or
misconfigured engine from being mistaken for the current contract.

### Why is support limited to OPD2203?

The project has evidence for one model's Camera2 behavior, USB ADB path, and
MediaTek hardware encoder. The engine therefore verifies `OPD2203` and fails
closed for other or ambiguous devices. Broad Android support would require
separate device, camera, encoder, and transport tests.

### How does the app avoid leaking device identity?

The status schema and app display use a safe name and model. Serial values stay
inside the engine's scoped session operations and are not placed in GUI event
payloads or user-facing error messages. The app also suppresses raw engine
stderr because it can contain paths or ADB identity details.

### Why not kill and restart ADB when something is wrong?

ADB may be shared by other Android tools. VideoCam checks the standard local
endpoint and refuses incompatible or untrusted listeners. A global reset could
disrupt another client and would violate the ownership boundary.

### Why require an explicit hardware encoder?

The design target is a bounded USB camera path. A software or unknown encoder
could change CPU cost, latency, compatibility, and evidence. The allowlist
accepts only an explicit MediaTek hardware H.264 result and stops on ambiguity.

### How is cleanup made safe after a cable pull?

The session records its process identity, mapping name, local port, serial, and
ADB path in a recovery file. Cleanup verifies the recorded process and exact
mapping before removal. If verification cannot complete, state is retained and
the next start is blocked until the user reconnects and performs the scoped
cleanup action.

The same rule applies when the user closes the window. The app first requests
cooperative stop, waits within bounded known-child timeouts, drains its output
pipes, and runs a final status check. It closes automatically only after the
terminal cleanup report and safe idle status agree. If the window cannot prove
cleanup, it stays open long enough to show a warning and offers an explicit
close-anyway choice; it never kills an unknown process or resets global ADB. If
an in-flight final status poll becomes stale because the close state changes,
the app reruns that final check exactly once. A cleanup timeout is remembered
and carried into later Close decisions until safe cleanup is confirmed.

### What happens if the GUI crashes or its control pipe closes?

The engine treats controller-pipe end-of-file (EOF) as cancellation. It closes
the camera stream and performs its normal cleanup path rather than waiting
forever for a stop command that can no longer arrive. This is separate from
the app's cleanup-confirming close checks.

### Why use a latest-value queue?

A camera preview should favor current frames over replaying old frames. One
pending frame bounds memory and prevents a slow OBS consumer from creating an
unbounded queue. It may drop frames; no claim is made about a numeric latency
improvement until measured. The optional UI preview follows the same freshness
principle but uses its own bounded two-slot memory-map transport.

### Can VideoCam and SuperDisplay share this USB cable?

The installed SuperDisplay 1.2.2 client bundles ADB 1.0.40 (protocol 40),
while VideoCam and Iriun use protocol-41 clients. Local logs show SuperDisplay
trying to kill a protocol-41 server after reporting a mismatch. One compatible
ADB server could multiplex VideoCam's reverse mapping and SuperDisplay's
forward mapping in principle, but the installed client makes that unstable.
The safe ranking is an official protocol-41 SuperDisplay update with AOAP
disabled, an officially exposed USB tethering/RNDIS network path, an OEM
accessory+ADB composite mode if supported, or the practical fallback of
SuperDisplay over Wi-Fi plus VideoCam over USB. Never recommend two ADB
servers, manual binary replacement, or driver hacks. See
[`SUPERDISPLAY-USB-COEXISTENCE.md`](SUPERDISPLAY-USB-COEXISTENCE.md).

### What is not proven yet?

The public evidence does not include a latency, sustained CPU or memory,
thermal, or long-duration drop-rate benchmark. One short local A/B sample
observed about +2.2 percentage points of one CPU core and +4.8 MiB working set
for the preview branch, but that is not a general performance result. The
project does not prove support for another tablet, USB tethering on this
firmware, or sustained same-cable SuperDisplay coexistence. The v1.0.1
executable is a 99,840-byte release-bundle shell with FileVersion/ProductVersion
`1.0.1.0`, not a standalone one-file installer.

## Risk and tradeoff questions

| Question | Direct answer |
| --- | --- |
| Why not support Wi-Fi as a fallback? | The requested camera path is physical USB and Wi-Fi adds another variable. SuperDisplay Wi-Fi is a practical display fallback, not VideoCam's video transport. |
| Why not bundle Python into the EXE? | That would make distribution larger and duplicate the installed runtime. v1.0.1 is intentionally a release bundle; keep `runtime\` and `src\` beside the 99,840-byte shell. |
| Is zero dropped frames a performance result? | No. It is the count from one smoke probe. It is not a sustained or statistical benchmark. |
| What happens if OBS is not installed? | The app can still show USB/device and engine diagnostics, but the stream cannot publish to an unregistered OBS Virtual Camera. The read-only check explains the missing registration. |
| What happens if the tablet disconnects? | The engine cleans up and, for the CLI, can wait for reconnection. The GUI uses no-reconnect mode, reports the state, and preserves recovery information if cleanup cannot be verified. |
| Why does the app show a model instead of a serial? | The model is enough for the release-1 support decision. Avoiding serial display reduces unnecessary identity exposure. |
| Is the project licensed? | The repository currently has no project `LICENSE` file. Third-party notices are documented, but no project license is implied. |

## Exact evidence checklist

Run these from the repository root. Record only the expected evidence and do
not paste serials, tokens, or raw ADB logs into a public portfolio.

### Source and offline checks

```powershell
git status --short
py -m pytest -q
git diff --check
```

Expected current evidence: `pytest` exits successfully with 125 passing tests,
the working tree is understood, and the diff has no whitespace errors. If the
suite changes after a legitimate test addition, report the observed count
instead of carrying this number forward.

### Runtime and OBS checks

```powershell
Install.cmd
Check-OBSVirtualCamera.cmd
VideoCam.cmd --status-json
VideoCam.cmd --probe
```

Expected evidence: the installer completes its hash checks, OBS registration
is reported, status output is one serial-free JSON line, and the connected
physical OPD2203 probe decodes one 1920×1080 H.264 frame into I420. A probe
requires the tablet and the approved hardware encoder.

### Native shell checks

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\Build-VideoCamApp.ps1
Get-Item .\dist\VideoCam\VideoCam.exe | Select-Object FullName,Length
Start-Process .\dist\VideoCam\VideoCam.exe -ArgumentList '--self-test' -Wait -PassThru -WindowStyle Hidden
```

Expected evidence: the build emits the verified 99,840-byte
`dist\VideoCam\VideoCam.exe` with FileVersion/ProductVersion `1.0.1.0`, and
`--self-test` returns exit code 0. The build also validates the native shell's
strict protocol and shutdown-safety seams. This does not substitute for
another device or a long-duration performance test.

### Physical GUI acceptance evidence

With the tablet reconnected and authorized:

1. Open `dist\VideoCam\VideoCam.exe`.
2. Confirm the app shows the safe device name and `CONNECTED`.
3. Confirm **Start camera** is safety orange only after the status check is
   complete. Select it and confirm `STREAMING`, the decoded counter, and a
   fresh frame in the 320 × 180 preview.
4. In a camera consumer, select `OBS Virtual Camera` and capture one frame.
5. Minimize to the notification area. Confirm the camera remains active, then
   use **Show VideoCam** to restore the window.
6. Select **Stop** and confirm the session returns to idle with completed
   cleanup.
7. If cleanup is incomplete, reconnect the tablet and run
   `Stop-VideoCam.cmd`; do not delete `runtime\videocam-session.json` by hand.

This checklist records the acceptance path that has already been exercised on
the tested physical tablet. It preserves prior physical camera and preview
evidence; it does not assert that the selected slate-console render has been
physically streamed. Repeat it when changing the engine, preview transport, or
shutdown behavior.
