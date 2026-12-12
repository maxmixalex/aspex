# C numeric workers

This independent AXF demonstrates the optional
[`worker-memory-v1` profile](../../newlib-workers.md). It requests 8 KiB of
foreground C arena, two 4 KiB worker arenas, a 16 KiB foreground stack and an
8 KiB stack for each active original task. Build it with the verified dynamic
newlib dependency, not the ordinary foreground libc:

```sh
python apps/build.py --manifest sdk/examples/c-workers/manifest.json \
  --newlib-threads-dir /path/to/newlib-worker-sdk \
  --out build/c-workers --dist dist/c-workers
```

Use Core `0x30123` or later, including its original-task stack alignment fix.
The application requires ID 6 v2. If the Core has only v1 or the original
allocator cannot reserve the declared arenas, entry fails without creating
workers. Its loader ABI is still 1.8; the service query checks the additional
runtime requirement. It links no original firmware address or Core implementation.

The example performs two numeric jobs with independent errors, conversions,
formatting and allocations; publishes a buffer only after the producer is
joined; verifies that its live block prevents slot reuse; frees it from the
other worker; triggers the pinned newlib conversion's real out-of-memory job
boundary beside a healthy numeric job; and reuses the failed slot successfully.
It finally leaves a cooperative job active when `main` returns. The foreground
finalizer verifies that job stopped and still allocates/frees through the live
libc mutex. A successful invocation returns zero.

`c_workers_checkpoint(const struct c_workers_report *)` is a noinline observation
point. Bind its symbol using the exact application ELF and relocated load base;
the live first argument points to a 76-byte POD report. The first twelve 32-bit
words are `size`, `version`, `stage`, `failure_line`, `numeric_jobs`,
`published_blocks`, `prevented_restarts`, `cross_worker_frees`, `isolated_ooms`,
`resumed_jobs`, `stopped_workers`, `finalizers`; the remaining seven are the
`aspex_c_worker_result` for the failed conversion. The record version is 1.
Stage 1 marks main completion; stage 2 occurs in the finalizer after worker
retirement. The expected final counters are `2,1,1,1,1,1,1,1` from
`numeric_jobs` through `finalizers`, with `failure_line == 0`, failed job status
`AX_E_RESOURCE`, error `ENOMEM`, and nonzero allocation-failure fields.

The callback is a read-only observation boundary, not evidence by itself of
scope/image cleanup. Original-OS acceptance must also observe native task
retirement, the retained mutex during finalization, successful arena release,
Runtime scope/image release, display restoration and normal OFF. A build or
synthetic ARM fixture cannot establish those original-OS phases.

The exact unchanged AXF has now passed two consecutive original Rev 19148
model invocations with Core `0x30123`, including native retirement, isolated
OOM, cooperative finalization, complete erase/release, original HID and OFF.
This computation-only application acquires no display surface: its restore
ticket must remain zero and no redraw callback should be fabricated. The
independent [original-system audit](../../../docs/development/c-workers-original-evidence.md)
also decodes all register snapshots and the full erased images from raw RSP.
Physical Rev 17818 support remains a separate validation requirement.
