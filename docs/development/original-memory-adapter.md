# Original memory allocation adapter

Native allocation failures must return to the application without escaping its
resource scope. Rev 19148's convenient wrapper at `0xEF40F` does not provide
that contract: on failure it enters the original calculator UI error path.

## Verified Rev 19148 control flow

The pinned original image contains the following Thumb entry points. Addresses
include the Thumb state bit when used as function pointers.

| Address | Contract used by Aspex |
| --- | --- |
| `0xEF4C1` | Status-returning allocation: `int(void **out, u32 bytes, u32 mode, u32 flags)`, with the same final arguments `1, 2` used by the original wrapper. A successful return transfers ownership. |
| `0xEF3D1` | The original returned-pointer guard. |
| `0xEF50F` | Raw release before the original wrapper's allocation counter has been incremented. |
| `0xEF3FB` | Normal release; decrements the original allocation counter and frees the block. |
| `0x1939C` | The original live-allocation counter. |

The throwing wrapper at `0xEF40E` calls the status allocator, then the guard. Its
failure branch enters `0xEF3B8`, posts original error 43, releases the reserve at
`0x91B4`, and calls the interpreter/UI unwinder at `0x13AEB8`. This is unsuitable
for an SDK `malloc` failure or a loader allocation failure.

The lower status path is `0xEF4C0 → 0xEF676`. Large allocations continue through
`0xEF8DA → 0xEFA1C`; the latter retries the original page allocator and stock
cache-reclaim mechanism, then returns its status. Those failure paths do not
invoke the UI unwinder. Observed status constants include `0xF0303002` for
invalid allocator arguments and `0xF0303003` for unavailable allocation
resources. Other nonzero statuses are also failures; Aspex does not assume only
one numeric out-of-memory result.

## Adapter behavior

`ax_stock_allocate` initializes the output pointer, calls the original status
allocator, and returns `NULL` on any nonzero status. A failure may already have
rolled back a partly prepared block, so the adapter never frees an output from
a failed call. A successful block must pass pointer-range validation and the
original guard before the original counter is incremented. A rejected successful
block is released through the raw entry without decrementing that counter.
Normal successful allocations remain paired with the existing original release
wrapper. Main-interpreter-thread and inherited pager/interrupt-state requirements
are unchanged.

Allocation descriptors store their 4096-byte page count in a 16-bit field at
`0xEF91C`. Consequently a single request above `0x0FFFF000` bytes cannot be
represented safely and is rejected before entering the allocator. This is a
format limit of the original allocator, not a chosen application memory quota.
Actual memory availability and fragmentation remain decisions of the original
OS. Zero-size allocations return `NULL` without calling the allocator.

## Regression boundary

`integration/tests/check_memory.py` runs the actual Bootstrap adapter instructions
with explicit original-service boundary fixtures. It verifies ARM/Thumb calling
conventions, preserved registers, status failures, the normal counter pair,
guard rejection, pointer overflow, zero size and page-count bounds. The normal
Bootstrap and Runtime builds use the same C adapter.

```sh
poetry run python integration/tests/check_memory.py \
  --build-dir build/reproduced/bootstrap \
  --out build/reproduced/bootstrap/memory-contract.json
```

These contracts are separate from original-OS exhaustion and recovery acceptance.
An independent native application must also fail a representable allocation,
complete a subsequent small allocation/read/write/release, and return normally
in the original OS. Physical memory exhaustion and recovery require a separate
device result.
