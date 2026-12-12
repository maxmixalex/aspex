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

## Experimental service-margin admission

The Runtime builder accepts `--experimental-memory-reserve` for an isolated
candidate. It is disabled by default. After a successful original allocation
and pointer guard, the candidate executes the resident read-only class-0 query
at `0x2BA6F`. It rejects the new block if fewer than seven not-locked pages
remain, or if the result exceeds the verified 75-page pool. Rejection uses the
raw release before publishing the live-allocation increment and returns NULL.
Existing blocks remain owned, and ordinary release is never gated by this
policy. Bootstrap, default Runtime builds, original allocator flags, original
five-page reserve, and all close/sync/recovery paths retain their behavior.

This is a conservative admission experiment, not a general filesystem or GUI
memory guarantee. A bounded original-firmware model trace started a storage
sync with six not-locked pages, retained one new heap page, then failed a distinct
2048-byte request. Three one-page allocation attempts acquired virtual and
physical pages but temporarily reduced the class-0 count to four. Original code
at `0xF0324` compared that count with five and rolled back each attempt. The
status allocator returned `0xF0303001`; its original throwing wrapper entered
error handling and reset. Thus two extra pages beyond the original five are a
necessary lower bound for that trace. Seven is not proven sufficient for every
storage/cache, fragmentation, scheduling, or GUI state. Not-locked pages can be
owned by the original cache; the value is not free physical RAM.

The kernel query reads the initialized original class descriptor's u16 field at
offset 20 and returns zero for an absent descriptor. It has no allocation, write,
lock or call instruction. Like the original allocator, it requires the verified
Rev19148 firmware and initialized original heap/pager state; it is not an
arbitrary-pointer validation service or a reservation against concurrent work.

`integration/tests/check_memory_reserve.py` runs the compiled candidate's actual
ARM adapter with an independently authored assembly query semantic fixture, compiled
for the test, against synthetic original allocation boundaries. The public test
contains no original firmware instruction bytes and does not claim to execute
the original query. Private original-code and original-OS acceptance evidence
remain separate. It checks the seven-page threshold, original status and
pointer failures, raw/counting release, retained prior ownership, rejection of
small as well as page-sized requests, and later small-request recovery. These
fixtures do not establish original-OS rejection/cleanup acceptance. That requires
the unchanged 17-page C++ workload to return a normal error, preserve its prior
file, restore the Shell, and complete original HID and normal OFF in a separate
independently audited run. The candidate must not replace required synchronization
with success or be described as a general solution to original internal OOM.

For the contract gate, build a separate candidate with
`--experimental-memory-reserve` and keep its `dist/aspex-runtime.axrt` inside
the build directory. The test also needs the selected ARM compiler/binutils
prefix to assemble the authored semantic fixture:

```sh
poetry run python integration/tests/check_memory_reserve.py \
  --build-dir build/gates/memory-reserve \
  --toolchain-prefix arm-none-eabi- \
  --out build/gates/memory-reserve/memory-contract.json
```
