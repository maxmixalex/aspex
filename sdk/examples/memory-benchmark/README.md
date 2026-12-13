# Memory Benchmark AXF

An independent application for the optional `paged` SDK library. Its minimum
ABI remains 1.7 so it can display **PAGING SERVICE UNAVAILABLE** on older
runtimes. A usable run requires optional transient-file service v1 and an
available writable FAT volume. It never requests the storage mutation table.

F1 starts a 256 KiB logical store; F2 on the first screen selects 1 MiB. Both
use two 4096-byte cache pages and a 16 KiB library allocation limit. The workload
writes a deterministic byte pattern, flushes dirty cache pages, verifies the
entire logical store, performs 128 reads crossing page boundaries, and verifies
the all-pinned and library-limit guards. F6/ON cancels between bounded chunks.
These guards do not claim physical RAM exhaustion.

F4 runs ordinary allocation trials at 1, 4, 8, 16, 24, 32, 48, 64, 96, 128,
192 and 256 KiB. Each successful allocation has both ends of every 1 KiB span
written and checked, then is freed before the next request. The first failure
stops the ladder; one 1 KiB allocation/release checks recovery. Results state
the largest tested successful request and first failed request, with zero
meaning no failure was found through 256 KiB. They are not an exact maximum
contiguous block, total physical memory or free heap. The AXF itself remains
resident throughout. F4 repeats; F5 returns to the menu.
Displayed requests are application payload bytes; runtime scope metadata and
original allocator page rounding can require additional storage.

Result screens report exact logical/library/cache bytes, verified bytes, page
reads/writes, hits/misses, evictions, transfer bytes and errors. F2 changes the
counter page; F1 repeats the same workload. F3 retries a failed close. F6 returns
to Shell; the runtime then owns any remaining cleanup. A successful workload
with failed cleanup is displayed as an error. No host wall time, guessed
milliseconds, FPS, physical RAM or NAND traffic is displayed.

Frames optionally request display service v1. `DISPLAY STATUS 0` means the
original transfer request returned, not LCD/DMA completion. `DISPLAY STATUS 6`
means the service is unavailable on the older Runtime or unverified active
display configuration. The application keeps drawing with the existing
configuration; it does not replace presentation with the legacy redraw call.
Other presentation errors abort the operation. Legacy managed redraw is used
only when returning to Shell, to restore the original UI.

The store is transient. Success, cancellation and ordinary errors close and
delete it. Permanent damaged-media cleanup can leave the explicitly reported
runtime error and a named `/System/Temp` orphan; see
[paged-memory.md](../../paged-memory.md). Power-loss recovery and physical
device acceptance require separate evidence.

```sh
python apps/build.py --manifest sdk/examples/memory-benchmark/manifest.json \
  --out build/memory-benchmark --dist build/memory-benchmark/dist
```

Compilation and host contracts do not establish original-OS or hardware
execution. The target receipt must identify the exact AXF, runtime and input
volume, show the result counters and cleanup, return to Shell, and repeat the
application without retained backstores or allocations.
