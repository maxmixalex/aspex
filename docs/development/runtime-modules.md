# Paired Core and unloadable Shell

The optional `--split-shell` build emits one AXRT v2 file containing an
independently linked resident Core and a temporary Shell module. It requires
Bootstrap ABI 1.5. AXRT v1 remains supported by the new Bootstrap and by the
build tool. Installing a v2 Runtime requires that Bootstrap update; an older
Bootstrap must reject the unfamiliar format.

```sh
python integration/build_runtime.py --experimental-services \
  --instruction-set arm-thumb-v5tej --split-shell \
  --out build/runtime-pair --dist build/runtime-pair/dist --version 0x3010a
```

This is an explicit development profile until the combined artifact completes
original-OS acceptance. Host and ARM fixture contracts are separate evidence.

## One transaction, two code lifetimes

The outer 64-byte header keeps the Core image and relocation-table fields. Its
format is 2 and its flags remain zero. The four formerly reserved words contain
the Shell file length, Shell CRC32, private module ABI `0x10000`, and zero. A
complete AXRT v1 Shell package follows the Core relocation table. Core and Shell
versions must match; nesting is rejected. The outer CRC covers the entire pair.

Bootstrap installation, catalog inspection and execution check both complete
CRCs, both headers and every relocation site and target before accepting the
pair. The normal inactive-bank copy, readback, storage barrier, journal commit
and fallback selection apply to this single file. There is no independently
replaceable Shell pathname that could drift out of sync with Core.

Bootstrap keeps only the Core header, image and BSS in its execution allocation.
Relocation tables and the Shell package pass through bounded buffers. ABI 1.5
provides a private reader tied to the journal-selected protected bank and exact
outer header. Each read checks its extent and backing identity, then closes the
original file before returning. The reader borrows a Bootstrap stack context
only during the enclosing Runtime invocation. Updating the inactive bank does
not replace that context or change which Shell is reloaded.

The Core loads the Shell through the original allocator, applies only checked
internal relocations, verifies its complete CRC, zeroes BSS and publishes code
using the existing cache adapter. The module has an ARM entry; its portable
functions can use the existing ARMv5TEJ Thumb profile. It receives the ordinary
service table and private Shell operations for that synchronous call. There is
no imported symbol namespace, private MMU, exception handler or separate Shell
stack.

At application launch, Shell serializes its navigation, selection, preferences,
marks and clipboard into a versioned pointer-free snapshot. The resident frame
copies that snapshot and the requested path. Shell releases all its allocations
and returns `AX_SHELL_LAUNCH`. Only after its complete call stack has returned
does Core erase and free the Shell module, then allocate and run the AXF. After
application resource cleanup, image release and original display restoration,
Core reloads the same Shell and lends it the snapshot until the next return.
Failed loads and failed snapshots retain or clean up their owners explicitly;
an abandoned launch request never executes.

## Memory accounting

Rev19148 class 0 contains 75 physical 4096-byte pages, or 307200 bytes. Its
ordinary large-allocation path retains a five-page floor. These fixed counts
do not describe current free heap or guarantee the next allocation. Original
OS owners, resident code, Shell state, filesystem working memory, AXF image,
BSS, declared stack and application allocations share the pool.

The initial mixed split build reduced the Core allocation from the previous
monolithic 32-page request to 23 pages. Its Shell used a separate nine-page
allocation that is absent during application execution. Later changes must be
measured from their exact artifact: a whole-file byte count cannot describe the
resident Core, and the sizes of separately rounded allocations must be added
when both owners are live. The deferred Shell state also releases approximately
8 KiB before launch, preserving only the compact resident-owned snapshot.

This does not make the current full Eigenmath image fit. A 67-page fixed CAS
allocation exceeds even the optimistic `75 - 23 - 5 = 47`-page remainder before
other OS owners or CAS working heap. Splitting ordinary allocations does not
add physical pages. Further reductions require explicit code and data ownership
changes; neither larger quotas nor reduced required stacks establish success.

## Verification

The production ARM Bootstrap gate covers pair validation, atomic publication,
Core-only allocation, backing-reader bounds and identity, CRC and relocation
failures, and continued v1 fallback. The private module contract checks all
eight raw alignment offsets, three relocation batches, exact relocated words,
BSS initialization, short reads, allocation and publication failure, and complete
allocation erasure. Session tests separately require Shell module retirement
before deferred AXF loading and preserve snapshot ownership across repeat runs.
The existing startup, mixed-instruction and file-inspection contracts remain
required. Actual original-OS entry, rendering, USB, file durability and long
sequence results must be recorded for the final combined candidate.
