# ROM codec and Windows transport review

The offline contract executable contains a pure managed canonical SB/BLTC codec.
A separate `Aspex.ReaderInfo.Candidate.exe` now adds an explicit interactive
Windows transport and a pinned embedded SRAM reader. Neither is physically
accepted. The original twelve-API preflight and separate thirteen-API metadata
program remain unchanged; no fallback API or firmware updater is used. See
`LIVE_README.md` for the reviewed single-attempt workflow and recovery boundary.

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
physical ROM-policy acceptance. The live candidate binds these hashes, build ID and BSS bounds in compiled
`ReaderImagePin` constants and embedded resources. Adjacent manifests cannot
override the executed payload.

`RomWire.Command` encodes only BLTC download command 2 for that validated image.
The tag must be nonzero; the wrapper length is little endian and CDB length is
big endian. `SramImage.Chunk` returns independent 49-byte arrays: ID2 followed by
48 data bytes, with a zero tail in the final chunk. `RequireStatus` checks ID4,
BLTS signature, the exact tag, zero residue and success. The API buffer capacity
and completed-byte count are separate arguments. Completion 14 parses only those
14 received bytes. Completion 65 is accepted only at the reviewed 65-byte API
capacity and only when all 51 bytes after the semantic status are zero. Every
other count, any nonzero received padding, or any invalid status field fails.
Neither accepted count asserts a physical USB wire length. The precise evidence
and revised negative contracts are recorded in `ROM_STATUS_REVIEW.md`.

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
| Observed Windows ROM ID4 ReadFile completion | 65 | One Rev17818 trial, 14 valid BLTS bytes and 51 zero bytes |
| Windows ROM per-ID USB bus length | unknown | Not inferred from an API completion or collection maximum |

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

`WindowsRom` selects exactly one API route: `HidD_SetOutputReport` with a
49-byte API buffer. The 32-byte BLTC command occupies its first 32 bytes; the
remaining 17 bytes are explicitly zero. ID2 data already occupies 49 bytes.
This follows Microsoft's `OutputReportByteLength` requirement and the maintained
HIDAPI Windows `hid_send_output_report` implementation (Git blob
`7bdcb9c3a5090f6de349197fe731b9f937fbc2fa`). That implementation independently pads
short semantic reports to the collection API capacity. No HIDAPI source is
included in the C# implementation. This is an API buffer policy, **not a claim
that Windows sends 49 bytes for ID1 on the bus, that it truncates to 32, or that
this ROM accepts the resulting transfer**. Those physical facts remain open.

The adapter opens only the inspected ROM path with read/write access and
`FILE_FLAG_OVERLAPPED`, then validates identity and full observed value-capability
shape on that same handle. The ROM's usages are ranges `1..1` for every ID;
they are not the reader's non-range `usage=id` fields. A 65-byte status buffer is
allocated for `ReadFile`, and the actual completed count and raw buffer are
logged separately. A valid 14-byte BLTS or the observed 65-byte API completion
with strictly zero padding can advance the workflow. An intermediate count,
nonzero padding, wrong tag, residue, failure status or disconnect fails the
attempt. The accepted log retains the actual count and separately identifies
the 14 semantic bytes and zero padding. There is no `WriteFile`, control-read
fallback or resend.

The pinned Rockbox loader sends the command and **all SB chunks**, then receives
BLTS on interrupt IN. The JUMP is already inside the canonical SB, so the host
sends no additional JUMP. Our order is command/chunks, terminal BLTS validation,
ROM handle release, bounded re-enumeration, exact reader INFO. A ROM disconnect
before validated status is preserved as a failure even if a reader later
appears; it never triggers a new download. After accepted status, normal ROM
disappearance is handled by the read-only enumeration wait. The new reader must
appear at the same complete PCI/USB location path on an identity-matched physical
USB parent. A versioned hash excludes optional ACPI aliases, which need not contain
a USB segment. More than one canonical path, missing/unsupported topology or
ambiguous interfaces fail closed. The private VID/PID alone cannot select a device.

A parent-owned kill-on-close Windows Job bounds synchronous native calls. It
attaches the worker before sending the request handshake. Cancellation signals
a named event checked between commands and before commit; after a 500 ms grace,
the parent terminates the owning process if necessary. Overlapped read storage,
event and `OVERLAPPED` remain owned until `GetOverlappedResult` observes terminal
completion. `CancelIoEx` alone never authorizes freeing them. Parent death closes
the Job and terminates its worker. An unconfirmed worker exit is explicitly an
incomplete attempt. No STOP is silently sent on cancellation or failure.

After transport is established, SRAM availability, actual ROM OTP policy,
ARM/MMU/cache handoff, reader re-enumeration and INFO identity, physical NAND ID,
read timing/full spare bytes, power stability, and return after this payload
remain distinct physical gates. In the 2026-12-10 trial, Windows successfully
submitted the pinned 7296-byte SB, received a matching successful BLTS in a
65-byte API completion, and then stopped at the old host length check. INFO and
STOP were not attempted. The user reported normal original-OS return after
removing USB and battery power. That proves recovery from this one attempt; it
does not establish reader INFO, its execution state, page reads, or STOP. The
existing target still refuses an MMU/data-cache handoff.

Primary API references:

- [HIDP_CAPS maximum report lengths](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/hidpi/ns-hidpi-_hidp_caps)
- [HIDP_VALUE_CAPS usage fields](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/hidpi/ns-hidpi-_hidp_value_caps)
- [HidD_SetOutputReport buffer contract](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/hidsdi/nf-hidsdi-hidd_setoutputreport)
- [Obtaining HID reports](https://learn.microsoft.com/en-us/windows-hardware/drivers/hid/obtaining-hid-reports)
- [USBPcap capture format](https://desowin.org/usbpcap/captureformat.html)

Additional primary implementation references:

- [Maintained HIDAPI Windows source](https://github.com/libusb/hidapi/blob/master/windows/hid.c), blob `7bdcb9c3a5090f6de349197fe731b9f937fbc2fa`; API padding policy only.
- [Cancelling pending Windows I/O](https://learn.microsoft.com/en-us/windows/win32/fileio/canceling-pending-i-o-operations)
- [Job object extended limits](https://learn.microsoft.com/en-us/windows/win32/api/winnt/ns-winnt-jobobject_extended_limit_information)
- [USB device location paths](https://learn.microsoft.com/en-us/windows-hardware/drivers/install/devpkey-device-locationpaths)
- [Device-tree property API](https://learn.microsoft.com/en-us/windows/win32/api/cfgmgr32/nf-cfgmgr32-cm_get_devnode_propertyw)
- [Interface-to-devnode size query](https://learn.microsoft.com/en-us/windows/win32/api/setupapi/nf-setupapi-setupdigetdeviceinterfacedetailw)
