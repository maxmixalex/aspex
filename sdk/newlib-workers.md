# Explicit C numeric worker profile

`worker-memory-v1` is an optional standard-C build profile for memory and
numeric jobs on Aspex's original-OS tasks. It rebuilds the pinned newlib release
with dynamic reentrancy and real retargetable locks, reserves all task heaps
before `main`, and gives each SDK-created job a private failure boundary.
It requires the separately queried **ID 6, version 2** service and the original
task entry alignment fix in **Core `0x30123` or later**. Experimental `0x30122`
first exposed the service but has a known four-byte task-stack/64-bit varargs
bug; it is not a supported Core for this profile. The ordinary standard-C and
C++ profiles retain their existing contracts. ID 6 versioning checks the
service contract, not the installed Runtime package's bug-fix version.

This is a memory/numeric worker contract. Files, streams, display, keyboard,
scope allocation, locale/environment mutation and process-wide exit-handler
registration belong to the foreground. It is not pthreads, C++ language TLS,
or a claim that arbitrary newlib APIs may be used concurrently. Workers must
be started with `aspex_c_worker_start`; a callback created directly through the
ID 6 table has no matching C context and cannot borrow foreground newlib state.

## Rebuild and select it

Use the repository's pinned GCC 14.2.1 ARM toolchain and Python dependencies.
The builder needs `make` and the host shell/build tools normally used by newlib.
The source archive is the unmodified upstream newlib **4.5.0.20241231** release,
9,081,514 bytes, SHA-256
`33f12605e0054965996c25c1382b3e463b0af91799001f5bb8c0630f2ec8c852`.
Its URL and independently published archive checksum are pinned in
[`toolchain/newlib-threads.json`](../toolchain/newlib-threads.json).

```sh
python toolchain/build_newlib_threads.py \
  --archive /path/to/newlib-4.5.0.20241231.tar.gz \
  --out /path/to/newlib-worker-sdk \
  --toolchain-prefix arm-none-eabi- --jobs 2

python apps/build.py \
  --manifest sdk/examples/c-workers/manifest.json \
  --newlib-threads-dir /path/to/newlib-worker-sdk \
  --out build/c-workers --dist dist/c-workers
```

`--download` may replace `--archive` when upstream network access is available.
The builder requires an empty output directory and verifies source length and
SHA before extracting. It produces one ARM926EJ-S/soft-float multilib, checked
headers, `libc.a`, `libm.a`, `COPYING.NEWLIB` and a complete build receipt.
Neither upstream source nor compiled libraries are checked into Aspex.

The application's manifest must explicitly name the profile and all budgets:

```json
{
  "standard_c": true,
  "newlib_profile": "worker-memory-v1",
  "c_worker_memory": {
    "foreground_bytes": 8192,
    "worker_bytes": 4096,
    "workers": 2
  }
}
```

Each region must be an 8-byte multiple from 1 to 256 KiB; there are one to
eight worker slots. These are requested arena sizes, not a promise that the
original allocator can grant them. `heap_bytes` in the AXF header is a separate
loader reservation and should remain zero for this example. Worker stack sizes
are also independent and are supplied to `aspex_c_worker_start`.

`apps/build.py` checks the compiler, both archive hashes and every installed
header against the dependency receipt. All application and selected optional
SDK-library sources receive the same dynamic-context flags and headers; a
default-profile SDK archive is not reused for this profile. A C++ manifest,
missing budget, language TLS section or fallback `_sbrk_r` allocator is rejected.
The upstream size-optimized ARM `strlen.S` contains a Thumb-1 leaf, so this
explicit profile uses the existing ARMv5TEJ mixed-image validator and its
checked veneer-literal relocation handling. The entry remains ARM.

## Context, locking and ordinary calls

The entire selected libc and libm are built with `__DYNAMIC_REENT__`; libc is
also built with retargetable locks and without small or compiler-TLS reentrancy.
The archive's shared-context `getreent.o` and no-op `lock.o` are removed, making
an omitted SDK binding a link error. The verified build contains 233 libc
`__getreent` references and 120 retarget-lock references. Its only intentional
libc `_impure_ptr` reference is the upstream `_reclaim_reent` identity check;
libm has three dynamic-context references and no `_impure_ptr` reference.

`__getreent` asks the validated ID 6 v2 `current_argument` operation for the
currently executing SDK wrapper's borrowed argument. The provider performs
this lookup under the original scheduler's enter/leave protection. A matching
worker receives its own `_reent`; the foreground receives the ordinary
foreground context. No scheduler hook, `_impure_ptr` swap, second scheduler or
language TLS register is introduced. An unknown task or mismatched wrapper
fails closed and retains ownership; it never silently receives foreground
`errno` or jumps to a foreground stack.

One precreated recursive original mutex serializes all arena metadata and
newlib retargetable global locks. Dynamic lock identities alias this mutex;
workers do not allocate native locks. The tradeoff is serialized allocator and
global-library critical sections. Each worker still has independent conversion
state and `errno`; pure computation outside those sections proceeds normally.

The supported worker surface includes memory/string operations, `malloc`,
`calloc`, `realloc`, `free`, aligned allocation, integer and floating conversion,
bounded `snprintf`, and mathematical functions without global configuration
mutation. Explicit `_malloc_r`-family errors update the supplied context. The
SDK uses the original service only for task, stop/sleep and mutex operations;
worker C allocations are served from the prepaid arenas. `aspex_api()` returns
NULL on a worker and file/output port calls fail before accessing foreground
descriptor lists or output callbacks. Applications must still respect the
foreground restriction for higher-level stream and global-state functions.

## Completion, publication and failures

```c
#include "aspex_c_workers.h"

ax_i32 handle;
struct aspex_c_worker_result result;
ax_status status = aspex_c_worker_start(0, compute, caller_data, 8192, &handle);
if (status == AX_OK) {
  status = aspex_c_worker_join(handle, 1024, &result);
  if (status == AX_OK && result.status == AX_OK) {
    /* The task is retired; publish its completed output here. */
  }
}
```

`join` has two results. Its return status describes whether the original task
has retired and its handle was consumed; `AX_E_BUSY` leaves everything live.
After a successful join, `result.status` describes the job. Only publish its
returned pointers or output after that job status is `AX_OK`. Caller-provided
buffers must outlive retirement and concurrent access requires synchronization.

A successful job's reentrancy caches are reclaimed, but its user allocations
remain owned by that slot's arena. `free` or `realloc` from the foreground or
another worker routes by the original allocation's arena. A slot with any live
user allocation returns `AX_E_BUSY` on restart. The check/reset is under the
same mutex as cross-worker frees, so a concurrent final free cannot race a new
job's arena initialization. The public memory query exposes live block and
charged-byte counts. Once all blocks have been freed, the joined slot is reusable.

The pinned newlib `mprec` conversion path asserts `Balloc succeeded` after some
allocation failures. Letting this reach the foreground exit boundary would be
unsafe. Here an actual `ENOMEM` with that expression terminates only the job
with `AX_E_RESOURCE`. Other worker assertions produce `AX_E_DIRTY`; worker
`exit`/`_exit` terminates only that job with `AX_E_CANCELLED` and records its exit
value. Each jump target is on that worker's own stack. Ordinary allocations
still return NULL with the current context's error and can be handled by the job.

After a failed job has truly retired, its entire private arena is discarded and
its context is reinitialized. This recovers allocations stranded by a conversion
failure. **It does not roll back writes to external buffers, frees of previously
published objects, or any other side effect.** A failed job must not have
published pointers into its private arena. For transactional work, keep the
previous value outside that arena and publish the replacement only after a
successful join. The result records arena size, peak charged bytes, failed
allocation count and the last raw request size.

When `main` returns or foreground `exit` runs, the port first requests all
workers to stop and uses the provider's existing original-thread retirement
checks with a total 64-tick budget. Foreground lock recursion is released by
that provider. Only after all workers retire does the SDK reclaim their C
contexts and run foreground exit handlers and stdio finalization. The libc
mutex remains alive throughout finalization. The mutex and complete arena
allocation are released last. `AX_E_BUSY` or retirement failure skips fini and
preserves the image, task stacks, contexts and arenas for Runtime cleanup;
no outstanding worker can execute freed SDK code. Application callbacks must
cooperate through `aspex_c_worker_stop_requested` or bounded work.

## Costs and verification boundary

On the pinned ARM ABI, `_reent` is 320 bytes, the conservative upstream
`jmp_buf` is 160 bytes, and the complete SDK worker slot is **568 bytes**.
These sizes are compile-time asserted. The one upfront API request is
`align8(568 × workers) + foreground_bytes + worker_bytes × workers + 7`.
The Runtime allocation header adds 16 bytes to the stock allocator request.
Each internal arena block costs 16 bytes plus rounding to 8 bytes; ordinary
C allocation additionally carries the existing 12-byte alignment/size header
and alignment slack. Thus a 4096-byte arena cannot satisfy a 4096-byte `malloc`.

For the checked example:

| Owner/request | Bytes | Interpretation |
|---|---:|---|
| AXF initialized image | 40,960 | Linked code and initialized data |
| AXF BSS | 984 | Separate zeroed static data |
| Foreground stack | 16,384 | Preserved declaration |
| AXF loader request | 58,359 | 58,328-byte image/BSS/stack budget plus 31 bytes |
| C arenas and two contexts | 17,527 API / 17,543 stock | 8 KiB foreground, two 4 KiB arenas, two contexts and alignment |
| Native libc mutex | 67 stock | Runtime descriptor, original 44-byte control and alignment |
| Each 8 KiB worker | 8,399 stock | Stack, Runtime descriptor, original 156-byte control and alignment |

These are actual linked sizes or audited request formulas, not physical-page
observations. Original allocator packing, available contiguous virtual ranges,
locked pages and pager reserve require a running original-OS measurement.
The AXF file size includes relocation/metadata bytes and is not its RAM budget.
The profile reserves isolation space up front; it does not enlarge the ordinary
physical page pool or make `notlocked` a heap quota.

From a complete development checkout, reproduce the verification with:

```sh
python sdk/check_workers.py --out build/worker-checks \
  --newlib-threads-dir /path/to/newlib-worker-sdk
python -m unittest tests.test_newlib_workers_profile
python sdk/check.py --out build/default-c-checks
```

The host allocator gate performs 20,000 deterministic allocate/resize/free
operations under ASan/UBSan, checking preservation on failure, zero growth,
coalescing, counters and guard bytes. The ARM gate executes the actual rebuilt
libc, SDK and Runtime thread provider with a synthetic native-task backend and
instruction-boundary preemption. It checks independent contexts, exact numeric
results, cross-worker free/restart, real `_strtod_r` conversion OOM, successful
retry, worker `exit`, delayed native retirement and a refusing worker's retained
owners. It also rejects shared `_impure_ptr` writes and worker writes to
foreground `errno`. This is real ARM code execution **under a fixture**, not an
original-OS or physical-device acceptance claim. The independent AXF and its
checkpoint contract are described in
[`examples/c-workers/README.md`](examples/c-workers/README.md).

The exact example AXF `730f6d426c80686392fdcc63d82464d461a88c1ad636dcd862449209340d41a1`
also completed two invocations on original Rev 19148 firmware in the model
with Core `0x30123`. Both runs passed numeric conversions, independent errors,
cross-worker free, prevention of a restart with a published live allocation,
isolated conversion OOM, successful reuse and cooperative finalization. All
sixteen native tasks retired, both 58,359-byte application allocations were
erased and released, and Core/Shell release, original HID and normal SAVE/OFF
completed. [Exact identities and independent wire replay](../docs/development/c-workers-original-evidence.md)
are separate from the synthetic fixture and from pending physical-device tests.

### 中文运行范围

该可选配置为原厂任务提供独立 C 数值上下文和预先分配的工作区，需要
`0x30123` 或更新的 Runtime，以及 ID 6 的 v2 服务。`0x30122` 工程候选的
原厂任务栈对齐存在已确认问题，不应配合本配置使用。原厂 Rev 19148 模型中的
两次连续调用、真实内存不足恢复、跨任务释放、退出取消和完整 OFF 已通过；
这些记录不能代替 Rev 17818 实体机验收。工作线程仍不允许访问文件、界面、
键盘及前台全局状态。声明的堆和栈预算也不等于原厂必定能够提供的物理内存。

Keep the rebuilt dependency's `COPYING.NEWLIB` and the applicable notices under
`sdk/licenses/` when distributing linked applications.
