# C# HID metadata v2

This independent tool extends the existing C# descriptor inspection with
`HidP_GetValueCaps`. The delivered twelve-API preflight and its source are
unchanged. This directory is a review/build candidate; distribute a runnable
ZIP only after its dedicated Windows CI and artifact review pass. Physical
report transfers and reader execution remain outside this tool.

The ZIP build contains `Aspex.HidMetadataV2.exe` (AnyCPU), its corresponding C#
source, project, Framework configuration, local build command, a launcher,
license and member hashes. It uses the .NET Framework 4.x already present on
Windows 10/11. Python, an SDK installation, administrator privileges and driver
replacement are not required. The launcher preserves the console result and
writes a new timestamped JSON file alongside the executable. It does not
change the calculator's mode or firmware.

## Meaning of the report

The new schema is `aspex.windows-hid-metadata.v2`. Existing aggregate
`capabilities` remain available. Each device additionally has three
`value_capabilities` records, for input, output and feature reports:

- `collection_max_bytes` is the Windows collection maximum, including the
  report-ID byte required by Windows. It is not a per-report USB wire length.
- `advertised_value_caps` and `returned_value_caps` count structures, not
  report bytes. A mismatch produces a partial report; unfilled slots are never
  decoded.
- `value_caps` retains each parser entry in order: report ID, usage page,
  alias/range flags, link collection, bit width, report count, signed logical
  and physical limits, raw unit fields and the active range/single usage
  union. Reserved bytes are omitted.
- `value_field_bits` is only `BitSize * ReportCount` for that capability.
  Aliases, buttons, constant padding and missing bit offsets mean that adding
  these fields cannot establish a complete report's wire length.
- `reports` groups capability indices by report ID without merging aliases or
  summing field widths. Every group's `wire_bytes` remains null;
  `wire_lengths_known` and top-level `report_wire_lengths_verified` stay false.
- `button_caps_not_inspected` records the aggregate number of button
  capabilities. This version does not call `HidP_GetButtonCaps` or read a raw
  report descriptor. It does not claim a full descriptor layout.

A failure in one report type preserves the aggregate capabilities and results
from other types, while setting device/report status to `partial`. An empty
matching-device list means no known collection was found. The program never
turns a metadata match into transport authorization. All report-I/O counts,
ROM/download counts and acceptance flags remain zero/false.

Observed ordinary and ROM collection maxima from the earlier tool were
64/64/0 and 65/49/0. Those observations do not supply the per-ID fields this
new version is designed to inspect. Synthetic fixtures are identified as
fixtures and are not substituted for physical observations. No Rev17818
firmware or calculator payload is included.

## Native boundary and bounds

The executable declares exactly 13 native metadata/ownership exports: the
original 12 plus `HidP_GetValueCaps`. DLL loading is restricted to System32.
Known paths are filtered before opening, then VID/PID attributes are checked
again. Desired access is 0, sharing is 3, disposition is `OPEN_EXISTING` (3),
and flags are 0. Device paths and serial suffixes are omitted from JSON; only
a local SHA-256 of the normalized path is recorded.

`BOOLEAN` is one byte, `NTSTATUS` and `HIDP_REPORT_TYPE` are four bytes,
`ValueCapsLength` is a `ref ushort`, and handles/pointers use `IntPtr`.
`HIDP_VALUE_CAPS` is expected to occupy 72 bytes on x86 and x64. Selected
expected offsets are report ID 2, bit size 18, report count 20, unit exponent
32, logical minimum 40 and union 56. These expectations must match the actual
Windows SDK probe before the build is released.

Enumeration is limited to 4096 interfaces and 64 known matches. Interface
detail buffers are limited to 65536 bytes; each report type accepts at most
64 value-capability entries (4608 bytes plus a checked 16-byte guard). Zero
entries skip the parser call. Count limits and returned counts are checked
before decoding, and all allocated storage, preparsed data and handles have
cleanup paths. Each captured worker stream is bounded at 1 MiB. The default
worker deadline is 20 seconds, configurable from 1 to 30, followed by at most
2 seconds waiting after termination. Timeout output states whether the worker
actually exited. Existing JSON files are never overwritten.

If inspection does not complete, retain its JSON/status. The program performs
no fallback transport and requires no calculator-side recovery action. A
filesystem failure occurs before any device handle is opened. Native error
messages do not expose the device path.

## Build and validation

`build.cmd` uses the existing Framework compiler and writes a separate
`rebuilt` directory, followed by an offline layout check. The MSBuild project
also targets Framework 4.5.2/C# 5. Neither local build path overwrites the
packaged EXE or inspects a device.

The dedicated workflow builds x86 and x64 fixtures with warnings as errors.
It checks the exact import/signature allowlist, identity and access rules,
zero/count/guard/error branches, per-type partial results, owner cleanup,
alias grouping, signed limits, output preservation, subprocess timeout and
package hashes. `abi-probe.c` is independently compiled against Microsoft
Windows SDK headers on each architecture; it checks 50 layout/width fields,
links the exact parser function-pointer signature without calling it, and
emits two populated native structs. The managed fixture must decode all
fields and both union forms correctly from those SDK-generated bytes.

A final bounded run enumerates metadata on the Windows CI host. A host with
no matching calculator can validate process/ABI behavior, but cannot exercise
`HidP_GetValueCaps` on a physical calculator. The build receipt records this
limit and exact compiler, source, EXE and fixture hashes. No such Windows
result is claimed until the workflow actually passes. The old preflight build
inputs are pinned separately and checked before compilation.

Official primary references:
[HidP_GetValueCaps](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/hidpi/nf-hidpi-hidp_getvaluecaps),
[HIDP_VALUE_CAPS](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/hidpi/ns-hidpi-_hidp_value_caps),
[HIDP_CAPS](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/hidpi/ns-hidpi-_hidp_caps).
