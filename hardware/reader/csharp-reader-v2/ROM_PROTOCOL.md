# ROM codec and Windows transport review

The C# executable contains a pure managed canonical SB/BLTC codec and offline
contracts. It has no ROM device adapter, ROM download CLI, API fallback, payload
launcher, or physical-device test. The original twelve-API preflight and separate
thirteen-API metadata program remain unchanged.

The maintained Python image encoder and ROM host are the executable cross-language
reference. Five deterministic byte patterns of 4, 128, 132, 4096 and 57344 bytes
exercise the minimum, AES-block and 48-byte chunk boundaries, a larger image and
the maximum reviewed LOAD. The vectors contain hashes and report examples, not
the reader executable. Actual linked-ARM reader vectors remain separate: a
synthetic SB vector does not execute a ROM or test its image policy.

`SramImage.Require` takes a binary/SB hash pair and the reviewed BSS/stack bounds.
It owns copies, checks both SHA-256 values, and recreates the complete canonical
SB to compare every byte. The format has one LOAD at `0x10000`, one JUMP to that
same address, and the full 8192-byte stack at `0x1e000..0x1ffff`. It cannot accept
FILL, CALL, alternate addresses, extra commands or a changed encrypted body merely
because the caller supplies a matching hash. Hashes and this public zero-key
format provide artifact consistency; neither constitutes a vendor signature or
physical ROM-policy acceptance. A later live host must bind these hashes to its
reviewed release, not trust an arbitrary caller-supplied manifest.

`RomWire.Command` encodes only BLTC download command 2 for that validated image.
The tag must be nonzero; the wrapper length is little endian and CDB length is
big endian. `SramImage.Chunk` returns independent 49-byte arrays: ID2 followed by
48 data bytes, with a zero tail in the final chunk. `RequireStatus` checks ID4,
BLTS signature, the exact tag, zero residue and success. The API buffer capacity
and completed-byte count are separate arguments: capacity 65 with completion 14
can be parsed; completion 65 is rejected even if its extra bytes are zero.
Neither case asserts a physical USB wire length.

The protocol facts are recorded in the existing `hardware/reader/references.json`
manifest (also copied beside this document in the offline kit), including Rockbox
`utils/imxtools/sbtools/sbloader.c`, Git blob
`9ab9edc6febffe2fbc0c426d48573b30255cacc4`. Its STMP3770 table selects 48 data
bytes and its structures describe the following semantic lengths. The C# codec
was expressed independently; no GPL source is incorporated in it.

| Layer | Bytes including report ID | Established scope |
|---|---:|---|
| ROM BLTC ID1 command | 32 | Existing Python host and pinned protocol reference |
| ROM ID2 data | 49 | 48-byte payload chunks in that protocol |
| ROM BLTS ID4 status | 14 | Strict signature/tag/residue/status structure |
| Observed Windows ROM output collection maximum | 49 | HIDP_CAPS allocation bound |
| Observed Windows ROM input collection maximum | 65 | HIDP_CAPS allocation bound |
| Windows ROM per-ID control-transfer length | unknown | Not inferred from those maxima |

The 2026-12-08 physical metadata observation is `066f:3770`, USB release `0001`,
usage `ff00:0001`, no feature reports, input IDs 3/4/7/8 and output IDs 1/2/5/6.
Each returned value capability describes one 8-bit usage; all per-ID wire lengths
remain unknown. `HIDP_VALUE_CAPS.ReportCount` describes usages, not all report
padding or repeated undescribed fields. This observation identifies metadata,
not a transfer permission or firmware revision.

The separately supplied 178-record USBPcap file contains only original-OS
`03f0:d507` traffic. It includes 6 output ID1 requests of 64 bytes, 77 successful
64-byte input ID1 completions and 2 cancelled empty input completions. Its
configuration advertises a 42-byte HID report descriptor, but that descriptor
was not captured. There is no ROM descriptor, BLTC command or ROM status in it.
USBPcap records Windows URB submission/completion, not electrical packet timing.
These private inputs are not part of the public source or kit.

Before a Windows ROM adapter can be reviewed, the remaining length boundary is
concrete: Microsoft requires the output buffer length from the collection's
`OutputReportByteLength`, here 49, while the command semantics occupy 32 bytes.
The raw report descriptor and a supported per-ID Windows/ROM transfer behavior
are still missing. The implementation must not silently assume shortening, send
an unverified 17-byte extension, or switch between `HidD_SetOutputReport` and
`WriteFile` after a failure. An exact raw descriptor would clarify report layout,
but by itself would still not prove ROM tolerance of a specific API transfer.

The proposed reviewed native boundary is a single selected ROM path, same-handle
identity checks, an isolated worker with a parent deadline for synchronous
output calls, and bounded overlapped `ReadFile` for status. It must distinguish
request capacity, API completion length and independently observed URB/wire
length. Cancellation must wait for I/O completion before freeing native memory;
an unresolved or timed-out command must terminate the attempt without retry.
`ReadFile` needs a separately reviewed read-access handle, not the metadata
tool's desired-access-zero claim. No such native adapter is implemented here.

After transport is established, SRAM availability, actual ROM OTP policy,
ARM/MMU/cache handoff, reader re-enumeration and INFO identity, physical NAND ID,
read timing/full spare bytes, power stability, and return after this payload
remain distinct physical gates. Returning normally after metadata-only ROM
entry has been reported by the user; it does not test return after payload
execution. The existing target still refuses an MMU/data-cache handoff.

Primary API references:

- [HIDP_CAPS maximum report lengths](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/hidpi/ns-hidpi-_hidp_caps)
- [HIDP_VALUE_CAPS usage fields](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/hidpi/ns-hidpi-_hidp_value_caps)
- [HidD_SetOutputReport buffer contract](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/hidsdi/nf-hidsdi-hidd_setoutputreport)
- [Obtaining HID reports](https://learn.microsoft.com/en-us/windows-hardware/drivers/hid/obtaining-hid-reports)
- [USBPcap capture format](https://desowin.org/usbpcap/captureformat.html)
