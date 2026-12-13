# Build applications with bounded resident memory

Keep the supervisor small, stream input that only needs one pass, use the
explicit paged store for a larger revisitable working set, and unload completed
executable phases. These are separate tools that can be combined within one
application invocation. A larger logical dataset does not increase the memory
available to its current code, stack or ordinary C/C++ objects.

| What grows | First implementation to use | Working example |
| --- | --- | --- |
| Sequential input or output | Read or write bounded chunks through ordinary files | [CSV analysis phase](examples/overlay-pipeline/analyze.c) uses a 128-byte input buffer |
| An array, image tiles or temporary intermediate records that need revisiting | `paged` library; retain byte offsets and use `axp_read/write` or short-lived pins | [Memory Benchmark](examples/memory-benchmark/README.md) checks 256 KiB and 1 MiB stores with two 4 KiB cache pages |
| Independent parser, calculation and report code | `overlay` library; a resident supervisor loads, invokes and unloads one complete phase | [Overlay pipeline](examples/overlay-pipeline/README.md) analyzes CSV and then formats a report |
| A revisitable dataset that survives a code-phase switch | Supervisor-owned paged store plus synchronous phase callbacks | [Paged CSV analysis](examples/paged-analysis/README.md) imports records, retires the importer, then computes statistics in two passes |
| Ordinary pointer graphs, STL containers, live stacks or a single oversized phase | Reduce simultaneous live objects or change their representation | These still require ordinary RAM; neither optional library changes `malloc/new` |

## Reproduce the building blocks from an extracted SDK

Use the [pinned development inputs](README.md#start-here). The following commands
are relative to the extracted SDK root and need no repository test package,
firmware, CAS source or prebuilt application archive:

```sh
# Host C compiler with AddressSanitizer and UndefinedBehaviorSanitizer.
python -I sdk/tests/check_paged.py
python -I sdk/tests/check_overlay.py

# The independent data-cache application.
python -I apps/build.py --manifest sdk/examples/memory-benchmark/manifest.json \
  --out build/memory-benchmark --dist build/memory-benchmark/dist
python -I runtime/tools/axf.py verify \
  build/memory-benchmark/dist/memory-benchmark-0.1.0.axf

# The independent two-phase application and its synthetic ARM execution check.
python -I sdk/examples/overlay-pipeline/build_pipeline.py \
  --out build/overlay-pipeline --toolchain-prefix arm-none-eabi-
python -I sdk/examples/overlay-pipeline/check_pipeline_arm.py \
  --build build/overlay-pipeline

# Combined data cache and code phases, with independent result checks.
python -I sdk/examples/paged-analysis/build_analysis.py \
  --out build/paged-analysis --toolchain-prefix arm-none-eabi-
python -I sdk/examples/paged-analysis/check_analysis_arm.py \
  --build build/paged-analysis
```

The host checks use the supported Linux development environment and a normal
host `cc`; set `CC` to another compatible compiler if needed. The overlay host
fixture additionally needs Linux low-address allocation for the ARM relocation
format. The builders accept `--toolchain-prefix /path/to/arm-none-eabi-`.
The ARM pipeline checker needs the locked development dependency Unicorn.
Copy the pipeline AXF and its `Resources/Overlays` resources together as its
[README](examples/overlay-pipeline/README.md) describes. The generated identity
headers belong to that same trusted build.

Phase resources carry an exact firmware revision. The two example builders and
`sdk/build_overlay.py` default to Rev19148; use `--revision 17818` when building
for a Rev17818 Runtime. Build the supervisor and every phase together, because
their generated identities also bind the resource bytes. The ARM checkers read
the selected revision from those resources and reject a mixed set. Passing a
synthetic ARM check does not establish original-system or hardware acceptance.

阶段资源绑定具体原厂固件版本。两个示例构建器及 `sdk/build_overlay.py` 默认使用
Rev19148；为 Rev17818 Runtime 构建时添加 `--revision 17818`。主管程序和全部阶段
应一起构建，生成的身份头还会绑定资源内容。ARM 检查器从实际资源读取目标版本，
拒绝混合版本；合成服务下的 ARM 检查通过，不代表原厂系统或实体机验收通过。

## Budget the peak, then choose page geometry

The resident demand includes the supervisor image/BSS and declared stack,
the active phase image/BSS, application workspace, the paged cache and metadata,
and current file/backend allocations. The original OS and Runtime have their
own live owners. File size alone omits BSS, stack, alignment and other allocations.
Each overlay needs `image_bytes + bss_bytes + 7` bytes while loaded; only its
successful retirement removes that owner from the next phase's peak.

Call `axp_required_ram` with the intended configuration before creating a store.
It reports the exact library allocation for the compiled target ABI. For a
1 MiB store with 4 KiB pages and two cache frames, cache data is 8 KiB and the
logical-page slot map is 1 KiB; control, frame records and alignment add further
bytes. The returned number excludes FAT/backend allocation and is not a query
for available physical RAM. The example's 16 KiB library limit is a checked
budget, not a promise that the original allocator can provide it at that moment.

Smaller pages reduce a single miss's transfer size but increase slot-map cost.
Larger pages reduce that metadata but increase dirty-eviction transfer size.
First use sequential/tiled access; then compare `axp_get_stats` hits, misses,
evictions and transferred bytes under the intended access pattern. Its transfer
counts exclude lower-layer metadata and physical NAND program/erase traffic.
The library does not reserve disk space when the store is created.

## Extend the phase example to a large working set

Start with the [combined CSV example](examples/paged-analysis/README.md), which
implements this ownership pattern. Its `analysis_data`, `phase_context` and synchronous
`ax_overlay_invoke` adapter. Keep the paged-store owner in the supervisor, which
remains loaded across phases. Pass a versioned call table containing bounded
read/write operations and a supervisor-owned context. Implement those operations
in the supervisor using `axp_read/write`, so a phase does not require dynamic
symbol resolution or retain a dependency on another unloaded phase.

Store records as fixed-width fields with explicit lengths and byte offsets.
Validate `index * record_bytes` for overflow and against the logical extent
before access. Define byte order and avoid compiler padding if the same format
will be persisted or shared with host tools. Do not place native pointers,
virtual-table pointers or allocator objects inside the logical store.

For a tiled transform, read one bounded tile, compute in ordinary workspace,
write the tile, check both the status and completed count, then check cancel
before the next tile. A later I/O error may leave a copied prefix; `axp_write`
is not a multi-page transaction. Keep a separate completion record or make the
operation restartable when partially completed output must be distinguished.
Untouched logical bytes read as zero, which is useful for sparse work but is
not evidence that a computation finished.

Prefer copy-based access for the first implementation. When optimizing with
`axp_pin`, process at most `view.bytes`, unpin on every exit path, and retain only
the logical offset afterward. A view ends at one page's logical boundary; it
is not a pointer to the rest of the dataset. Holding all cache pages pinned makes
another page request return `AX_E_BUSY`. Keep all paged-store calls on the regular
application thread, outside interrupts, original locks and reentrant callbacks.

Before unloading a phase, return from its entry, join workers that can execute
its code, finish callbacks, release every page view and destroy phase-owned C++
objects. Preserve only supervisor-owned records, offsets and copied text.
If `ax_overlay_unload` fails, retain the cleanup-only owner and do not start the
next phase. The sample's `overlay_pipeline_end` demonstrates that retry path.

The paged store can remain live across synchronous phase changes within the
same application invocation. It cannot survive application return or a power
cycle. Save durable results to an ordinary application file before destroying
the store; `axp_flush` only writes dirty cache pages and is not a durability
barrier. A nonnull store must be destroyed even when creation failed. Release
all pins before destroy, preserve failed cleanup owners for retry, and close
all stores before USB transfer or volume resize.

The combined example executes both real phases and the paged core from its
actual linked ARM application, including a 131,070-byte record set with a
1 KiB cache. Its independent fixture measures simultaneous API allocations and
checks result/cancellation/cleanup behavior. Separately, the same executable and
phases completed the maximum workload through the Rev19148 model's ordinary
files and services in 87.686858 modeled guest seconds, with both phase owners and
the temporary store released. The [matched original-OS record](../docs/development/sdk-original-model-3.1.md)
includes the exact Core32 identity, file hashes and cold cleanup continuation.
That result does not replace a new application's own demand and failure checks.

## What each evidence layer establishes

| Evidence | Established scope |
| --- | --- |
| `check_paged.py` | Production paged core with real host temporary files, 1,500 reference-checked cross-page operations, eviction, pins, allocation/I/O failures and cleanup; no Runtime adapter or ARM execution |
| `check_pipeline_arm.py` | Exact built supervisor and both AXRT phases at two relocation bases with synthetic public services, including publication and cleanup failures; no original-OS model |
| `check_analysis_arm.py` | Exact combined paged-store/phase application, independently computed CSV results, bounded simultaneous allocations, cancellation and cleanup retries, including the maximum record count; synthetic services, no original-OS model |
| [Maximum paged-analysis original-OS run](../docs/development/sdk-original-model-3.1.md) | The matching 65,535-value workload, ordinary USB/file services, 1 KiB cache, sequential phase retirement, guest time and cold cleanup; no physical-device timing or transparent VM |
| [Recorded Memory Benchmark](../docs/media/3.1-diagnostics/README.md#memory-benchmark) and [cold cleanup](../docs/acceptance/paged-memory-cold-3.1.md) | Identified historical original-OS model runs; cold cleanup verifies absence of those temporary backing files after normal OFF and restart |
| [Fixed-image pager investigation](../docs/development/memory-paging-research.md#fixed-image-pager-ownership-and-reusable-boundaries) | Existing system-image page-in and bounded mapping/ownership analysis; no application-owned arbitrary-file mapper or verified writable page-out contract |

The existing original pager is useful evidence, and immutable system-image
reuse remains a concrete research direction. The current application SDK
exposes explicit storage and synchronous overlays. A transparent external
mapping still needs a verified backing owner, virtual range, fault lifetime,
relocation/publication rules and matching drain/unmap/close. Writable transparent
memory also needs dirty eviction and recovery. The investigation has not
established that complete contract; it does not prove such a facility impossible.

## 中文实践要点

先用流式文件处理只需一遍的输入，再为需要回访的大数组、图块或中间记录选择
`paged`；代码按可独立返回的阶段拆分，用 `overlay` 逐个装入和卸载。上面的构建、
宿主检查和 ARM 检查命令均可从独立 SDK 解压目录执行，无需完整仓库或固件。

主程序保留 store owner、版本化调用表和纯数据，阶段间传偏移与长度，不保存已经
卸载的函数、常量、BSS 或 C++ 对象地址。page view 只在 pin/unpin 之间有效；跨页
用 read/write 并检查完成长度。失败写入可能保留部分结果，持久数据另写普通文件。
显式缓存仍占 RAM 元数据与有限页框，当前代码、栈和普通 `malloc/new` 仍需 RAM。
下一阶段必须等上一阶段的栈、回调、worker 和对象全部退休；清理失败保留 owner。

现有 HVMI 证据确认系统映像分页及其所有权边界，尚未建立独立外部文件映射与可写
透明换页的完整生命周期。组合 CSV 示例已通过实际 ARM 代码及合成公开服务的结果、
同时驻留和失败清理检查；同一可执行文件及模块还已在 Core32／Rev19148 原厂模型完成
65,535 个值的最大工作负载，实际客体耗时 87.686858 秒，并验证阶段释放、临时文件清理
及后续冷启动。精确身份见[原厂模型记录](../docs/development/sdk-original-model-3.1.md)。
这些结果不代表透明 VM、真机速度，也不自动覆盖新应用的所有失败路径。
