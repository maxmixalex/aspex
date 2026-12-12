# Paged CSV analysis: one data store, two executable phases

This MIT example imports a signed-integer CSV file, retires its importer code,
then analyzes the retained records in a second code phase. The second phase
computes count, minimum, maximum and sum, and rereads every record to count
values strictly above the exact mean. It compares `value * count > sum`, so the
answer does not depend on floating-point rounding.

The supervisor owns a **128 KiB logical store**, two 512-byte cache frames and
the plain result record. Both phases receive a versioned supervisor call table;
only byte offsets and signed 16-bit little-endian records enter the store.
No phase code, constant or BSS pointer survives unloading. The complete active
phase still occupies ordinary RAM; this example uses explicit paging and
synchronous overlays, not transparent `malloc/new` or a new VM.

## Build and use

From the repository or an extracted SDK, install the [pinned inputs](../../README.md#start-here),
then run:

```sh
python -I sdk/examples/paged-analysis/build_analysis.py \
  --out build/paged-analysis --toolchain-prefix arm-none-eabi-
python -I sdk/examples/paged-analysis/check_analysis_arm.py \
  --build build/paged-analysis
```

An installed toolchain can use `--toolchain-prefix /path/to/arm-none-eabi-`.
The ARM checker additionally needs the locked Unicorn/pyelftools development
dependencies. Neither command needs a full repository checkout or firmware.
The builder emits one ordinary AXF, two AXRT-v1 phase resources, a CSV input,
generated trusted identity headers, ELF/map/stack-usage files and build receipts.

Copy these files through the Shell's ordinary USB transfer:

| Build output beneath `build/paged-analysis/dist` | Aspex volume destination |
| --- | --- |
| `paged-analysis-0.1.0.axf` | `/Apps/paged-analysis-0.1.0.axf` |
| `Resources/PagedAnalysis/import.axrt` | `/Resources/PagedAnalysis/import.axrt` |
| `Resources/PagedAnalysis/analyze.axrt` | `/Resources/PagedAnalysis/analyze.axrt` |
| `Documents/paged-input.csv` | `/Documents/paged-input.csv` |

Safely eject, then run **Paged CSV analysis**. ABI 1.8, transient-file service v1
(ID3), executable-memory publication v1 (ID8), and writable Aspex storage are
required. Missing services or phase resources return an error; the sample does
not substitute another mapping or code-publication mechanism. F6 or ON/C cancels
while processing; the supervisor checks before each phase, after at most
1 KiB of CSV input, and every eight 512-byte analysis chunks (4 KiB).
The importer reads up to 1 KiB at a time; short reads trigger earlier checks.
**Back** returns after the result.

The generated input contains 4,096 values. Expected results are:

| Result | Value |
| --- | ---: |
| Count | 4,096 |
| Minimum | -1,000 |
| Maximum | 1,000 |
| Sum | -10,312 |
| Above mean | 2,046 |

Replace `paged-input.csv` with your own comma/ASCII-whitespace-separated values
between -32,768 and 32,767, up to 65,535 values. Optional signs and CR/LF are
accepted; decimal numbers, quoted fields, headers, unsupported characters,
empty input and out-of-range values are rejected. Separators may repeat.
The input is never rewritten. Results remain on-screen only: no persistent
result file is produced. Temporary data is closed/deleted on normal completion,
cancellation and ordinary errors. A damaged-media cleanup failure remains an
error and can leave a Runtime-owned orphan as documented in
[paged storage](../../paged-memory.md).

## Ownership and verification

`pipeline.c` links the public `paged` and `overlay` archives into the standard-C
supervisor. It creates one store with a 4 KiB library allocation ceiling, streams
the CSV through the importer, closes the input, and loads the analyzer only after
the importer has returned and unloaded. `paged_analysis_end` unloads any retained
phase before destroying the store. It is safe to call on an empty owner. A failed
release or close retains ownership for retry and blocks another run. The UI calls
end on success and failure; invocation scope cleanup is the final owner when a
cleanup failure cannot be retired before returning.

The data phase uses a 1 KiB input buffer and a 512-byte record buffer; analysis
uses one 512-byte record buffer and two passes. All cache callbacks check both
status and completed count. No page view escapes a call and no worker is started.
The page-store allocation includes a four-byte slot for each of 256 logical
pages. The page-store allocation remains capped at 4 KiB, including the
1,024-byte cache. The active importer also owns its bounded input and record
buffers; the exact module and supervisor sizes are recorded in the current
build and ARM receipts. These are build/API quantities, not physical peak RAM: the loader guards, Runtime, filesystem and original OS add live owners.
Read the current receipts after rebuilding instead of treating these numbers as
a permanent budget or an allocator guarantee.

The checker executes the actual supervisor functions from the linked AXF and
both exact AXRT phase files. Independent Python code parses the staged CSV and
computes every expected result. Twenty-six cases at two relocation bases cover
the sample, signed limits, a singleton negative input, invalid input, cancellation
in each phase, corrupt analysis code, absent ID3/ID8, page read/write errors,
phase release retry and store-close retry. A separate maximum-length case
processes 65,535 values (131,070 record bytes) with the same 1 KiB cache. The
checker also covers full 1 KiB input reads while retaining the short-read cases,
and enforces the 1 KiB cancellation interval. It asserts phase entry follows
validation/publication, the input closes
before analysis, only one phase allocation is live, its complete allocation is
erased before release, the stack guard survives, results match the independent
reference, and every handle/allocation is retired after explicit cleanup.
It also counts actual keyboard calls and logical work chunks, requires a poll
before the first chunk, checks the 1 KiB/4 KiB bounds even with short reads,
and rejects further phase I/O after cancellation. The report retains each
phase's poll count and maximum work between polls; these are work bounds,
not a claim about elapsed cancellation latency on physical hardware.

`arm-contract.json` binds the exact artifacts and records per-case allocations,
I/O and ownership. Backing bytes use synthetic public service calls in this ARM
fixture; original OS, FatFs and physical NAND do not execute here. The maintained
SDK host/FatFs contracts separately cover those library/backend boundaries.
The previous supervisor, which polled after every chunk, processed the full 65,535-value
input on the Rev 19148 original-OS model with Core `0x30132`, ordinary files and
real storage services. It returned the independently expected results in
87.686858 seconds of modeled guest time. Both phases were erased/released,
explicit cleanup retained no API owners, and cold continuation verified unchanged
input, an empty temporary directory, full Core release, Home/HID and normal OFF.
See the [exact model evidence and limits](../../../docs/development/sdk-original-model-3.1.md).
That timing identifies the earlier build; it does not measure the revised
polling interval or represent physical-device timing or acceptance.
The current supervisor also completed the maximum input on Core `0x30133`:
395 import polls and 64 analysis polls, 115.257928 seconds for the complete
analysis operation, zero retained API owners after explicit cleanup, and a
successful return to Shell. The outer observer's stale launch counter prevented
the later lifecycle checks, so this is a completed application prefix. The
different Core and starting state prevent a timing comparison with Core32.

中文版：本例把 CSV 导入与分析拆成两个依次卸载的代码阶段，主程序在阶段间保留
128 KiB 逻辑 store，实际页框只有 1 KiB。第二阶段两次读取数据，计算数量、最小值、
最大值、总和及严格高于精确均值的数量。构建后按上表复制 AXF、两份模块与输入文件；
F6／ON 可取消，结果页返回后临时 store 清理。支持最多 65,535 个有符号 16 位整数，
不改写输入、不保存结果文件。失败保留清理 owner，不能继续下一阶段或丢弃非空 owner。
ARM checker 从独立 SDK 运行实际代码并核对独立宿主结果。此前每个数据块都检查按键的
版本已另行在 Rev 19148 原厂模型处理最大输入，实际客体耗时 87.686858 秒，阶段和临时文件完成
清理，冷启动续验通过原厂 Home／HID／正常关机。具体身份及边界见上面的证据链接；
该耗时不代表本次按键检查合并后的版本或实体机成绩。本次版本已在 Core33 完成同一最大输入，
导入与分析分别检查按键 395 和 64 次，完整分析耗时 115.257928 秒，清理后无残留 API owner，
并正常返回 Shell；后续观察器因启动次数条件过时而停止，不能据此前缀宣称完整关机通过。
两次 Core 与初始状态不同，不能直接比较耗时。显式缓存和 overlay
也不等于透明虚拟内存。
