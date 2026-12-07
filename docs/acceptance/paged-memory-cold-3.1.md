# Explicit paging after cold start / 显式分页冷启动清理验证

**PASS for `memory-cold-run3`, 2026-12-08 UTC+08:00; original-OS model only.**
The separate [Memory Benchmark run](../media/3.1-diagnostics/README.md#memory-benchmark)
had already exercised 256 KiB and 1 MiB logical regions using an 8 KiB page
cache. This run checks the resulting ordinary filesystem after normal OFF and
a new model process. It does not launch a new AXF or repeat a RAM measurement.

**`memory-cold-run3` 通过，中国时间 2026 年 12 月 8 日，仅属原厂系统模型验证。**
先前独立的 [Memory Benchmark 运行](../media/3.1-diagnostics/README.md#memory-benchmark)
已使用 8 KiB 缓存执行 256 KiB 和 1 MiB 逻辑区域。本次检查其正常 OFF 后、在新模型进程
中实际挂载的普通文件系统，没有重新启动 AXF，也没有重新测量 RAM。

## Checks / 检查内容

| Check / 检查 | Observed result / 结果 |
|---|---|
| Temporary backing directory / 临时后备目录 | `/System/Temp` exists and is empty before and after a real Linux remount / 实际 Linux 重新挂载前后均存在且为空 |
| Two benchmark backing paths / 两份测试后备文件 | Both absent after cold start / 冷启动后均不存在 |
| Retained file inventory / 保全文件清单 | The 17 baseline members match; the only additional directory is the empty `System/Temp` / 17 项基线匹配，仅增加空的临时目录 |
| Read-only USB evidence / USB 只读证据 | 174 completed SCSI commands; checked actual responses and host file reads / 174 条完成的 SCSI 命令，核对实际应答与主机文件读回 |
| Original HID / 原厂 HID | Eight control transactions, five interrupt reports, 18 staging operations / 八次控制事务、五次中断报告、18 次暂存操作 |
| Tracked invocation allocations / 跟踪到的调用分配 | 25 raw and two scoped allocation/free pairs, no retained tracked owner / 25 对原始申请及两对作用域申请全部配对释放 |
| Shutdown / 关机 | Original save and ordinary OFF complete; no pending observed calls / 原厂保存及普通 OFF 完成，没有未返回的被观察调用 |

The independent audit checks 13 commands, 206 observed calls and 412 raw RSP
call boundaries. It verifies the exact input hashes, original save sequence,
compressed checkpoint and decompressed NAND hash. No post-observation guest
memory writes supply the result.

独立审计核对 13 条命令、206 次观察到的调用和 412 个原始 RSP 调用边界，并检查精确
输入哈希、原厂保存顺序、压缩检查点及解压后的 NAND 哈希。结果不依赖观测后的客体
内存写入。

| Evidence / 证据 | SHA-256 |
|---|---|
| Independent audit / 独立审计 | `9932b3785398fa975d9db1e29b2e21c91a964777c1415f8dbe925fe2a7e80a55` |
| Normal-OFF NAND / 正常 OFF NAND | `40c1c308c51bf5b226a85ef5b006b8ca65f1bb53c180606197541e4f160a8e25` |
| Compressed checkpoint / 压缩检查点 | `83f18a0424ade50aafab35c23ed154321c48e51e1753439a04c00cb3765d365f` |
| Retained baseline archive / 保全基线归档 | `494af55c02acbf10d5e1be051913d6a1e63da14763e16d82a77f902e05a5a1c9` |

## Limits / 边界

This verifies cleanup of these explicitly paged temporary files across cold
start. It does not provide transparent virtual addresses, ordinary `malloc` or
`new` beyond RAM, a new pager, physical peak-RAM measurement, or multithreaded
paging. It does not establish arbitrary original-user-object retention.
The failed earlier cold attempts remain failed: stale USB-ready observation
and a host disk-space interruption were separately diagnosed and preserved.

本记录证明这两份显式分页临时文件跨冷启动清理，不提供透明虚拟地址、超过 RAM 的普通
`malloc`／`new`、新分页器、物理 RAM 峰值测量或多线程分页，也不证明任意原厂用户对象
保全。之前因 USB 就绪观测问题和主机磁盘空间中断而失败的冷启动尝试仍保留为失败记录。

[SDK contract / SDK 合同](../../sdk/paged-memory.md) ·
[Acceptance index / 验收索引](../acceptance.md)
