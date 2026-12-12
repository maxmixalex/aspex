# Original USB transport contract

This is the boundary between a PC backend and the original calculator OS.
Packet behavior comes from original-ARM model execution, a captured stock
Rev 17818 device session, and a successful read-only run of Aspex Manager's
Windows HID probe on that device. Native installation needs separate acceptance. The emulator host
implements transfers through model USB registers. Its GDB staging, breakpoints
and QMP keys must not appear in a physical driver.

## Ordinary operating system

The saved Rev 19148 original-OS model and the physical Rev 17818 capture have
identical device and configuration descriptors:

```text
Device:        1201100100000040f00307d5010001020501
Configuration: 090222000101038032090400000103000004092110010001222a0007058203400001
```

| Field | Value |
| --- | --- |
| Vendor / product | `03f0:d507` |
| Device version field | `0001`; not a firmware revision |
| Configuration / interface / alternate setting | `1 / 0 / 0` |
| Interface class / subclass / protocol | HID `03 / 00 / 00` |
| Interrupt input | endpoint `82`, 64-byte packet, interval 1 |
| Interrupt output | Absent |
| HID report descriptor length | 42 bytes |
| Program output | Control endpoint `SET_REPORT`, output report type 2, ID 1 |

The corresponding setup bytes are `21 09 01 02 00 00 40 00`. A report is exactly
64 bytes: ID `01`, sequence, and 62 message bytes padded with zeroes. The first
report uses sequence zero. Continuations use 1 through 254, wrapping to 1 and
skipping `ff`. Each nonfinal report receives an interrupt-input response. After
the final report, wait until a 64-byte report starts with `01 ff 00`.

The established handshake sends messages `fe aa`, then `ff`. Command completion
can take longer than an individual report acknowledgement. A timeout must abort
the current operation rather than blindly replay an uncertain write.

The physical trace contains this exact setup request, handshake and completion
framing. The read-only FA request has different responses on the two observed
systems:

| Observed system | Complete FA message |
| --- | --- |
| Physical Rev 17818, displayed `04/Sep/2012` | `fa010000000c000000007904201200000000` |
| Rev 19148 original-OS model | `fa010000000c000000007103020130000001` |

Preserve these as raw identity values. Their individual fields have not been
established as firmware revision fields. Neither a matching USB descriptor nor
an FA reply establishes that a modified image can be installed on hardware.

The model implementation is [usb_transport.py](../../emulator/usb_transport.py).
Its packet transcripts and the physical capture are stored outside Git.

### Program upload and readback

Names use `[A-Z][A-Z0-9]{0,7}`. Name and source are UTF-16LE. Message lengths are
big-endian 32-bit values and count only the body.

```text
Upload:   f7 01 <body length> 06 <name byte count> 00 3c <name> <source>
Readback: f8 01 <body length> 06 <name byte count> 00 00 <name>
```

Readback returns an `f7 01` message assembled from interrupt-input reports. Check
the complete name, declared length and UTF-16 source against the intended source.
For the existing `ASPEX5` Program in the physical Rev 17818 capture, the read
request message is:

```text
f8 01 00 00 00 10 06 0c 00 00 41 00 53 00 50 00 45 00 58 00 35 00
```

The physical F9 response lists `ASPEX5` as type 6. Its F8 response contains a
94-byte body with the source shown in [hardware readiness](readiness.md).

Reading a Program returns its source and does not run it. Uploading a Program
does change a user object. The original F7 path invokes the same source parser
as the Program editor but suppresses its error dialog. An exact source readback
therefore proves transport, not successful compilation or native installation.

### App workspace transfer

The Rev 19148 original ARM handler has a separate **type 2** App transfer path.
Cold-start model readback of the existing GraphPad workspace has passed. Its F8 request
uses the same header as a Program request, with type `02` and the exact UTF-16LE
name of an existing App. The returned F7 payload after the name contains:

| Order | Encoding | Original content |
| --- | --- | --- |
| 1 | Big-endian 32-bit byte count, then that many bytes | Typed-file kind 2 App body (`.hpapp`) |
| 2 | Big-endian 32-bit byte count, then that many bytes | App Note; persisted as typed-file kind 7 |
| 3 | Big-endian 32-bit byte count, then that many bytes | App Program source, UTF-16LE |

The sender is the type-2 branch at `0x13f778` in the original Rev 19148 ARM
section. It obtains the body through `0x165a1c` / `0x165798`, the Note through
App offset `0x64`, and source through App offset `0x6c` / `0x10e606`. The matching
receiver starts at `0x140592`, writes the body and Note with `0x1658cc`, and
passes source to the ordinary `0x10e766` Program parser. This is the same
firmware section fingerprinted by the repository's compatibility profile;
these addresses must not be used as a Rev 17818 adapter.

The accepted read-only model check found the existing class-15 GraphPad through
the original Catalog, then read it twice through F8. Each response contained a
200-byte App body, a 382-byte Note and empty Program source. All three sections
were identical between reads. The full wire messages differed only at header
offset 9: the original sender allocates this header without initializing that
byte. The receiver does not consume it. Preserve it in raw captures, but do not
mistake this byte for a stable flag or reject otherwise identical content.
The check exercises export only; App import and restore need separate acceptance.

F9 does **not** enumerate these objects. Its Rev 19148 handler at `0x13fa6a`
iterates global variable families, Programs and standalone Notes, with no App
array traversal. An F9/F8 backup therefore cannot claim to preserve every App
workspace. A future App backup must establish the exact existing names, retain
all three sections, and verify restoration on a disposable environment. Do not
probe guessed names: the type-2 sender dereferences the App lookup result
without the missing-Program check used by type 6.

An exported App body also does not contain its independent AXF executable or
all application-level private files. Restoring a native class-15 workspace
requires a compatible Bootstrap and application package. App transfer alone
does not provide migration to pure stock firmware.

### Windows backend

The physical baseline uses Microsoft HID driver `10.0.19041.7844`. Use the
existing HID class driver. Discover the selected `03f0:d507` device and
validate its report sizes and identity before sending anything. Obtain output
reports through Windows `HidD_SetOutputReport` or HIDAPI's
`hid_send_output_report`; do not change the driver to WinUSB merely to obtain a
control endpoint. The HIDAPI
[Windows implementation](https://github.com/libusb/hidapi/blob/2df47a9c5eb9e8d2ebd39aa2db9a64591eb2fff3/windows/hid.c)
distinguishes this operation from `hid_write`/`WriteFile`. Input uses the normal
HID read path with finite timeouts. Do not manually repeat USB `SET_ADDRESS` or
configuration selection on an OS-enumerated device.

Close Connectivity Kit before a direct transport session so two hosts do not
consume the same responses. Discovery and source readback should be available
without an ARM compiler. A frozen PC application may include its locked host
dependencies; native application development remains a separate SDK workflow.

The owner ran the new native Windows probe against Rev 17818 using the existing
Microsoft driver. Handshake, FA identity and F9 enumeration succeeded with
64-byte reports. The directory held 58 objects: 27 type-10 globals, ten each of
types 9, 3 and 4, and one type-6 Program (`ASPEX5`). The probe did not upload,
execute or delete any object. F9 does not establish an App workspace backup.

The subsequent physical backup read all 58 listed objects and produced a
validated 11,225-byte archive containing one Program and no App workspaces.
F9 ends its object list with a separate report whose first 12 bytes are
`01fff9000000000000000000`, before ordinary `01 ff 00` command completion.
The original handler sends ten message bytes for this marker; the rest of the
report can retain previous object data. The host accepts it only in a directory
response, after a complete object, and still rejects orphan continuations in F8.

### Starting a Program

The Rev 19148 ARM firmware has a command `ec` handler at `0x13ff9c` that posts
UI events through `0x1a7948` / `0x1a79ae`. Its framing is `ec 01`, a big-endian
32-bit body length and event bytes. The single ordinary key byte `05` is F6;
the complete message is `ec010000000105`. These values were derived from the
39gII ARM code, independently of any HP Prime protocol.

A model test imported `ASPEX5` with `RETURN 2+3;`, selected it in the original
Program Catalog, and sent this EC command over ordinary HID. The original
RUN and evaluation functions returned successfully, and the actual LCD showed
`ASPEX5 5`. The host must consume the initial `01 ff ff ...` receipt report
before waiting for execution; command completion is still `01 ff 00 ...`.
An unconsumed receipt can leave execution waiting behind the USB transaction.
This establishes model F6 dispatch. A second model test also opened the Program
Catalog with EC Home (`0b`), Shift (`29`) and 1 (`2a`), selected the Program with
Down (`0f`), and posted F6. Final normal OFF used front-panel input.

On the physical Rev 17818 device, the guarded frontend first verified the exact
FA identity and full `ASPEX5` source, then required the owner to confirm the
selected Program. It sent the same single F6 event and received the expected
receipt and completion reports. The owner reported an ordinary successful
Program run. No physical display photo was supplied, so the machine-readable
evidence correctly leaves numeric-result verification false. This confirms
that limited original-PPL control path, not native execution or complete
physical installation automation.

A physical installer must establish the selected UI context and verify the
source before using a contextual key as RUN. The first physical check does not
authorize automatically navigating an arbitrary current screen. GUI applications
continue to start from the original Apps Catalog after installation.

[Bounded Program chains](../history/2.x/development/program-chains.md) are experimental;
the full Runtime chain reset the model OS during helper import and is not an
accepted replacement for the reused-Program stream.
Normal OFF after successful installation saves the original Program objects;
source readback by itself does not establish cold-boot persistence.

## Original updater

The original updater enumerated in the model as `066f:37ff`, independently of
the main OS's HID device. Its interface is mass storage `08/06/50` (SCSI/BOT),
with bulk input `81` and output `02`, both 64 bytes. The setup is:

```text
Device:        12010002000000406f06ff37010001020001
Configuration: 0902200001010380320904000002080650040705810240000007050202400000
```

The existing host implements these original CDBs:

| Operation | Command prefix | Inputs or result |
| --- | --- | --- |
| Logical-drive count/table | `c0 05` | First request the count; then request `2 + 11 * count` bytes. Entries are drive/type/tag/capacity. |
| Sector size | `c0 12 <drive> 00` | Four-byte big-endian size. |
| Logical sectors read | `c0 13 <drive>` | Big-endian 64-bit sector and 32-bit count, then one zero byte. |
| Logical sectors write | `c1 23 <drive>` | Same address/count encoding, followed by output data. |

The observed model had a 108,265,472-byte data drive, three 7 MiB system drives
with tags `50`, `60`, `70`, and two 1 MiB hidden drives. Its system sector size
was 2,048 bytes. These are observed values, not a physical partition template.
Enumerate and validate a real table; do not infer drive numbers from list order.

`C013` reads logical sectors, not raw NAND pages or out-of-band bytes. A set of
system-drive reads alone cannot be described as a complete NAND backup. Likewise,
the model's successful BOT return status does not prove physical image
acceptance or interrupted-write recovery. The physical recovery entry sequence,
ROM USB identity and the side effects of starting the original updater must be
verified before exposing this mode in a user-facing installer.

