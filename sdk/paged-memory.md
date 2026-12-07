# Optional explicit paged storage

Select `"sdk_libraries": ["paged"]` to link `libaspex_paged.a` into a particular
AXF. Applications that do not select it gain no paging code, cache or global
arena. The library operates on an opaque store, byte offsets and short-lived
page views. It does not alter `malloc`, `new`, original OS page tables, exception
vectors, the scheduler, or another application's memory.

## Original OS evidence and decision

The maintained [allocator investigation](../docs/development/original-memory-adapter.md)
already establishes these Rev19148 facts:

| Evidence | Supported use |
| --- | --- |
| Status-returning `0xEF4C1`, then `0xEF676` | Existing raw allocations can return failure to the application. |
| Large allocation path `0xEF8DA → 0xEFA1C` | The original allocator retries its page allocator and cache reclaim. This alone does not establish writable user-data swap semantics. |
| 4096-byte count in a 16-bit descriptor field at `0xEF91C` | One raw allocation is bounded by `0x0FFFF000`; physical availability and fragmentation impose separate limits. |
| `0xEF40F` failure path reaches the original UI unwinder | SDK allocations must keep using the verified status adapter, not this convenient wrapper. |
| [Observed instruction-page request and NAND-mutex cycle](../docs/development/nand-resident-call.md) | The original OS has a pager. Entering NAND-dependent code under an original OS lock can deadlock. |

The published evidence does not establish a safe API to map an arbitrary
writable application buffer to a chosen NAND backstore, recover its page faults,
or preserve normal C/C++ pointer lifetimes under memory pressure. It also does
not prove that the original OS lacks such internal functionality. Reusing the
verified heap and FAT services is supported; promising transparent NAND-backed
`malloc/new` is not. This optional library therefore performs explicit transfers
in ordinary application-thread calls. There is no second MMU, pager thread,
RTOS, swap/zram subsystem, POSIX `mmap`, or process isolation.
The [bounded upstream comparison](../docs/development/memory-paging-research.md)
also explains why ExistOS's owned MMU, page-fault task and FTL cannot be reused
as a stock-OS allocator wrapper.

## Ownership and lifecycle

`axp_create(api, config, &store)` requires optional system service
`AX_SERVICE_TRANSIENT_FILES` version 1. It returns `AX_E_UNAVAILABLE` when that
service is absent, including ABI 1.7. The runtime creates an exclusive temporary
FAT file and returns an ordinary scope-owned file handle. It deletes the file on
close and during invocation cleanup. While the app runs, a failed close/deletion
remains owned for explicit retry. At scope end the runtime attempts each record
once. A permanently damaged or dirty volume can leave a clearly named
`/System/Temp/A<app-id>-<token>.TMP` orphan: cleanup returns `AX_E_IO`, retires
the already-closed stream metadata, and allows the application to return. It
never silently reports deletion, spins forever, or schedules later pathname
deletion after host exposure. No application callback is needed after its AXF
code is unloaded. Orphan recovery is an explicit file inspection/removal task;
do not delete unrelated files solely because a name looks similar.

The library allocates one bounded raw block through the runtime. Cache frames,
frame records, control and a four-byte-per-logical-page slot map all fit that block.
No allocation occurs during a cache miss. The backend and FAT layer have their
own scope allocations, outside `allocated_ram_bytes`. The map describes pages
successfully written by this store; untouched logical bytes read as zero.

An open backstore participates in the ordinary volume handle ownership rules.
USB MSC cannot acquire the volume while it is owned. Do not call storage
transfer/resize with a live store. All calls are synchronous on the regular
application thread, with the original OS pager and interrupt state inherited.
Never call from an interrupt, another thread, an original OS lock-held path, or
a reentrant callback. The library acquires no original OS locks.

`axp_destroy(&store)` deliberately discards unflushed transient data and deletes
the backstore. It does not perform wasteful final page writes for a file that
will be removed. Outstanding pins return `AX_E_BUSY` without starting cleanup.
If close fails, the store enters a closing-only state; call destroy again to
retry. A successful destroy nulls the caller's owner pointer. A forgotten store
is invalid after application return, when the runtime owns final cleanup.
Cleanup is not a promise of deletion on damaged media, power-loss orphan
recovery or secure erasure. An original close error is returned even if file
deletion subsequently succeeds; one explicit retry then retires that marker.
An injected backend's failed release must leave its allocation intact. If
opening the file and releasing the provisional allocation both fail during
create, the library returns the original open error with a closing-only owner.
Always destroy a nonnull owner, including after a create failure. Destroy then
retries only allocation release, without closing a file that was never opened.

## Configuration and access

```c
#include "aspex_paged.h"

struct axp_config config = {
    sizeof(config), 1024u * 1024u, 4096u, 2u, 16u * 1024u
};
struct axp_store* store = 0;
ax_status status = axp_create(api, &config, &store);
if (status == AX_OK) {
    unsigned char value[6] = {1, 2, 3, 4, 5, 6};
    ax_u32 completed = 0;
    status = axp_write(store, 4093, value, sizeof(value), &completed);
    /* completed describes the committed in-cache prefix on any later error. */
}
ax_status closed = store ? axp_destroy(&store) : AX_OK;
/* Report status/closed; retry failed cleanup while the invocation lives. */
```

Logical size is positive and its extent rounded up to whole pages must fit
`0x7FFFFFFF` bytes. Page size is a power of two from
512 through 65536 bytes. Cache size is 1 through 1024 pages and cannot exceed
the logical page count. `ram_limit_bytes` is required and checked before
allocation. `axp_required_ram` reports the exact library allocation for the
current target ABI; it is not a physical RAM/free-memory query.

`axp_read` and `axp_write` split transfers across page boundaries. Ranges are
validated before touching a buffer; a later I/O failure reports the successfully
copied prefix through `completed`. They are not multi-page transactions. Buffers
must be valid nonoverlapping caller-owned storage for the entire request.

`axp_pin(store, offset, AXP_READ/AXP_WRITE, &view)` exposes only the remainder of
one page. `view.bytes` is shorter on the final logical page. A read view must not
be modified. A write view marks its page dirty immediately. Release with
`axp_unpin`; the pointer then expires and a later miss may reuse that cache
frame. There is at most one outstanding pin per page, and all-pinned caches
return `AX_E_BUSY`. Views carry an ownership/generation token; copied or already
released views are rejected. Ordinary C pointers cannot be retained instead of
logical offsets.

Empty frames are preferred; otherwise deterministic round-robin selection skips
pins. Dirty victims are fully written before reuse. Short I/O is retried; zero
progress, impossible counts, and negative statuses fail the operation. A failed
write retains the dirty resident copy, allowing a later complete rewrite. A
failed read leaves that candidate frame invalid. `axp_flush` requires no pins
and writes dirty pages, but it is not a storage durability barrier.

The backing file uses the existing signed 31-bit seek/count contract. Newly
backed pages append compact sequential slots; a logical high-page eviction
never seeks to its logical offset or zero-fills that entire gap. The final
logical page is zero-padded to one full backing page. A partial failed append
is retried at the uncommitted slot; its dirty cache page remains authoritative.
This costs four metadata bytes per logical page and at most one page of final
padding. A random dirty rewrite still writes a complete page. FAT allocation,
directory updates, dirty headers and original storage mapping add separate
write amplification. `write_bytes` counts only transfers requested by this
library, not those lower-layer writes or physical NAND program/erase traffic.

Logical capacity and a successful create do not reserve disk space, guarantee
latency, or guarantee later writes. NAND wear, available FAT space and original
storage errors remain real limits. This is intended for explicitly structured large
arrays, tiles or working sets with localized access, not arbitrary object graphs
containing raw pointers.

## Counters and evidence boundaries

`axp_get_stats` reports requested logical bytes, exact library allocation,
cache bytes, metadata bytes, live frame counts, backed-page count, hits, misses,
evictions, completed page reads/writes, transferred bytes and error counts.
Counters saturate at `UINT32_MAX`. Byte totals include successful partial I/O;
page totals require complete operations. Misses include failed loads. These are
library observations, not physical NAND traffic, resident physical RAM, free
heap, calibrated milliseconds, throughput or FPS.

The host test uses real temporary files, an independent byte-array reference and
1,500 deterministic random cross-page operations under AddressSanitizer and
UndefinedBehaviorSanitizer. It also covers short transfers, pinned-cache
pressure, zero pages, stale views, bounded RAM/OOM, full media, partial I/O
failures with recovery, host-ownership exclusion, failed cleanup retries and
transient discard. Fixture counters verify all allocations and files are
released. These contracts are separate from target ARM execution, original-OS
model acceptance and physical device measurements.

An additional host integration test executes the real FatFs implementation,
runtime file/resource scopes and default SDK adapter. It checks exclusive-name
collisions, scope-abandoned cleanup, closed-pending token rejection, preserved
close errors, a real exchange durability failure, dirty-volume orphan retention,
and absence of automatic pathname deletion after host ownership changes.

The real FatFs test also writes the last logical byte of a 1 MiB store first.
With a 4096-byte page, this extends the backing file to exactly 4096 bytes.
The test separately instruments writes at the actual container backend:

| Operation | Modified bytes | SDK page-transfer bytes | Container-backend write bytes |
| --- | ---: | ---: | ---: |
| First high-page write and flush | 1 | 4096 | 6656 |
| Rewrite and flush of that page | 1 | 4096 | 5632 |

These deterministic fixture values include FAT/container metadata traffic in
the last column and exclude file creation/close. They are not physical NAND
program bytes or a universal amplification ratio. The host contract also
injects a partial append failure, commits another page into that unused slot,
then retries the original dirty page into a later slot; all contents remain
correct. A partial final logical page is padded with zeros on disk.

The independent [Memory Benchmark AXF](examples/memory-benchmark/README.md)
executes 256 KiB and 1 MiB logical workloads with an 8 KiB cache. Its separate
bounded allocation trial measures ordinary request success/failure at the time
of the run. It does not label a fixture heap or requested logical size as
physical RAM. Target ARM API-boundary tests are distinct from original-OS
execution; every original-OS result must identify the exact AXF and Runtime.

```sh
python -m unittest tests.test_sdk_paged tests.test_sdk_libraries -v
python -m unittest tests.test_sdk_paged_runtime tests.test_system_services -v
python sdk/build_libraries.py --library paged --out build/paged
```
