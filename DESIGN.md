---
name: VideoCam
description: A tactile Windows control surface for routing a tablet front camera to OBS over USB, with an optional local preview and notification-area control.
colors:
  chassis: "#23292d"
  inset: "#30373b"
  putty: "#e8e1d3"
  muted: "#a7b1ae"
  status-foreground: "#f3f0e9"
  signal-line: "#5c6563"
  signal-muted: "#495251"
  signal-border: "#485254"
  button-border: "#5c6767"
  node-core: "#ffffff"
  error-text: "#ffbeb8"
  safety-orange: "#f08a32"
  amber: "#e4b34e"
  connected-green: "#72be7b"
  error-red: "#e06b64"
typography:
  ui:
    fontFamily: "Segoe UI, sans-serif"
    fontSize: "9pt"
    fontWeight: 400
    lineHeight: "normal"
  title:
    fontFamily: "Segoe UI, sans-serif"
    fontSize: "13pt"
    fontWeight: 700
    lineHeight: "normal"
  label:
    fontFamily: "Segoe UI, sans-serif"
    fontSize: "7pt"
    fontWeight: 700
    lineHeight: "normal"
  technical:
    fontFamily: "Consolas, monospace"
    fontSize: "9pt"
    fontWeight: 400
    lineHeight: "normal"
  path-detail:
    fontFamily: "Consolas, monospace"
    fontSize: "8pt"
    fontWeight: 400
    lineHeight: "normal"
  button:
    fontFamily: "Segoe UI, sans-serif"
    fontSize: "9pt"
    fontWeight: 700
    lineHeight: "normal"
rounded:
  frame: "0px"
  control: "0px"
spacing:
  shell-x: "26px"
  shell-top: "22px"
  shell-bottom: "18px"
  signal-panel: "16px"
  message-panel-x: "14px"
  message-panel-y: "9px"
  action-top: "8px"
  detail-cell-right: "16px"
  detail-cell-bottom: "7px"
components:
  button-primary:
    backgroundColor: "{colors.safety-orange}"
    textColor: "{colors.chassis}"
    typography: "{typography.button}"
    rounded: "{rounded.control}"
    padding: "0 16px"
    height: "36px"
    width: "132px"
  button-secondary:
    backgroundColor: "{colors.inset}"
    textColor: "{colors.putty}"
    typography: "{typography.button}"
    rounded: "{rounded.control}"
    padding: "0 16px"
    height: "36px"
    width: "132px"
  button-refresh:
    backgroundColor: "{colors.chassis}"
    textColor: "{colors.muted}"
    typography: "{typography.button}"
    rounded: "{rounded.control}"
    padding: "0 12px"
    height: "36px"
    width: "98px"
  message-panel:
    backgroundColor: "{colors.inset}"
    textColor: "{colors.muted}"
    rounded: "{rounded.frame}"
    padding: "9px 14px"
  message-panel-error:
    backgroundColor: "{colors.inset}"
    textColor: "{colors.error-text}"
    rounded: "{rounded.frame}"
    padding: "9px 14px"
---

# Design System: VideoCam

<!-- DIRECTION PROVENANCE: established before implementation from the camera slate / DIT cart direction fused with a creator-hardware desk instrument. Position 6 in the ordered direction list; direction seed key 13a62818; staging “identify -> arm -> trace”. The shipped composition is Option B, the signal-path instrument. -->

## Overview

**Creative North Star: “The USB Camera Slate”**

VideoCam is a small piece of dependable production hardware translated into a
Windows utility. The operator checks the source, arms the route, and reads the
result. The shipped surface uses a graphite/gunmetal chassis, warm putty inset
surfaces, measured readouts, and one strong signal-path relationship.

The app is a native instrument, not a dashboard gallery. Its first viewport is
an 860 × 808 logical-pixel client area with a 760 × 788 minimum. A header and
status rail lead into the signal path, a compact local preview well, a 3 × 2
technical detail matrix, an explicit action row, a message panel, and a quiet
metrics footer. The surface uses no gradients, glass, blur, or decorative
motion.

State has a semantic voice: safety orange marks the primary Start action,
amber marks transition, green marks connected/streaming, and red marks an
error or cleanup condition. Error copy uses a lighter red against the gunmetal
inset. Each state also has text and structure, so color never carries meaning
alone.

**Key Characteristics:**

- One accountable Device -> Front Camera -> OBS Virtual Camera path.
- One optional 320 × 180 local preview that never becomes a second camera path.
- Tactile, flat controls with native Windows keyboard and focus behavior.
- Production-readable identity, transport, format, session, and counters.
- Tonal depth from chassis, inset, borders, and putty readout surfaces.
- Notification-area continuity for an active camera session.

## Colors

The implementation uses a restrained dark hardware palette with a warm readout
surface and a compact semantic state vocabulary.

### Primary

- **Safety Orange** (`#f08a32`): the Start camera action and its active state.

### Secondary

- **Amber Transition** (`#e4b34e`): the operate context label, detail headings,
  and connecting/reconnecting states.
- **Connected Green** (`#72be7b`): the connected and streaming state, including
  the signal-path nodes and route line.
- **Error Red** (`#e06b64`): action-needed and incomplete-cleanup states.
- **Error Text** (`#ffbeb8`): readable error and recovery copy against the
  gunmetal inset.

### Neutral

- **Graphite Chassis** (`#23292d`): the window, shell, and quiet structural
  frame; it also supplies the signal-path's dark label ink.
- **Gunmetal Inset** (`#30373b`): detail matrix, message panel, and Stop
  control surface.
- **Warm Putty** (`#e8e1d3`): signal-path canvas and primary technical text.
- **Muted Alloy** (`#a7b1ae`): secondary copy and the waiting state.
- **Status Ivory** (`#f3f0e9`): status indicator text.
- **Signal Line** (`#5c6563`), **Signal Muted** (`#495251`), and **Signal
  Border** (`#485254`): inactive path lines, path state text, and the custom
  signal-path frame.
- **Refresh Border** (`#5c6767`) and **Node Core** (`#ffffff`): explicit button
  boundary and the small white centers of signal nodes.

### Named Rules

**The Signal-Only Accent Rule.** Accent color marks an action or a state. It
does not decorate empty space, headings, or inactive panels.

## Typography

**Display Font:** Segoe UI (system fallback)

**Body Font:** Segoe UI (system fallback)

**Label/Mono Font:** Consolas

The form establishes Segoe UI at 9pt as its base font. The title is 13pt bold;
the status indicator, signal labels, and buttons use 9pt bold where specified.
Consolas is reserved for dimensions, codec, transport, camera names, frame
counters, and path detail. The signal-path and footer technical details use
8pt Consolas; the detail matrix uses 9pt Consolas. This pairing stays familiar
under Windows display scaling and gives measurements a stable edge.

### Hierarchy

- **Title** (bold, 13pt): `VIDEOCAM / USB CAMERA BRIDGE` in the header.
- **Subtitle** (regular, 9pt): one-line explanation under the title.
- **Context label** (bold, 8pt): `OPERATE / USB DEBUGGING` above the route.
- **Detail label** (bold, 7pt): compact field labels in amber.
- **Body** (regular, 9pt): message and recovery guidance.
- **Technical readout** (regular, 9pt Consolas): device, camera, output,
  transport, format, session, and decoded/dropped counters.
- **Path detail** (regular, 8pt Consolas): the three route names and current
  path state.

### Named Rules

**The Measured Readout Rule.** Use mono type to make technical values easy to
scan, not to make ordinary prose look technical.

## Layout

The implemented Option B composition is an 8-row `TableLayoutPanel` shell with
26px left/right, 22px top, and 18px bottom padding. Its rows are 50px header,
28px context strip, 150px custom signal path, 208px preview well, 132px detail
matrix, 56px action well, a flexible message panel, and a 26px footer.

The header places the title/subtitle at left and a 300px right status rail with
a 150px status indicator and 98px Refresh control. The signal path spans the
content width and paints three nodes, arrows, labels, route names, and state
text. The preview row pairs a putty 320 × 180 image well with a dark diagnostic
panel. The detail matrix is a 3-column × 2-row inset surface. The action well is
right-to-left and keeps Start camera and Stop together. The message panel
expands into the flexible row; the footer pairs keyboard hints with counters.

The form uses `AutoScaleMode.Dpi`, a 760 × 788 minimum, and remains usable at
Windows display scaling. The route keeps its order and labels at the supported
minimum size; no responsive reflow is needed beyond native WinForms scaling.
The build emits the runnable artifact at `dist\VideoCam\VideoCam.exe`.

## Elevation & Depth

The implementation has no shadows. It uses flat tonal layers, 1px borders,
inset surfaces, and a custom-painted signal frame to create hardware-like
separation. The `SignalPathControl` uses an anti-aliased double buffer for
clean nodes and arrows, but it does not animate or glow. The interface is
quiet under mixed office/studio light and makes structural relationships clear
without gradients, blur, or glass.

### Named Rules

**The Flat Instrument Rule.** Use material separation to explain structure; do
not turn a monitoring utility into a luminous effects demo.

## Shapes

The shipped controls use flat, rectangular WinForms silhouettes with no custom
corner radius (`0px`). Buttons use `FlatStyle.Flat`, a 1px border, and a
36px height. The signal path paints a rectangular frame with a 1px border and
round nodes only where the signal diagram requires them. Focus remains a
native keyboard state and is never replaced by a color shift alone.

## Components

### Buttons

- **Primary Start:** safety orange with chassis-dark text, 132 × 36 logical
  pixels, 1px flat border, Segoe UI 9pt bold. The dark text preserves contrast
  on the enabled orange action.
- **Secondary Stop:** gunmetal inset, putty text, 132 × 36 logical pixels, 1px
  flat border, disabled until a session is active.
- **Refresh:** chassis background, muted text, 98 × 36 logical pixels, 1px
  refresh border; it remains available while the engine is idle.
- **States:** disabled controls use standard WinForms disabled treatment;
  keyboard focus remains visible and Enter activates Start/Stop. Start is
  safety orange and keyboard reachable only after a verified connected-and-idle
  status. During status checks, transitions, streaming, or recovery it uses a
  neutral gunmetal/muted treatment, removes keyboard focus, and cannot be
  activated. The color therefore agrees with the enabled state instead of
  implying that a disabled action is ready.

### Cards / Containers

- **Shell:** graphite chassis with a 26/22/26/18px padding rhythm.
- **Detail matrix:** gunmetal inset, 16px top/left/right interior padding,
  three equal columns, two equal rows, and 16px/7px detail-cell spacing.
- **Message panel:** gunmetal inset with 14px horizontal and 9px top padding;
  it holds a single line of actionable status or recovery guidance. Error and
  recovery copy uses Error Text; ordinary guidance uses Muted Alloy.
- **Footer:** graphite chassis with equal keyboard-hint and metrics columns.

### Status Indicator

The custom status indicator is a 11 × 11px semantic dot followed by a written
state label. It exposes the state through `AccessibleName` and
`AccessibleDescription`, so status is not color-only.

### Preview and notification area

The preview well is a quiet putty surface with a thin alloy border. It shows a
320 × 180 frame at its native aspect ratio and uses a written `LOCAL PREVIEW`
label plus diagnostic copy when no frame is available. The preview samples at
up to 4 fps from an already-decoded frame, crosses a fixed-size local named
memory map, and remains best effort. It must never add a second OBS camera
stream or change the I420 delivery path. Options can disable it while the
camera is idle; changes apply on the next Start.

When **Minimize to notification area** is enabled, minimizing hides the form
from the taskbar while the bridge remains active. The tray menu exposes the
current status, Show VideoCam, Start camera or Stop, Options, and Exit. Tray
Exit and the window X both enter the cleanup-confirming shutdown state. A
double-click on the tray icon restores the form. The tray is a continuity
surface, not a separate control state.

### Status, Protocol, and Recovery

The GUI accepts only strict version 1 JSON status and event messages. Missing,
fractional, non-integer, or unsupported versions are rejected and surfaced as
an action-needed state. `StatusPollGate` rejects stale or concurrent status
results before they can re-enable Start.

Start enablement is a state contract, not a decoration. The app enables and
colors Start only after the connected, idle, cleanup-safe status is current.
Connecting, streaming, an in-flight status check, and retained recovery state
keep Start disabled with a neutral treatment. The ready message and enabled
orange control provide the same instruction: `READY — click Start camera`.

If a final status query overlaps the close transition, the gate records one
pending final-check rerun. It discards the stale result and runs the one-shot
status poll only while the form still awaits safe confirmation; it does not
create an unbounded retry loop.

Closing the window is a verified lifecycle action. `SessionSafety` requires a
safe final status; an active engine receives a cooperative stop, terminal
cleanup is checked, and the window closes only after process exit and cleanup
are confirmed. The status query is bounded at 5 seconds, scoped recovery at 10
seconds, and process/pipe waits at 2 seconds, with the stop path using bounded
6-second and 3-second exit windows. If confirmation fails, the window stays
open and presents the scoped recovery instruction rather than silently
abandoning an ADB mapping.

Cleanup failures are remembered for the lifetime of the app session, including
the failure reason. The Python engine's retained session state remains the
source of truth across restarts until scoped cleanup succeeds. A remembered
failure keeps Start disabled and surfaces the reconnect-and-cleanup instruction
instead of being cleared when the engine process exits.

### Signal Path

`SignalPathControl` is the signature component. It paints Device, Front
Camera, and OBS Camera nodes with arrows, route names, and an uppercase state
readout. Connected and streaming use the green route line; waiting uses the
muted signal line. The control is grouped and named for assistive technology.

## Do's and Don'ts

### Do:

- **Do** preserve the Option B reading order: status rail, signal path, detail
  matrix, action well, message, then counters.
- **Do** make Device -> Front Camera -> OBS Virtual Camera the strongest visual
  relationship in the first viewport.
- **Do** keep the optional preview visibly subordinate to the signal path and
  label it as local-only diagnostic output.
- **Do** pair every status color with a readable label and an actionable next
  step when relevant.
- **Do** keep Start, Stop, Refresh, and recovery actions keyboard reachable with
  visible focus.
- **Do** keep the Start button's enabled state, safety-orange treatment, focus,
  and `READY — click Start camera` message synchronized.
- **Do** keep notification-area actions equivalent to the corresponding window
  actions and route both Exit paths through cleanup confirmation.
- **Do** use Segoe UI for interface copy and Consolas only for measured values.
- **Do** preserve strict protocol-version handling and the cleanup-confirming
  close path when changing the engine or shell.
- **Do** keep cleanup-failure memory and the one-shot final status-poll rerun
  bounded and explicit.

### Don't:

- **Don't** introduce gradients, glassmorphism, neon glow, or decorative
  background effects.
- **Don't** split the first viewport into generic equal-weight cards.
- **Don't** let preview failure change the OBS camera state or create a second
  camera transport.
- **Don't** expose the tablet serial number or make recovery state depend on a
  color-only indicator.
- **Don't** add decorative motion, display fonts, or saturated inactive
  controls.
