# Optional explicit paged storage

[中文用法与边界](#中文用法与边界)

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

### Optional delayed backstore

`axp_create_lazy` and `axp_create_lazy_with_backend` allocate exactly the same
bounded cache and metadata, but delay file creation until the first actual page
transfer. The default create functions retain immediate file creation. Runtime
service identity and availability are checked before lazy allocation and again
when opening; a small working set can remain entirely in RAM and be destroyed
without creating, writing or deleting any temporary file.

Before the first spill, a lazy store owns RAM only: it has no file handle or
volume lease and does not itself block USB MSC. The caller must retain its
capacity/host-ownership admission checks and destroy the store before a volume
transfer or code-overlay retirement. The original transient-file service checks
current ownership when a spill actually opens the file. Open failure reports its
real error while preserving dirty cache data; no internal automatic retry occurs.
A later explicit page operation can retry. Once opened, all normal partial-I/O,
close-error and scope-cleanup rules apply. Destroying an unopened store only
releases its real RAM allocation, including the usual failed-release retry owner.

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

The standalone SDK includes the production core's real-file host contract:

```sh
python -I sdk/tests/check_paged.py
```

This uses a normal host C compiler with ASan/UBSan on the supported Linux host;
set `CC` to select a compatible compiler. It runs the same maintained C fixture
as the repository paged unittest, with a private temporary backing file and no
repository imports. It does not execute the Runtime adapter, ARM instructions
or original OS. The standalone SDK also supplies the library builder and Memory
Benchmark sources. See [large applications](large-applications.md) for an
extraction-safe workflow and a design that combines bounded data with code phases.

The two unittest commands below require the **full repository** and development
dependencies, including the separate runtime/storage integration harnesses.

```sh
python -m unittest tests.test_sdk_paged tests.test_sdk_libraries -v
python -m unittest tests.test_sdk_paged_runtime tests.test_system_services -v
python sdk/build_libraries.py --library paged --out build/paged
```

The completed [original-OS Memory Benchmark record](../docs/media/3.1-diagnostics/README.md#memory-benchmark)
and [independent cold-cleanup check](../docs/acceptance/paged-memory-cold-3.1.md)
identify exact binaries and temporary-file ownership results. They do not imply
transparent paging, a larger executable-memory budget or physical NAND wear data.

## 中文用法与边界

在应用 manifest 中选择 `"sdk_libraries": ["paged"]`，只为该 AXF 链接
`libaspex_paged.a`。未选择的应用不增加分页代码、缓存或全局内存池。通过不透明 store、
字节偏移和短期 page view 使用大数据，不改变普通 C／C++ 指针、`malloc`／`new`、原厂
页表或调度器。它没有后台线程、第二套 MMU、透明交换、POSIX `mmap` 或进程隔离。

### 建立与清理

`axp_create(api, &config, &store)` 需要可选服务 `AX_SERVICE_TRANSIENT_FILES` v1；
服务不存在时返回 `AX_E_UNAVAILABLE`，包括 ABI1.7。ABI1.8 的查询入口存在也不能替代
对实际服务可用性的检查。库分配一个有界原始内存块，包含缓存、帧记录、控制结构和
每个逻辑页 4 字节的槽位表；缓存缺页时不再次分配。文件层和 Runtime 另有开销。

Runtime 创建排他临时 FAT 文件，并将文件句柄归当前应用调用所有。关闭和作用域清理
负责删除它。store 存活时按普通文件所有权规则阻止 USB MSC 接管；先释放全部 view
并销毁 store，再进入传输或调整卷大小。所有调用都在正常前台应用线程同步执行，不得
从中断、其他线程、重入回调或持有原厂锁的路径调用。

`axp_destroy(&store)` 丢弃尚未刷出的临时数据，不为马上要删除的文件浪费最后一轮写入。
仍有 pin 时返回 `AX_E_BUSY`。关闭失败会留下只能重试清理的 owner；在本次调用仍存活
时再次 destroy。成功后 owner 置空。create 失败也可能留下非空的清理 owner，因此
**无论 create 返回值如何，都应检查并销毁非空 store**。遗忘的 store 在应用返回后失效，
Runtime 承担最终作用域清理，应用回调不能在 AXF 卸载后继续执行。

损坏或持续写错误的介质可能留下明确命名的 `/System/Temp/A<app-id>-<token>.TMP` 孤儿。
清理返回 `AX_E_IO`，不会假报删除、无限循环或在 USB 主机接管后安排迟到删除。清理
不是安全擦除、断电孤儿恢复或损坏介质上的删除保证。只按明确身份检查处理孤儿，不应
因为文件名相似就删除其他文件。工作负载通过也必须单独核对清理结果。

可选 `axp_create_lazy` / `axp_create_lazy_with_backend` 保留相同的有界 RAM，
到首次真实页传输才创建临时文件；默认 create 仍立即创建文件。未换页时没有文件句柄
或卷租约，不能声称它会自动阻止 USB 接管。调用者仍须执行容量、主机所有权检查，
并在 USB／卷交接或代码覆盖模块退出前 destroy。首次换页使用原 transient 服务检查
当时的所有权；失败返回真实错误、保留 dirty 数据，仅后续显式操作可重试。
未打开文件的 destroy 只释放真实 RAM，不创建或关闭假句柄。

### 配置与访问

上面的 C 示例建立 1 MiB 逻辑 store，页大小 4096、缓存两页，库 RAM 上限 16 KiB。
逻辑容量必须为正；向整页取整后的范围不能超过 `0x7FFFFFFF` 字节。页大小必须为
512 至 65536 的二次幂；缓存为 1 至 1024 页，不能多于逻辑页数。必须填写
`ram_limit_bytes`，库在分配前核对。`axp_required_ram` 返回当前目标 ABI 的库精确
分配量，不查询机器总 RAM 或剩余堆。

| 接口 | 使用约束 |
|---|---|
| `axp_read` / `axp_write` | 自动拆分跨页访问；范围先验证，后续 I/O 错误通过 `completed` 报告已复制的前缀，不构成多页事务 |
| `axp_pin` | 暴露单页剩余范围；最后一个逻辑页可能较短，同页最多一个 pin；缓存全部被 pin 时返回 `AX_E_BUSY` |
| `AXP_READ` view | 不允许修改内容 |
| `AXP_WRITE` view | 获取时即将该页标记为 dirty |
| `axp_unpin` | 立即结束指针有效期；后续缺页可复用该缓存帧；复制或重复释放的 view 会被拒绝 |
| `axp_flush` | 要求无 pin，写出 dirty 页；不是物理介质持久化屏障 |

读写 buffer 必须在整个请求期间是有效、非重叠的调用者内存。保存逻辑偏移，不要跨
unpin 保留裸指针。未写入的逻辑字节读为零。置换优先使用空帧，否则按确定的轮转顺序
跳过被 pin 的帧。dirty 页完整写出后才可复用；短传输会重试，零进度、不可能长度或
负状态会失败。写失败保留 dirty 缓存，供后续完整重写；读失败不将目标帧标为有效。

### 空间、写入量与计数

后备文件沿用有符号 31 位 seek/count 合同。新写出的逻辑页追加到紧凑顺序槽位，不会
因访问高逻辑偏移就填零整个空洞；最后一页补零至完整页。失败的部分追加不提交映射，
缓存仍是权威副本，重试可重新完整写入。随机改写仍写完整页；FAT、目录、容器和原厂
存储映射还有单独的写放大。逻辑容量及 create 成功不预留磁盘容量，也不保证后续 I/O
成功或延迟。适用场景是用偏移组织、具有访问局部性的数组／图块／工作集。

`axp_get_stats` 报告逻辑容量、库分配量、缓存／元数据、帧、已落盘页、命中、缺页、
置换、完整页读写、已完成字节和错误次数；计数在 `UINT32_MAX` 饱和。字节计数包括成功
的部分 I/O，完整页计数只在整页完成后增加，失败读取也计入缺页。它们不是物理 NAND
写入量、驻留 RAM、可用堆、已校准毫秒、吞吐或 FPS。

[Memory Benchmark](examples/memory-benchmark/README.md) 提供 256 KiB 与 1 MiB 的
独立 AXF 工作负载和有界堆分配尝试。1 MiB 配置的库自身分配为 **9408 字节**，其中缓存
8192 字节；Runtime、AXF、栈及文件层不在该计数中。普通分配尝试只报告本轮请求的成功
或失败，不能把最大成功测试值称为精确剩余内存。宿主随机参考模型／ASan／UBSan、实际
ARM API 边界和原厂系统运行是不同证据；原厂运行必须记录精确 AXF 与 Runtime 身份。

本页上方命令执行该库的独立合同与构建。完整英文部分保留原厂分配器研究、错误注入、
实际 FAT 后端写放大和清理失败的详细依据。
两个 unittest 命令仅在**完整仓库**配合开发依赖提供；独立 SDK 含库构建器和 Memory
Benchmark 源码，不含这些 Runtime／存储测试 harness。
已完成的[原厂工作负载记录](../docs/media/3.1-diagnostics/README.md#memory-benchmark)与
[独立冷启动清理检查](../docs/acceptance/paged-memory-cold-3.1.md)记录精确产物及临时文件
归属，不代表透明分页、可执行内存预算增加或物理 NAND 磨损测量。
