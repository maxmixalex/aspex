# Windows ROM status completion review

The December 10, 2026 Rev17818/Windows 10 trial exposed a host parsing defect.
Windows completed `ReadFile` with the collection's 65-byte input capacity, while
the old parser accepted only the 14 semantic BLTS bytes. All status fields
were valid and all 51 following bytes were zero. Rejecting this particular
completion did not indicate a failed SB download or a failed NAND operation.

## Evidence boundary

The single attempt sent one command and 152 data reports carrying the complete
pinned 7296-byte SRAM image. Every output call succeeded. The terminal status
had report ID 4, the BLTS signature, the exact nonzero transaction tag, zero
residue, and successful status. Both the completed count and API buffer length
were 65. The old host then raised `ROM status completion length is not
established`, before opening the re-enumerated reader or issuing INFO/STOP.
Its worker exit was observed. The user subsequently confirmed normal original
system return after full removal of USB and battery power.

The private 507-record log is retained with SHA-256
`e964b2d8bf95db2cabda034d7cc9ae2f6c935ea5d5e8153a1ce2203c8a6facd6`.
It and device-specific metadata are not included in this repository. This is
evidence for Windows transport completion and recovery from one attempt. It
does not establish payload execution, INFO identity, physical NAND geometry,
page acquisition, or STOP acceptance.

## API and protocol interpretation

Microsoft defines `HIDP_CAPS.InputReportByteLength` as the maximum collection
input size including the report ID. Its HID client sample passes that capacity
to `ReadFile` and checks the returned count against the same value. These facts
support treating Windows API buffers separately from the compact BLTS semantic
structure; they do not establish this device's USB bus packet length.

The pinned protocol reference already establishes the 14-byte ID4 BLTS layout.
The new policy admits exactly two representations:

| Completed bytes | Required validation |
| --- | --- |
| 14 | Exact BLTS ID, signature, matching tag, zero residue and success; bytes outside the completion are ignored |
| 65 | The same semantic checks, exactly 65 bytes of available API capacity, and all bytes 14 through 64 zero |

Counts 15 through 64, incomplete or oversized buffers, zero or mismatched tags,
nonzero residue, failed status, and any nonzero received padding still fail.
This does not expand device selection, payload identity, memory ranges, NAND
operations, retries, or transport API routes. The accepted event records the
actual completion count, semantic size, padding size, and an unknown bus size.

## Verification

Pure managed contracts check each of the 51 padding positions independently,
each semantic byte under both completion forms, every intermediate completed
count, and truncated capacities. They also verify that bytes outside a
14-byte completion are ignored. Fake-transport contracts preserve the actual
65-byte count in accepted and rejected logs. Both valid forms run the same
INFO-only workflow with zero page reads, matching physical-port selection,
bounded re-enumeration, STOP acknowledgement, and both transport disposals.
Invalid received padding prevents opening the reader.

These are offline contracts. A rebuilt Windows candidate must pass the x86,
x64, and independently rebuilt packaged checks before another separately
authorized physical trial. The SRAM payload is unchanged.

## Primary references

- [Microsoft HIDP_CAPS](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/hidpi/ns-hidpi-_hidp_caps)
- [Microsoft HID client sample](https://github.com/microsoft/Windows-driver-samples/blob/main/hid/hclient/report.c)
- The pinned BLTS source and hash recorded in [ROM protocol review](ROM_PROTOCOL.md) and `../references.json`.
