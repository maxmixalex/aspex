# Mixed Runtime library and USB state budget

This records the December 2026 size decision for the mixed ARM/Thumb profile.
It is a build and instruction-contract result. Original-OS acceptance belongs
to the exact AXRT hash and is recorded separately; the computed page counts
below are not a measurement of all original-OS allocations.

This page preserves the library and Core/Shell decisions through `0x30121`.
The later fifteen-page Core, separate maintenance owner and actual locked-page
comparison are in [the Core30124 evidence](maintenance-module-evidence.md).
The subsequent measured loading improvement is in
[the Core30125 comparison](module-load-performance.md).

## Resident image budget

The ARM926 Core keeps original-OS calling adapters in ARM state, with LTO and
sibling-call optimization disabled at those boundaries. Portable Core code
uses Thumb and bounded LTO. Shell remains a separately loaded image and is
released before entering an application.

| Exact development configuration | Core image | Core BSS | Bootstrap request, including 64-byte header and 7-byte alignment allowance | 4 KiB pages containing that request |
| --- | ---: | ---: | ---: | ---: |
| 30113, before the portable migration change | 98,992 B | 480 B | 99,543 B | 25 |
| 30115, portable migration in Thumb/LTO | 94,160 B | 480 B | 94,711 B | 24 |
| 30116, Thumb newlib only | 93,752 B | 480 B | 94,303 B | 24 |
| 30116, Thumb newlib and immutable USB restore table | 93,656 B | 328 B | 94,055 B | 23 |
| 30118, Home input and USB candidate, reproduced at `86b127a` | 93,800 B | 328 B | 94,199 B | 23 |
| 30119, portable session/storage/font code with opaque ARM calls | 89,544 B | 328 B | 89,943 B | 22 |
| 30120, complete migration engine owned by the temporary Shell | 74,176 B | 328 B | 74,575 B | 19 |

The 30118 reproduction is byte-identical to AXRT SHA-256
`cdf14c4e165252a49a69b1f0dcf3f531f2337edc251039dbbde8d00200fe6354`.
The 30119 development AXRT is
`ae7cc418a360b19410371696d343d0225613997967df392b58412fa4f8e8b5e7`.
It retains the pinned GCC 14.2.1, `-Oz`, portable LTO, Thumb newlib, ARM libgcc,
all five development service switches, and split Shell. Its 132,908-byte file
also contains the separately loaded Shell and relocation input. The Core request
is 4,256 bytes smaller and has 169 bytes before the 22-page boundary. This is
one fewer computed ordinary-allocation page; exact original-OS page ownership,
storage recovery and physical-device acceptance remain separate gates.

The session lifecycle moved to `integration/runtime_session.c`. `module.c`
retains the ARM entry and the original object destructor. Loader I/O and storage
transactions call the same opaque original adapters; the cached filesystem
space/lock observation now has its own ARM unit. Font decoding and shape/range
checks use Thumb/LTO while the original pixel callback stays in
`text19148_call.c`. The immutable internal filename array omits unused padding.
No identity check, synchronization, ownership barrier, retry or error branch is
removed. The source-owned Core/Shell load/unload boundaries remain callable
under LTO so the exact linked-image contract can exercise them independently.

Cold startup archive and ordinary session frames are kept separate. In this
exact image, the ARM entry, portable dispatcher and ordinary session frames
total 440 bytes versus the previous dispatcher's 552 bytes. The application
launch frame changes from 488 to 496 bytes. These are disassembly-derived entry
frame sizes, **not** whole-call-graph stack bounds or a new stack quota. The
cold startup entry has a different frame budget; no declared application stack
is reduced. Original foreground-stack observations must still cover normal
execution, failure cleanup and cold maintenance.

Validation includes the existing ASan/UBSan session/Home-input/deferred-unload
contracts, 19 original-storage boundary cases in each ARM and mixed profile,
synthetic-font host and actual ARM/mixed executions, and four exact Core/Shell
loader/relocation executions. The original filesystem-lock and pixel fixtures
assert an independently linked ARM return address even when their caller is
Thumb. Those instruction fixtures do not execute the original OS.

## Migration lifetime in 30120

The exact 30120 development AXRT is
`c26c0880ad4a59ea588142f2b483df84ca0e44fbce6f9e045e5c22328584c55e`,
built with the same pinned compiler, mixed instruction profile and development
switches as 30119. The complete legacy inventory and environment-copy engines
now belong to the existing temporary Shell module. Their verification,
journaling, exact source/target comparisons, durability barriers and retirement
algorithms remain unchanged. Core retains the original ARM adapters, invocation
scope, mounted FAT owner, shared file/loader validators and original allocator.
The cold startup archive does not load these migration engines or the Shell.

The 30121 boundary correction has AXRT SHA256
`5ca7abd45fa5d32f0298cd106bd08b014bb2778f8d7c9bfec96a2db7353fa1be`
and the same image, BSS, file and requested-page sizes as 30120. The private
module descriptor now retains the validated, published `image_bytes` extent.
Core uses that extent for the migration callback and excludes both BSS and
allocation slack. A callback must have at least four initialized bytes left,
including a possible two-halfword Thumb BL/BLX prefix. This is an initialized
image bound for a trusted private callback; AXRT does not expose per-section
execute permissions, and initialized read-only/data bytes are not distinguished
by this check.

| Allocation lifetime | 30119 request / pages | 30120 request / pages |
| --- | ---: | ---: |
| Core, including retained Bootstrap header and alignment | 89,943 B / 22 | 74,575 B / 19 |
| Temporary Shell, including migration in 30120 | 38,623 B / 10 | 55,111 B / 14 |
| Simultaneously requested code in the Shell session | 128,566 B / 32 | 129,686 B / 33 |
| Core code remaining during AXF execution | 89,943 B / 22 | 74,575 B / 19 |

The Core request is 15,368 bytes smaller than 30119, with 3,249 bytes of room
inside its nineteenth page. Relative to the reproduced 30118 baseline, the
Core request is 19,624 bytes smaller and requires four fewer computed pages.
The total AXRT file grows to 134,204 bytes: resource size and active RAM again
move in different directions. The independent module and explicit imports
increase the simultaneous Shell request by 1,120 bytes, which rounds to one
additional page. Thus original-OS validation must cover both the application
benefit and the Shell/migration peak, including allocation failure and retry.
These are exact build bounds, not observed original allocator availability.

The private boundary is `ax_migration_host`: 92 immutable ARM32 bytes containing
size/ABI, two borrowed service tables and nineteen fixed callbacks. There is
no symbol-name lookup or general dynamic linker. The Shell entry rejects a
short or incompatible table, missing callbacks and nested binding. It adapts
the existing Shell migration callback in a call-local operations record and
clears both borrowed bindings when the Shell returns. Core admits only an
appropriately aligned entry within the current Shell initialized image, excluding
BSS and allocation alignment slack, and marks the synchronous environment busy
until migration returns, including an error return. Core clears its Shell span
before unloading.
No module pointer or file owner is registered for a later invocation.

The additional call-local record uses stack; it does not reduce any existing
stack reservation. The 30120 Shell ARM entry frame is 112 bytes, and the ordinary
Core environment frame is 432 bytes. The migration engine's entry frame is
720 bytes, versus 728 in 30119; these individual prologues are not a total stack
bound. Application stacks and the guarded USB callback stack are unchanged.
The 30121 descriptor extension increases the Core environment frame to 440 bytes
after stack alignment; it does not change the reserved Runtime stack.

The complete native migration failure fixture runs through both direct calls
and the actual private import table under ASan/UBSan and real FatFs. It covers
destructor rewrites, source changes, torn retirement ledgers, flush/unlink
failures, corrupt receipts, restart/retry and exact final backups. The paired
ARM gate also executes the exact relocated module entry at two allocation
addresses, malformed/busy host bindings, Core phase admission and its busy/error
cleanup up to the opaque original-OS adapter. It verifies the host table lies
in read-only ELF data and migration entry code is absent from Core. The actual
original OS, USB, clean OFF and physical-device gates remain separate.

### Why migration precedes another USB move

Source attribution for 30119 assigns 9,612 code bytes to native migration and
4,372 to environment copying, plus 580 to the resident original adapter. A
diagnostic relink with migration removed entirely reduces the request by
17,640 bytes, but that nonfunctional image is only a size upper bound: the real
implementation retains shared validation/import owners and saves 15,368 bytes.
The diagnostic image is never a release or acceptance candidate.

The USB original adapter contains 6,812 code bytes, 217 constant bytes and
260 BSS bytes; the SCSI entry adds 52 code bytes. A separate diagnostic relink
removing the driver and entry saves 7,880 requested bytes. Even that incomplete
image would still require 21 Core pages, exceeding the twenty-page boundary by
143 bytes. Moreover, the same driver's quiet lease spans cold archive capture,
host transfer, receipt verification and final HID restoration. Moving it into
the current Shell would add the entire Shell to that cold path. A future private
maintenance module must retain its code, callback stack, DMA and quiet lease
until every original worker detaches and the final restoration completes.
USB callback or lock-held code must remain in ordinary resident allocation;
the fixed-image NAND pager is not a safe substitute for that ownership proof.

The 30116 row's AXRT SHA-256 is
`2aae7cd9c93a250414086b18829173ccb59c327bbb1c77eeb9fd4f5979351d27`.
Its Shell image is 37,224 B plus alignment allowance, or ten computed pages.
The AXRT file is 135,640 B because it also contains the Shell payload,
relocations and headers. File bytes are not Core resident RAM.
Bootstrap retains the 64-byte Core header; the independent Shell loader keeps
its header on the loading stack and requests image plus BSS plus seven bytes.

The ordinary original physical pool has 75 pages in the observed Rev19148
configuration. Image size, virtual allocation requests, physically committed
pages, unlocked/reclaimable pages and dynamic allocator headroom are different
quantities. In particular, an unlocked-page counter is not an available
`malloc` budget. Stock allocator metadata, live original objects, cache pages,
task stacks and temporary synchronization allocations must also fit. A smaller
image is not proof that a particular CAS calculation will finish.

## USB restore state

The old session structure contained `saved_platform` and 38 `saved_table`
words. Their only assignments copied `DEFAULT_PLATFORM` and `expected_table`;
they did not retain any additional original state. Admission already compared
the complete platform and 38-word callback table before publishing Aspex USB
callbacks. Restoration now reads those same immutable constants directly.
All identity checks, worker handoff, monitor ownership, DMA guards, SCSI stack
ownership and restore ordering remain in place.

This removes 156 bytes from the ARM32 session structure: 388 to 232 bytes.
The linked BSS reduces by 152 bytes after section alignment. Private observers
must derive the structure layout from the matching source/ELF: the stack-owner
field changes from offset 384 to 228. Applying an old offset to a new image
cannot provide valid lifetime evidence. The maintained 38-case ARM USB/DMA
contract passes after this change, including restore and interrupted-start
paths; this is not original-OS USB acceptance.

## Library choice and measured tradeoff

The mixed profile now links the pinned toolchain's `thumb/nofp/libc.a`.
The standard ARM profile keeps its previous library. ARM libgcc is retained in
both profiles: selecting the Thumb link-driver multilib made this candidate
Core 96 bytes larger and its Shell 24 bytes larger, so it was not selected.
The build receipt identifies the actual libc archive SHA-256 and profile.

An ARM926 instruction execution check called the linked `strcmp`, `strncmp`,
`memcmp` and `strchr` at all four alignments, with lengths from zero to 1,023,
including high bytes, equal and unequal inputs, and ARM/Thumb return states.
All 1,848 cases per image preserved input bytes, saved registers and SP and
returned the required C result. The tuned ARM `strcmp` remains identical.
The smaller other routines execute more instructions in these fixtures:

| Routine, equal 256-byte input; alignment 0 | Previous instructions | Selected instructions |
| --- | ---: | ---: |
| `strcmp` | 861 | 861 |
| `strncmp`, n=256 | 2,314 | 3,081 |
| `memcmp`, n=256 | 1,552 | 2,061 |
| `strchr`, search for terminating NUL | 336 | 470 |

These counts are complete function instruction counts, not milliseconds,
CPU cycles or Shell response times. The size choice frees an additional image
page together with removal of the redundant USB state; it does not make every
primitive faster. Directory comparison retains the previous `strcmp`.
Runtime and application benchmarks must continue to report this distinction.

## 中文说明

本页保留截至 `0x30121` 的标准库与 Core/Shell 预算决策。后续 Core 降至 15 页、
维护模块独立及实际锁页对照见 [Core30124 记录](maintenance-module-evidence.md)，
已完成的装载性能优化见 [Core30125 对照](module-load-performance.zh-CN.md)。

混合配置保留原厂调用边界的 ARM 代码与返回约束，选择同一固定工具链中的 Thumb
标准库，并删除 USB 会话里仅复制固定常量的恢复表。Core 映像与 BSS 的请求范围由
25 页依次降到 24 页、23 页、22 页。30120 又将完整迁移引擎放入临时 Shell，Core
请求降至 74,575 字节／19 页，所有验证、journal 与原件退休流程保留。代价是 Shell
从 10 页增至 14 页，Shell 阶段代码合计从 32 页增至 33 页；应用阶段减少 3 页。
上述页数由准确构建大小计算；实际原厂锁页、分配器
开销和应用余量仍须在该 SHA 的运行中确认，不能把未锁页直接当作可分配内存。

USB 原厂平台和完整回调表的身份检查仍然保留。会话结构缩小后，私有观察器必须
使用新布局，不能沿用旧的栈指针字段偏移。38 项实际 ARM 指令 USB/DMA 合约通过，
不等于新构建已经通过原厂 USB 或正常保存/OFF 验收。

这次标准库选择明确优先考虑一页物理内存的收益。`strcmp` 保持原实现；较小的
`strncmp`、`memcmp`、`strchr` 在所列输入下需要更多 ARM 指令。两种返回状态和
不同地址对齐的 3,696 次执行均通过语义、寄存器、栈及输入保全检查。指令数量
不能换算成未经校准的毫秒、频率或帧率，最终配置仍须结合实际应用运行决定。
