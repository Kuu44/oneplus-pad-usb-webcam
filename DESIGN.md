---
name: VideoCam
description: A wide native Windows USB camera slate for routing one tested tablet front camera to the local OBS Virtual Camera endpoint.
colors:
  chassis: "#343a3e"
  deep: "#181d20"
  inset: "#262c30"
  frame-edge: "#080b0d"
  putty: "#dad1bf"
  muted: "#b1b8b5"
  ivory: "#efebe3"
  safety-orange: "#ff7a08"
  connected-green: "#74dc79"
  transition-amber: "#e2b453"
  error-red: "#e46c64"
  error-text: "#ffc4be"
typography:
  interface: "Segoe UI 9pt"
  console-title: "Consolas Bold 26pt"
  section-title: "Consolas Bold 11pt"
  route-title: "Consolas Bold 12pt"
  technical-value: "Consolas 10-11pt"
geometry:
  client: "1450x960 logical px at 96 DPI"
  minimum-window: "1180x790 logical px"
  shell-padding: "18px"
  region-gap: "14px"
  header-height: "104px"
  footer-height: "84px"
  content-columns: "77.3% main / 22.7% actions"
  content-rows: "45.5% route / 54.5% lower bays"
  lower-columns: "43.5% signal / 56.5% preview"
---

# VideoCam design system

## Direction contract

**THESIS.** VideoCam is a USB camera slate: a single physical route that the
operator can identify, arm, and trace. It refuses the old narrow utility stack
and generic equal-card dashboard.

**OWN-WORLD.** A graphite chassis contains dense 1-2px black alloy frames,
warm putty readouts, squared tactile controls, technical lettering, and one
safety-orange action. There are no gradients, glass, glow, shadows, rounded
cards, or decorative motion.

**STORY.** The operator reads the current USB state, verifies the three-stage
Device -> Front Camera -> OBS Virtual Camera route, inspects signal and local
preview bays, and starts or stops the scoped local bridge.

**FIRST VIEWPORT.** A wide 1450x960 console places brand, written status, and
Settings in the header. Three cream route modules dominate the upper-left.
Actions occupy the full right rail. Signal and Preview bays share the lower
left. Help and About anchor the footer.

**FORM.** The locked selected slate is implemented directly from
`C:\Users\kuu\.codex\generated_images\01a05702-17d8-7231-98c4-b50c69f2976d\exec-52d0cf08-eaba-446d-b070-3a7a9ca9af3e.png`
(1511x1041 at 96 DPI). This approved comp replaces the earlier Option B
vertical signal-path instrument.

## Surface mode and material

The Windows surface mode is **Operate**. It behaves like equipment on a small
production desk. The user must recognize the route and current state within a
few seconds. Expression never obscures the actions, written state, native
keyboard behavior, or cleanup warning.

The restrained color strategy uses graphite and deep alloy for structure,
warm putty for device and signal readouts, and one semantic accent at a time.
Safety orange belongs only to an actionable Start camera button. Green means a
verified connection or active stream. Amber means an in-progress transition.
Red means an error, incomplete cleanup, or required recovery. Every color is
paired with text.

## Durable layout

The form uses a normal resizable Windows frame, `AutoScaleMode.Dpi`, a
1450x960 logical-pixel client, and a 1180x790 minimum. Windows 10/11 receives
the immersive dark title bar when Desktop Window Manager support is available.
The application does not use fragile borderless resize or drag behavior.

The shell uses 18px outer padding and 14px gaps. It has a 104px header, one
flexible content region, and an 84px footer. The content grid uses a 77.3/22.7
main/actions split. The main area uses a 45.5/54.5 route/lower split. The lower
area uses a 43.5/56.5 Signal/Preview split.

The header contains a large `VIDEOCAM` wordmark with `USB CAMERA SLATE` below,
a framed written status well with physical USB/ADB context, and the Settings
button. Status guidance does not share or clip inside the status line; the
wide footer center carries the current actionable message.

The route bay contains three equally weighted cream modules. Each module has
a drawn native icon, a technical value, and a dark written-state footer. Large
arrows make the one-way device-to-output topology explicit. Footer copy changes
for disconnected, ready, starting, streaming, stopping/verifying, and
error/cleanup states. Ready copy does not claim that OBS output is available;
the output is described as checked when Start runs. Streaming state may state
that the virtual camera stream is active because the engine event is the
authority for that state.

The right rail contains the Actions heading, Start camera, Refresh, Stop
camera, and technically accurate About copy. The lower bays contain the signal
format/counters and the existing local preview. Help and About remain at
opposite ends of the footer.

## Typography

Segoe UI carries prose and native interaction labels. Consolas carries the
wordmark, section headings, route names, measurements, counters, and action
faces. The console title is 26pt bold. Section titles are 11pt bold. Route
titles are 12pt bold. Technical values are 10-11pt. Body text is at least 9pt
with 4.5:1 contrast on its surface.

Uppercase is reserved for equipment labels and visual action faces. UI
Automation names remain natural action labels: Settings, Start camera,
Refresh, Stop camera, Help, and About.

## Controls and states

Controls are rectangular, flat, and bordered by 1-2px dark alloy lines. They
retain native tab order, focus rectangles, Enter handling, and `Ctrl+R` refresh.

- **Start camera:** orange only when current verified status is connected,
  cleanup-safe, idle, and not in transition. It is dark, muted, disabled,
  unfocusable, and removed from tab order otherwise.
- **Stop camera:** enabled only while the UI or engine owns an active session.
  It is dark, muted, disabled, and unfocusable otherwise.
- **Refresh:** enabled while the idle surface can safely request current
  device and cleanup status.
- **Settings:** opens the existing idle-safe Options dialog.
- **Help:** opens physical USB setup and scoped recovery guidance.
- **About:** identifies VideoCam 1.0.0 and the narrow local OPD2203/USB/OBS
  scope without compatibility or performance claims.

Disabled action text is still legible. State never relies on color. Accessible
names and descriptions identify every action and status surface.

## Preview contract

The Preview bay keeps the existing 320x180 shared-memory reader sampled at up
to four frames per second. Frames are letterboxed through the existing aspect
ratio calculation and never stretched. The empty state uses four framing
corners and a center reticle on the putty field. A stable two-column footer
shows preview status/diagnostics at left and session state at right.

Preview remains optional and local. It never creates a second camera stream,
changes the I420 delivery path, or changes the camera path when the preview
channel fails.

## Lifecycle boundaries

The selected slate changes presentation only. Protocol parsing, preview
transport, engine start/stop, tray actions, minimize behavior, scoped recovery,
and cleanup-confirming close behavior remain authoritative.

Window X and tray Exit use the same cleanup state machine. VideoCam does not
stop global ADB or kill unknown processes. A remembered cleanup failure blocks
Start and remains visible until scoped cleanup succeeds. The normal Windows
frame, notification-area menu, and bounded shutdown confirmation remain native
platform affordances.

## Do and do not

Do preserve the wide equipment-console hierarchy and the single route. Do keep
technical claims narrow and state-derived. Do keep Start color, enabled state,
focusability, written READY copy, and tray action synchronized. Do keep all
six actions discoverable through keyboard and accessibility APIs.

Do not reintroduce the old vertical stack. Do not use gradients, glass, neon,
soft rounded cards, generic icon tiles, decorative motion, or fabricated OBS
availability. Do not start a physical camera session for a visual smoke check.
