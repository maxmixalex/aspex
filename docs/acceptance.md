# Acceptance records / 验收记录

This index separates source/host contracts, actual original-OS model execution
and physical-device acceptance. Aspex 3.1 is a development branch. A PASS for one
operation and one artifact does not certify every source revision or complete a
release. Exact hashes and limitations travel with each record.

本页区分源码／宿主合同、原厂系统模型实际运行和实体机验收。Aspex 3.1 仍为开发分支；
某个操作、某个构建通过，不能外推为所有源码版本或整版发布通过。请连同记录中的精确
哈希和边界一起阅读。

## Recorded 3.1 original-OS runs / 已记录的 3.1 原厂系统运行

These records execute the original Rev19148 ARM OS in the maintained EmuGII
model. Selected source screenshots, compact audit summaries and presentation
scripts are public; proprietary firmware, NAND and full traces remain outside
Git. Dates below use UTC, with UTC+08:00 shown where the date differs.

以下运行使用维护中的 EmuGII 模型执行原厂 Rev19148 ARM 系统。仓库保留选用原始截图、
精简审计摘要和媒体重建脚本；不包含专有固件、NAND 或完整执行日志。

| Record / 记录 | Observed scope / 实际范围 | Exact evidence / 精确证据 |
|---|---|---|
| Shell and three AXFs / Shell 与三个应用 | Ordinary update, actual Hello World/GraphPad/Tally LCD, restored Shell selection, original UI/HID and ordinary OFF; 2026-12-07 / 普通更新、真实 LCD、返回选择与正常 OFF | [Media and limits](media/3.1/README.md), [artifact and audit hashes](media/3.1/sources.json) |
| System Information and Benchmark / 系统信息与基准 | Four information pages and eight bounded workloads; 83 commands, 2,070 observed calls / 四页信息、八项有界测试 | [Media and interpretation](media/3.1-diagnostics/README.md#system-information), [run identities](media/3.1-diagnostics/sources.json) |
| Explicit paging / 显式分页 | 256 KiB and 1 MiB logical workloads with 8 KiB cache, cleanup results and bounded heap trials; 40 commands, 664 calls / 两种逻辑容量、清理与分配尝试 | [Memory evidence and RAM limits](media/3.1-diagnostics/README.md#memory-benchmark) |
| Standard C | Two workloads, private/public counters 13 and 14 matched by independent USB readback, 1 MiB resource checks; 27 commands, 1,176 calls / 两轮计数与 USB 读回、资源检查 | [Standard C evidence](media/3.1-diagnostics/README.md#standard-c) |

The latter three runs ended on 2026-12-07 UTC, or **2026-12-08 in UTC+08:00**.
All selected application LCD states have zero differences across 32,512 pixels
against their real G0 backing. Each accepted run checks invocation cleanup and
successful ordinary original OFF/save. A successful display request alone is
not a hardware completion fence. The GIFs use fixed holds; they are neither
real-time footage nor performance measurements.

后三组运行在 UTC 12 月 7 日结束，对应中国时间 **12 月 8 日**。选用应用画面逐一核对
32,512 像素，与真实 G0 零差异，并完成调用清理和原厂正常 OFF 保存。显示请求成功
本身不是硬件完成屏障；GIF 固定停留展示，不是实时录像或性能测试。

## Build and API contracts / 构建与接口合同

The [maintenance guide](maintenance/README.md) lists the maintained quality and
packaging commands. Native C checks, actual ARM adapter contracts, SDK library
contracts and the optional C++ profile gate are distinct from original-OS
execution. The C++ gate includes ARM allocation/RAII/OOM contracts and an
independent extracted SDK build. The SDK closure gate builds all six default C
AXFs, all four optional SDK libraries and the optional-library/paged-memory
examples without requiring C++ inputs for those C builds.

[维护指南](maintenance/README.zh-CN.md)列出正式质量和打包命令。C、ARM 适配器、SDK 库
以及可选 C++ 门禁各自验证相应合同，不代替原厂系统实际执行。C++ 门禁包含 ARM 分配、
RAII、OOM 合同与独立 SDK 解压构建。SDK 闭包检查覆盖六个默认 C 应用、四个可选库及
可选库／分页示例；这些普通 C 构建不依赖 C++ 输入。

Service discovery being present does not establish provider availability. The
current profile has no background threads, CPU-frequency control, wall-clock or
battery provider, or native original-math object service. The explicit paged
library is not transparent `malloc`/`new`, an MMU replacement or process isolation.
See the [SDK](../sdk/README.md) and [中文 SDK](../sdk/README.zh-CN.md).

查询接口存在不表示服务可用。当前没有后台线程、CPU 调频、日历时钟／电量提供程序或
原厂数学对象服务。显式分页不是透明 `malloc`／`new`、新 MMU 或进程隔离。

## Boundaries still requiring separate evidence / 仍需单独验收的边界

The linked 3.1 records do not establish the final candidate's long 104-launch /
52-Standard-C sequence, cold-start and update retention of Settings and user
data, all typed original-user-object retention, complete uninstall/pure-stock
restoration, large CAS execution, or physical Rev17818/Rev19148 deployment and
recovery. No UI prototype, host decoder, archive receipt or diagnostic entry is
counted as an implemented full-removal operation. Use the working
[backup/recovery steps](user/backup-recovery.md) within their stated scope.

上面的 3.1 记录尚不能证明最终候选的 104 次启动／52 次 Standard C 长序列、设置与用户
数据在冷启动／升级后的保持、全部类型原厂对象保持、完整卸载与纯原厂恢复、大型 CAS
实际运行，或 Rev17818／Rev19148 实体机部署及恢复。界面、宿主解码器、归档回执和诊断
入口均不视为完整卸载实现。现有可执行操作见[备份恢复指南](zh-CN/backup-recovery.md)。

## Previous exact-build evidence / 既有精确构建证据

- [3.0 development acceptance](acceptance/3.0.0.md) and
  [中文记录](zh-CN/acceptance-3.0.0.md): migration, USB, resident launches, fresh
  creation, native archive and NAND-call repair on their stated artifacts.
- [2.x history](history/2.x/README.md): the former App/Files architecture,
  including [2.0.3](history/2.x/acceptance/2.0.3.md),
  [2.1.0](history/2.x/acceptance/2.1.0.md) and
  [2.2.5](history/2.x/acceptance/2.2.5.md).

Those successful observations remain valid for their recorded versions; failed
or interrupted runs remain failed. A later source change requires its own
applicable gate. Historical workflows are not current installation instructions.

既有通过结果只属于所记录的版本；失败和中断不会因为后续修复而改记通过。后续代码需
重新完成适用门禁，历史流程也不作为当前安装步骤。
