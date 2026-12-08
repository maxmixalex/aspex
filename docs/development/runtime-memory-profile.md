# Mixed Runtime library and USB state budget

This records the December 2026 size decision for the mixed ARM/Thumb profile.
It is a build and instruction-contract result. Original-OS acceptance belongs
to the exact AXRT hash and is recorded separately; the computed page counts
below are not a measurement of all original-OS allocations.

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

The last row's AXRT SHA-256 is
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

混合配置保留原厂调用边界的 ARM 代码与返回约束，选择同一固定工具链中的 Thumb
标准库，并删除 USB 会话里仅复制固定常量的恢复表。Core 映像与 BSS 的请求范围由
25 页依次降到 24 页、23 页。上述页数由准确构建大小计算；实际原厂锁页、分配器
开销和应用余量仍须在该 SHA 的运行中确认，不能把未锁页直接当作可分配内存。

USB 原厂平台和完整回调表的身份检查仍然保留。会话结构缩小后，私有观察器必须
使用新布局，不能沿用旧的栈指针字段偏移。38 项实际 ARM 指令 USB/DMA 合约通过，
不等于新构建已经通过原厂 USB 或正常保存/OFF 验收。

这次标准库选择明确优先考虑一页物理内存的收益。`strcmp` 保持原实现；较小的
`strncmp`、`memcmp`、`strchr` 在所列输入下需要更多 ARM 指令。两种返回状态和
不同地址对齐的 3,696 次执行均通过语义、寄存器、栈及输入保全检查。指令数量
不能换算成未经校准的毫秒、频率或帧率，最终配置仍须结合实际应用运行决定。
