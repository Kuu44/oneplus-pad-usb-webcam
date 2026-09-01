---
version: 1
slug: "windows-desktop"
primary_target: "app/VideoCamApp.cs"
related_targets: ["app/VideoCamApp.manifest", "src/videocam.py", "README.md"]
---

# VideoCam Windows desktop surface

## Scope and mode

This is the native Windows desktop control surface for the release 1 VideoCam
bridge. The mode is **Operate**. The user opens the app, checks the physical
USB route, starts or stops the front-camera stream, and understands any
recovery state.

## Audience, job, and action

The audience is the owner of a OnePlus Pad OPD2203 and a Windows x64 PC. Their
job is to make the tablet front camera available as a local camera without
guessing whether the cable, device, engine, or OBS endpoint is ready. The main
action is **Start**; **Stop** is equally explicit and safe once a session is
running. Reconnect and cleanup guidance are secondary actions.

## Proof and content

The first viewport must show a readable status, safe device name/model,
transport, source camera name, output camera name, registration state, stream
settings, and decoded/dropped counters when streaming. The central proof is
the actual chain: **Device -> Front Camera -> OBS Virtual Camera**. Never show
the tablet serial number in the UI. Status and event updates use strict
protocol version 1 and reject malformed or unsupported messages.

## Chosen direction and memorable moment

**Option B — signal-path instrument** is the selected composition. It uses the
committed camera slate / DIT cart direction fused with a creator-hardware desk
instrument. Its form is position 6 from the ordered direction list, with the
`13a62818` direction seed and “identify -> arm -> trace” staging. The first
viewport reads as a status rail, a full-width labeled path, a 3 × 2 technical
matrix, a right-aligned action well, a flexible message panel, and a metrics
footer. The memorable moment is the route becoming one continuous signal path:
the tablet becomes identifiable, the front camera arms, then the OBS endpoint
confirms the handoff.

## Constraints

Use a graphite/gunmetal structural surface with warm putty inset surfaces. Use
safety orange only for the primary Start action, amber for transitional states,
green for connected/ready states, and red for errors. Segoe UI carries UI copy;
Consolas carries measurements. No gradients, glass, neon glow, decorative
motion, or generic equal-card layout. State must never rely on color alone.

The surface is implemented as an 860 × 600 logical-pixel WinForms client with a
760 × 580 minimum, `AutoScaleMode.Dpi`, native keyboard focus, and an embedded
PerMonitorV2 manifest. The signal path retains its order and labels at the
supported minimum. Composition, spacing, colors, type, and packaged runtime
location are recorded in the implementation and `DESIGN.md`; no surface-level
composition decisions remain open. Closing the window confirms cooperative
stop, terminal cleanup, process exit, and safe status before completing; if
confirmation fails, the app stays open and presents scoped recovery guidance.
If a final status query overlaps that close transition, the app discards the
stale result and permits one bounded final status-poll rerun. Cleanup failures
are remembered and retained session state continues to block Start until
scoped cleanup succeeds.
