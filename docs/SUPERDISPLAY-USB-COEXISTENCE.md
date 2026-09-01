# SuperDisplay and VideoCam over one USB cable

## Result

The installed SuperDisplay setup is not a stable same-cable companion for
VideoCam today. The limitation is the ADB client version, not a collision
between VideoCam's video socket and SuperDisplay's display mapping.

In principle, one compatible Android Debug Bridge (ADB) server can multiplex
both tools. VideoCam uses a scoped **reverse** mapping from the tablet to a
loopback socket on Windows. SuperDisplay uses a **forward** mapping for its
display transport. Those mappings can coexist when all clients speak the same
ADB protocol. The installed SuperDisplay client currently does not satisfy
that condition.

No SuperDisplay files, drivers, settings, tablet properties, or ADB binaries
were modified during this investigation.

## Local evidence

The following observations came from this Windows installation and the
connected OnePlus Pad setup:

| Observation | Meaning |
| --- | --- |
| SuperDisplay 1.2.2 is installed under `F:\Program Files\SuperDisplay`. | This is the client currently being evaluated. |
| SuperDisplay bundles ADB 1.0.40, protocol 40. | Its bundled client is older than the shared local server. |
| VideoCam bundles ADB 1.0.41, protocol 41. | VideoCam's pinned client uses the newer protocol. |
| Iriun's installed `adb.exe` is also 1.0.41 and currently uses the standard ADB endpoint. | Iriun is not evidence that SuperDisplay 1.2.2 can share the server; it only shows another protocol-41 client. |
| SuperDisplay logs report `adb server version (41) doesn't match this client (40); killing...`, then create a display forward on TCP port 26806. | SuperDisplay can kill and restart the shared server when it sees protocol 41. |
| The tablet's USB function was `adb`; Windows exposed one generic OPD2203 WinUSB function. No USB tethering/RNDIS or accessory+ADB composite function was exposed. | The current cable is carrying ADB only. A separate USB network path is not currently available. |

The ADB version numbers and log messages are local observations. They do not
prove that every SuperDisplay release has the same behavior, and they do not
prove a sustained Iriun-plus-VideoCam session.

## Why the mappings are not the main problem

ADB has one host server that accepts client requests and multiplexes transport
operations. A protocol-compatible server can carry more than one mapping.
VideoCam's reverse mapping sends the scrcpy video stream to a local listener;
SuperDisplay's forward mapping sends display traffic in the other direction.
Their mapping names and ports are separate.

This is an architecture-based inference supported by the ADB service and
client sources below. The local version-mismatch log is the direct evidence
for the failure here: the older SuperDisplay client treats the newer shared
server as incompatible and attempts to replace it. Running two ADB servers on
ports 5037 and 5038 would not create two independent USB transports; both
servers would still compete for the same device interface. It is therefore
not a safe fix.

## Ranked options

### 1. Best same-cable option: an official SuperDisplay ADB update

Use a vendor-supported SuperDisplay release or configuration that speaks ADB
protocol 41. Keep SuperDisplay in its ADB transport mode and disable **Enable
AOAP** if the product exposes that option. Then let both clients reuse one
protocol-41 ADB server.

This is the cleanest same-cable design, but it is not available from the
currently installed 1.2.2 evidence. Do not replace SuperDisplay's bundled
`adb.exe` by hand. A vendor update may depend on matching binaries, signing,
or product-specific behavior.

### 2. Same cable with separate transports: USB tethering/RNDIS plus ADB

If the tablet firmware and SuperDisplay officially support network mode over
USB tethering, VideoCam could keep the USB ADB interface while SuperDisplay
uses the USB network interface. This avoids sharing the ADB server.

This remains an experiment. The current tablet enumeration exposed ADB only;
no RNDIS interface was observed. Do not force Android USB properties or install
a replacement driver to manufacture this mode.

### 3. OEM-supported accessory+ADB composite mode

Some Android builds can expose an accessory (AOAP) function together with ADB
as a composite USB device. If the OnePlus firmware exposes that mode through
an official setting and SuperDisplay supports it, the transports may be
separated at the USB interface level.

The current tablet did not expose such a composite function. Android USB
configuration files and Windows composite enumeration explain how the mode
could exist; they do not show that this model supports it. Do not force
properties, flash firmware, or bind a different driver.

### 4. Do not use two ADB servers or driver hacks

Port-splitting ADB servers, manual replacement of SuperDisplay binaries,
WinUSB filter-driver changes, and forced composite-device drivers are unsafe
ways to solve this problem. They can take ownership of the same physical USB
interface, break the tablet connection, or leave cleanup state that neither
tool can verify.

### 5. Practical supported fallback: SuperDisplay over Wi-Fi

Use SuperDisplay over its Wi-Fi/network transport and keep VideoCam on the
physical USB ADB path. This is the supported release-1 fallback for this
project. It avoids the protocol-40 client restarting VideoCam's protocol-41
ADB server while preserving the low-hop USB camera path.

## Safe experiment checklist

Only try an option that the tablet and SuperDisplay expose through their
official UI or documentation:

1. Record the current SuperDisplay version and transport mode.
2. Prefer an official SuperDisplay update that uses the same ADB protocol as
   VideoCam. Confirm that the update, not a hand-copied binary, owns the change.
3. With SuperDisplay in ADB mode and AOAP disabled, start both tools and watch
   whether the single ADB server stays up. Confirm that VideoCam's reverse
   mapping and SuperDisplay's forward mapping remain present.
4. If the server restarts, the display drops, or VideoCam reports a transport
   loss, stop the experiment. Return to SuperDisplay Wi-Fi plus VideoCam USB.
5. For USB tethering, enable it only through the tablet's normal settings and
   select SuperDisplay's documented network mode. Treat success as unverified
   until a sustained display session and a VideoCam frame capture both pass.

## Primary sources

These sources describe the underlying mechanisms. They are not a claim that
the current OnePlus firmware or SuperDisplay build supports every option.

- [Android Debug Bridge documentation](https://developer.android.com/tools/adb?authuser=1)
- [AOSP ADB overview](https://android.googlesource.com/platform/packages/modules/adb/+/refs/tags/android-14.0.0_r27/OVERVIEW.TXT)
- [AOSP ADB services](https://android.googlesource.com/platform/packages/modules/adb/+/refs/heads/android15-s1-release/SERVICES.TXT)
- [AOSP ADB client version handling](https://android.googlesource.com/platform/packages/modules/adb/+/refs/heads/android15-qpr2-s8-release/client/adb_client.cpp)
- [SuperDisplay help](https://superdisplay.app/help/)
- [Microsoft WinUSB considerations](https://learn.microsoft.com/en-us/windows-hardware/drivers/usbcon/winusb-considerations)
- [AOSP USB configfs configuration](https://android.googlesource.com/platform/system/core/%2B/master/rootdir/init.usb.configfs.rc)
- [Microsoft composite USB enumeration](https://learn.microsoft.com/en-us/windows-hardware/drivers/usbcon/enumeration-of-the-composite-parent-device)
- [Iriun Webcam](https://iriun.com/)
