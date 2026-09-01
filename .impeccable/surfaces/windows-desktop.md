---
version: 1
slug: "windows-desktop"
primary_target: "app/VideoCamApp.cs"
related_targets: ["app/VideoCamApp.manifest", "src/videocam.py", "README.md"]
---

# VideoCam Windows desktop surface

## Scope and mode

This native Windows surface is the release 1 VideoCam operator console. Its
mode is **Operate**. The user verifies one physical USB route, starts or stops
the front-camera bridge, reads local signal and preview state, and understands
cleanup recovery without guessing.

## Audience, job, and actions

The audience is the owner of one tested OnePlus Pad OPD2203 and a Windows x64
PC. The primary action is Start camera after a current connected-and-safe
status. Stop camera performs scoped cleanup for an owned session. Refresh,
Settings, Help, and About are explicit secondary actions. All six actions must
remain keyboard operable and discoverable through accessibility APIs.

## Proof and content

The first viewport must show the written USB state and the full Device -> Front
Camera -> OBS Virtual Camera route. It must also show signal format and frame
counters, the optional local preview, action rail, accurate local scope, and
current recovery guidance. Never expose the tablet serial number. Never claim
OBS output availability from device connection alone.

## Locked direction

The selected direction is the **wide USB camera slate**. Its visual authority
is the approved 1511x1041 96-DPI comp at
`C:\Users\kuu\.codex\generated_images\01a05702-17d8-7231-98c4-b50c69f2976d\exec-52d0cf08-eaba-446d-b070-3a7a9ca9af3e.png`.
This is a replacement visual world, not a refinement of the old vertical
signal-path instrument.

At 96 DPI the client is 1450x960 logical pixels with an 1180x790 minimum. The
header contains brand, written status, and Settings. Three cream route modules
and arrows dominate the upper main area. The Actions/About rail occupies the
right edge. Signal and Preview bays share the lower main area. Help and About
anchor the footer. The memorable moment is the three module footers changing
from waiting copy to verified route copy without making unsupported output
claims.

## Constraints

Use native .NET Framework 4.8 WinForms and GDI+ only. Use the normal Windows
frame and immersive dark title-bar attribute when supported. Use a graphite
chassis, deep inset alloy, black 1-2px frames, warm putty readouts, bright
orange actionable Start, green verified state, amber transition, and red
error/recovery. Use Segoe UI for prose and Consolas for equipment labels and
measurements. Use squared controls, no gradients, glass, glow, rounded cards,
shadows, or decorative motion.

Start is orange only when connected, safe, idle, and current. Disabled Start
and Stop are dark, muted, unfocusable, and absent from tab order. State always
has written copy. The preview remains the existing 320x180, up-to-4-fps local
shared-memory view and letterboxes without distortion. Preview failure never
changes the camera path.

Settings opens the existing Options dialog. Help explains physical USB setup
and scoped recovery. About identifies version 1.0.0 and the narrow local
OPD2203/USB/OBS scope. Tray behavior, protocol parsing, engine lifecycle,
bounded status checks, remembered cleanup failure, window X, and tray Exit
remain unchanged.

## Unresolved decisions

None. Pixel-level differences are limited to native Windows title-bar metrics,
installed system font rasterization, and GDI+ approximations of the approved
icons.
