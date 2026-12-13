# AXF application format and lifecycle

AXF is the independently built application container. AXF v2 adds presentation
metadata and an explicit GUI entry kind. The loader also accepts existing v1
packages, with their original 128-byte header and no metadata. AXRT is a
separate container for the externally stored Runtime; an AXRT file is not an
application and must not be installed with the AXF manager.

The binary contract is implemented by `include/ax_loader.h`, `src/loader.c`, and
`tools/axf.py`. `tools/arm_image.py` at the project root validates ELF inputs for
both container packers. The package CRC detects corruption, not authorship.

## Header

All integers are little-endian. The base header is exactly 128 bytes.

| Offset | Type | Meaning |
|---|---|---|
| 0 | byte[8] | `AXF5APP\0`; retained for v1 compatibility |
| 8 | u16 | Container version: 1 or 2 |
| 10 | u16 | Header size: 128 |
| 12 | u32 | ARM926EJ-S architecture tag `0x00050926` |
| 16 | u32 | Required public ABI, major in high 16 bits |
| 20 | u32 | Platform profile `AXC6`, `0x36435841` |
| 24 | u32 | Minimum Core service version (distinct from the AXRT module release); v2 requires at least `0x00010004` |
| 28 | u32 | Stable application ID, 1 through `0x7fffffff` |
| 32 | u32 | Monotonically increasing application version, same numeric range |
| 36 | u32 | Required API capabilities |
| 40, 44, 48, 52 | u32 each | Image, text, read-only-data, initialized-data sizes |
| 56 | u32 | Zero-initialized BSS size |
| 60 | u32 | ARM entry offset within text |
| 64 | u32 | Number of relocation offsets |
| 68 | u32 | Requested private stack bytes, positive and 8-byte aligned |
| 72 | u32 | Reserved workspace bytes: zero; use API memory allocation |
| 76 | u32 | `align8(image + BSS) + stack` |
| 80 | u32 | Synchronous-return lifecycle value: 1 |
| 84 | u32 | CRC32 of the whole file, treating these four bytes as zero |
| 88 | byte[32] | Nonempty printable ASCII internal name, NUL-terminated/zero-padded |
| 120 | u32 | v2 metadata bytes; zero for v1 |
| 124 | u32 | v2 entry kind: 0 legacy arguments, 1 GUI with no arguments |

The layout after the header is metadata, image, then the relocation-offset
array. Metadata is a multiple of four bytes. Text, rodata, data and BSS sizes
are also multiples of four. The payload image contains text, rodata and data,
contiguously linked from address zero. BSS is allocated and cleared on load.

The current AXC6 Runtime binds to the verified Rev19148 ARM image. Reusing the
public ABI on a new firmware requires a verified stock-service adapter and
profile; changing a displayed revision number is insufficient.

## Metadata TLV

Each item is `type:u16, flags:u16, value_bytes:u32`, followed by the value and
zero padding to a four-byte boundary. Flags must currently be zero. Unknown
item types with zero flags are preserved and skipped; known types cannot be
duplicated. The metadata reader exposes the original encoded bytes so Catalog
adapters can preserve extensions without reconstructing the format.

| Type | Value |
|---|---|
| 1 | Nonempty UTF-8 display name, without a NUL byte; required in v2 |
| 2 | UTF-8 description, without a NUL byte |
| 3 | `width:u16, height:u16, format:u32, pixels`; format 1 is row-major mono1 |

A mono1 row occupies `ceil(width / 8)` bytes. The least significant bit is the
leftmost pixel. Width and height must be nonzero, and the payload must have
exactly the implied size. The examples use 16 × 16 icons. AXF itself imposes no
arbitrary short description/display-name limit. The original Apps UI has its
own name representation, which the Catalog adapter handles separately.

## ARM and relocation rules

The packer accepts resolved ELF32 little-endian ARM EABI5, soft-float,
ARMv5TEJ attributes, and ordinary ARM function entries. Thumb code or unresolved
external imports are rejected. The SDK imports services through the API table,
not by linking the Runtime or embedding original-OS addresses in applications.

Every stored relocation is a sorted, unique, word-aligned image offset. Its
unrelocated u32 value must point inside the image/BSS extent. Loading adds the
allocated base address. Already-resolved ARM relative branches and REL32 values
remain unchanged. `R_ARM_TARGET1` is supported as ABS32 when linked with the
SDK's explicit `--target1-abs`, which is needed by newlib init/fini arrays.
Unsupported allocated ELF sections and relocation kinds are rejected.

Loading validates the header, metadata, CRC, exact EOF, relocation sites and
targets before publishing executable memory. The Runtime obtains image and
stack memory from the original OS allocator, clears BSS, and runs the original
cache-clean/drain and I-cache invalidation routines. AAPCS registers, stack
return and guard words are checked around the synchronous call. These checks
do not isolate native code from the shared original-OS address space.

## Resource requirements

There is no longer a four-app, 8 KiB file, 32 KiB image, 8 KiB stack or 48 KiB
load-memory policy cap. Package/transfer lengths must fit the signed 32-bit
byte-count interface. Arithmetic, allocation extents, image alignment and
private-stack alignment are checked before using the original OS allocator.
The stack must contain at least one aligned 8-byte unit; selecting enough stack
for an application is the developer's responsibility, not a guarantee provided
by that structural minimum.

Available storage and the original heap decide whether a specific application
fits. Peak memory includes the external Runtime, application image/BSS/stack,
loader guards/alignment (31 extra allocated bytes), temporary metadata,
directory records, application allocations, and the original OS's own work.
Successful small examples are not a promise that every representable package
will fit a calculator.

## Installation transactions

Application slots are allocated as the directory grows. The original four slot
filenames and journal layout are retained, so installed v1 applications remain
readable. A pair of CRC-protected directory records stores the current extent;
absence of both records selects the legacy four-slot starting extent. Removed
slots are reused. The directory is bounded by representable file IDs and actual
heap/storage availability, not a configured application count.

Each slot has two application banks and two 40-byte `ACM6` journals. An install
or update validates the staged package, streams it into the inactive bank,
reopens and validates the actual stored bytes, invokes the backend storage
barrier, then advances the inactive journal. The Rev 19148 backend commits both
the original filesystem cache and NAND mapping state; a pre-publication barrier
failure leaves the previous journal selected. Same or older versions are
rejected with `AXL_E_VERSION` (-13).
Updating a disabled app preserves its disabled state. Removal first commits a
tombstone, then truncates both package banks using verified stock open/write/
close services. User data stays in the app's separate private namespace.

Staging also has two banks and two small CRC-protected journals. `BEGIN` starts
a new empty stage. `axl_put_bytes(io, offset, data, count)` requires the exact
committed offset. It copies the committed prefix through a 512-byte working
buffer, appends the supplied chunk, then commits the new length/bank. A failed
inactive-bank write leaves the old stage intact. A zero count is a validated
no-op at the current offset. The old u16 `axl_put` remains supported.

This uses no unverified seek, append, rename or unlink primitive. Consequently,
repeated chunk installation copies the previous prefix and has quadratic total
I/O in package size for a fixed chunk size. It is memory-bounded, not a promise
of constant-time appending. The public installer uses larger hex chunks to
reduce interpreter calls and this copying cost.

Unknown journal I/O errors never count as absence and never silently select an
older version. Known structural corruption may be a torn inactive journal and
can fall back to the other valid generation. A journal close/readback failure
can leave commit status uncertain; query the manager again before retrying.
`axl_receipt.committed` signals a confirmed logical app-state commit, including
removal whose subsequent bank truncation fails. The dispatcher then synchronizes
the original Apps Catalog with the manager's authoritative records and attempts
a final storage barrier even when a later step reports an error. An error after
publication does not imply that the logical commit was rolled back. Neither a
logical receipt nor a zero original-media status substitutes for cold-restart
file verification or a physical power-failure test; see
[the storage architecture](../docs/architecture.md#transactions-and-persistence).

`axl_enumerate` exposes active and disabled entries. Metadata slices are borrowed
only during its callback. `axl_metadata_read`/`axl_metadata_free` provide explicit
ownership for a single installed application's metadata.
