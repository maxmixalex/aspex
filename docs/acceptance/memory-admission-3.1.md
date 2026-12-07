# Experimental memory admission / 实验性内存分配准入

**PASS for the exact `0x30108` original-OS model experiment, 2026-12-08 UTC+08:00
(2026-12-07 UTC).**
The unchanged 17-page C++ control application runs once and returns normally.
Its second image allocation succeeds in the original allocator, then the
experimental Aspex policy releases it and returns a normal memory error before
application entry. File readback, Shell return, USB, original HID and normal OFF
complete. This policy remains opt-in and is not a general filesystem or GUI
out-of-memory guarantee.

**精确 `0x30108` 候选的原厂系统模型实验通过，中国时间 2026-12-08
（2026-12-07 UTC）。**
未缩小的 17 页 C++ 对照应用首次运行并正常返回。第二次映像分配在原厂分配器中成功，
随后被实验性 Aspex 策略原样释放，在进入应用前返回正常的内存不足错误。文件读回、
返回 Shell、USB、原厂 HID 及正常 OFF 均完成。该策略默认关闭，不构成原厂文件系统或
GUI 在任意低内存状态下均能正常返回的保证。

## Candidate and policy / 候选与策略

| Item / 项目 | Exact value / 精确值 |
|---|---|
| Runtime version / 版本 | `0x30108` |
| AXRT file / 文件 | 164,440 bytes; SHA-256 `dd1e01049bc93725259d1930680d40e82b4c69d2a8ff97ed121478dacaa50968` |
| Loaded image and BSS / 装载映像及 BSS | 160,328 + 456 bytes |
| Cost against the default baseline / 相对默认基线的开销 | +24 image bytes; no additional BSS / 映像增加 24 字节，BSS 不增加 |
| Control AXF / 对照应用 | SHA-256 `32af4e0709f081c0419143034b07b00749ff71df3aa70575ee4fbe649bb85db1` |
| Control allocation / 对照装载请求 | 68,967 bytes, 17 pages; original 16 KiB stack / 68,967 字节、17 页，保留原 16 KiB 栈 |

With `--experimental-memory-reserve`, a successful new original allocation must
also pass the existing pointer guard and leave at least seven class-0
not-locked pages before Aspex publishes ownership. A count below seven or above
the verified 75-page pool causes raw release and `NULL`, without a live-counter
increment. Two pages beyond the original five-page reserve are a necessary
lower bound from the prior failing storage-sync trace, not a sufficient bound
for every original operation. Default-off output is byte-identical to the
`0x30106` baseline recorded in the [compact evidence](memory-admission-3.1.json).

启用 `--experimental-memory-reserve` 后，新分配须先通过原厂成功状态与现有指针检查，
再在 Aspex 发布所有权前确认 class-0 至少有七个未锁页。少于七页或超出已验证的 75 页
池范围时，原样释放并返回 `NULL`，不增加存活分配计数。原厂五页保留量之外的两页来自
先前失败同步轨迹的必要下界，并非所有原厂操作的充分余量。关闭选项的产物与精简记录中
的 `0x30106` 基线逐字节一致。

Original allocator mode/flags, its five-page policy, exception handling,
storage locks, existing allocations and mandatory close/sync/recovery behavior
are unchanged. The C++ control retains `printf`, vector/sort, `unique_ptr`, RAII
and its original stack. It is separate from the smaller C++ example and the
experimental mixed ARM/Thumb Runtime.

原厂分配器模式与标志、五页政策、异常处理、存储锁、已有分配，以及必须执行的关闭、
同步与恢复操作均未改变。C++ 对照保留 `printf`、vector/sort、`unique_ptr`、RAII 和
原栈设置；它与较小的 C++ 示例、实验性 ARM/Thumb 混合 Runtime 分开验证。

## Observed runs / 实际运行

| Run / 运行 | Audited result / 独立审计结果 |
|---|---|
| Ordinary USB update / 普通 USB 更新 | 32 commands, 627 calls, 1,254 raw boundaries; zero AXF entries; original HID and OFF / 32 条命令、627 次调用、1,254 个原始边界；未进入 AXF，完成原厂 HID 与 OFF |
| Cold acceptance / 冷启动验收 | 55 commands, 1,398 calls, 2,796 raw boundaries; first normal execution, second normal rejection / 55 条命令、1,398 次调用、2,796 个原始边界；首次正常运行、第二次正常拒绝 |
| Tracked ownership / 跟踪所有权 | 204 raw and 24 scoped allocation/free pairs balanced; two new raw requests rejected / 204 对原始申请、24 对作用域申请配对释放，两笔新原始请求被拒绝 |
| Actual display / 实际显示 | Six subframes checked against saved G0 and all 130,048 scaled LCD pixels per frame / 六帧与保存的 G0 及每帧 130,048 个缩放 LCD 像素核对 |
| Persistence and shutdown / 持久化及关机 | Original 17-byte file before/after, Linux remount readback, retained inventory, USB stack lifecycle, HID and ordinary OFF all pass / 原 17 字节文件前后及 Linux 重挂载读回、保全清单、USB 栈生命周期、HID 和普通 OFF 均通过 |

| Allocation / 分配 | Original result / 原厂结果 | Not-locked pages / 未锁页 | Outcome / 结果 |
|---|---|---:|---|
| First image, 68,967 bytes / 首次映像 | Success / 成功 | 7 | Accepted; normal display, F6, close and return / 接受，正常显示、F6、关闭并返回 |
| Later first-app request, 1,059 bytes / 首次应用中的后续请求 | Success / 成功 | 5 | Released; counter 181→181; application still returns 0 / 释放，计数 181→181，应用仍返回 0 |
| Second image, 68,967 bytes / 第二次映像 | Success / 成功 | 6 | Released; counter 185→185; loader −8, launch `AX_E_RESOURCE` (−9), no application entry or file open / 释放，计数 185→185，未进入应用或打开其文件 |

The second rejection is verified as original allocation → pointer guard →
readonly page query → raw release → `NULL`. Both zero-image cleanup calls return;
the empty display ticket causes no original redraw. The actual Shell displays
memory error 9 and returns to the selection after ordinary F6. First successful
exit separately verifies scope retirement → execution-image release → original
display restoration. The 1,059-byte case does not establish a general libc
fallback contract.

Only the first attempt enters application code and returns application status 0.
The rejected attempt's launch report retains an initialized application-status
field of 0; this is not a second application return.

第二次拒绝核对了“原厂分配 → 指针检查 → 只读页查询 → 原样释放 → `NULL`”的实际顺序。
两个空映像清理调用均返回，空显示票据不触发原厂重绘。实际 Shell 显示内存不足错误 9，
普通 F6 后恢复选中项。首次成功退出另行验证“作用域清理 → 执行映像释放 → 原厂显示恢复”。
1,059 字节请求的结果不能推广成通用 libc 回退合同。

只有首次尝试进入应用代码并返回应用状态 0。被拒绝的尝试在启动报告中保留初始化的
应用状态字段 0；这个字段不代表应用第二次执行并返回。

## Page accounting and limits / 页记录与边界

The supplemental audit checks 35 exact memory replies across five snapshots.
After the second attempt, browser allocation count is 183 before and after;
class-0 not-locked count/bitmap and class-2 virtual-free count/bitmap recover
with 23 pages, and class-4 state recovers. **Not every bitmap is identical:**
class-0 primary page 68 changes 0→1, its primary-free count changes 1→0, and
search hints change. These observations are retained rather than described as
complete physical-memory restoration.

补充审计核对五份快照中的 35 次精确内存回复。第二次尝试前后浏览器的分配计数均为 183，
class-0 未锁页及其位图、class-2 虚拟空闲页及其位图恢复为 23 页，class-4 状态也恢复。
**并非所有位图完全一致：**class-0 主位图第 68 页从 0 变为 1，主空闲计数从 1 变为 0，
搜索提示也发生变化。报告保留这些事实，没有称为物理内存状态完全复原。

Not-locked pages can belong to original caches; they are not unused physical
RAM or promised `malloc` capacity. Original service work takes the first active
application down to five not-locked pages after admission. Thus this is neither
a global seven-page floor nor a concurrency reservation. Tracked requested-byte
peak 79,160 is not physical peak RAM. No physical-device, general internal-OOM,
transparent paging or large-CAS guarantee is established.

未锁页可能属于原厂缓存，不等于未使用物理 RAM，也不是承诺可供 `malloc` 的容量。
首次应用准入之后，原厂服务实际将未锁页降到五页，因此这既不是全局七页下限，也不是
并发预留。跟踪请求字节峰值 79,160 不是物理 RAM 峰值。本记录不证明实机、任意原厂
内部 OOM、透明分页或大型 CAS 的可用性。

The earlier v18 cold attempt remains **FAIL**: after the first normal return,
the private observer requested a return sequence omitted by its bounded summary.
It completed no normal OFF and supplies no healthy seed. A separate v19 adds
only that host summary integer; three projection tests pass. Runtime, AXF,
source seed, 55 commands and the original 40M/180M virtual-time bounds remain
unchanged. Its successful result does not relabel the earlier failed record.
Public ARM tests compile an independently authored semantic query fixture;
original firmware bytes and raw traces are not included here.

此前 v18 冷启动仍保留为 **FAIL**：首次正常返回后，私有观察器读取了有界摘要未保存的
返回序号。该次没有正常 OFF，也不能提供健康种子。独立 v19 仅增加这个主机摘要整数，
三项投影测试通过；Runtime、AXF、源种子、55 条命令与原 40M/180M 虚拟时间界限均不变。
新成功记录没有改写旧失败结论。公开 ARM 测试从自主编写的语义查询源码编译 fixture；
这里不包含原厂固件字节或原始轨迹。

[Compact identities / 精简身份记录](memory-admission-3.1.json) ·
[Adapter contract / 适配器合同](../development/original-memory-adapter.md)
