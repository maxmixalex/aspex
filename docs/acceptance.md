# Acceptance records / 验收记录

This index separates source/host contracts, actual original-OS model execution
and physical-device acceptance. Aspex 3.1 is a development branch. A PASS for one
operation and one artifact does not certify every source revision or complete a
release. Exact hashes and limitations travel with each record.

本页区分源码／宿主合同、原厂系统模型实际运行和实体机验收。Aspex 3.1 仍为开发分支；
某个操作、某个构建通过，不能外推为所有源码版本或整版发布通过。请连同记录中的精确
哈希和边界一起阅读。

## Current closure records / 当前交付验收入口

The later records below supersede earlier *pending* statements only for their
explicitly identified builds. They retain failed test plans and completed
recovery tails separately. A final combined candidate and physical-device
deployment still need their own acceptance.

以下较新记录仅更新各自明确构建的待验收状态；失败的测试流程与成功的恢复尾段分别保留。
最终组合候选与实体机部署仍需完成对应验收。

| Area / 范围 | Completed observation / 已完成观测 | Record / 记录 |
|---|---|---|
| Current Rev17818 first use / 当前 Rev17818 首次使用 | Runtime 3.1.58: default 32 MiB creation, ordinary USB copy, CAS LOG(100)=2, same-run session save/reopen and normal SAVE/OFF; SB RAM bootstrap model / 默认容量创建、普通 USB、对数与会话保存重开、正常关机；SB RAM 引导模型 | [Actual LCDs and exact scope](media/cas-native-model/first-use-runtime140/README.md) |
| CAS and natural input / CAS 与自然输入 | Core33: decimal logarithm, exact/approximate fractions, history, ODE/eigensystem/special functions, saved draft, Ans, Chinese UI and normal OFF / 对数、分数切换、历史、高级数学、草稿、Ans、中文及正常关机 | [Exact combinations and limits](development/cas-product-evidence.md) |
| Matrix policies / 矩阵策略 | Actual 24 × 24 RAM, optimized paged and legacy paged computation, guest timing, memory and I/O / 三策略实际计算、Guest 时间、内存及读写 | [Three-policy measurements](development/cas-product-evidence.md#three-policy-24--24-matrix-measurements) |
| Large SDK application / 大型 SDK 应用 | 65,535-record input, 128 KiB logical store, successive code modules, USB readback, cleanup and OFF / 最大输入、分页数据、连续覆盖模块、USB 读回及退出 | [Core33 SDK run](development/sdk-original-model-3.1.md) |
| Original C workers / 原厂 C 任务 | Concurrent original tasks, isolated newlib state, real OOM, retirement and normal OFF / 并发任务、独立 C 库状态、分配失败、任务回收及关机 | [Exact worker evidence](development/c-workers-original-evidence.md) |

Current model and physical Rev17818 boundaries are recorded in
[hardware readiness](hardware/readiness.md). The records do not require
mechanically repeating the old 104-launch sequence: final acceptance must cover
the actual changed binaries, shared state and product lifecycle.

Rev17818 当前模型与实体边界见[硬件状态](hardware/readiness.md)。最终验收覆盖实际变更的
二进制、共享状态与产品生命周期，不要求机械重复旧版 104 次启动流程。

## Rev17818 Runtime 3.1.58 removal and stock recovery / 卸载与原厂恢复

The recorded Runtime 140 (`0x3013a`, 3.1.58) first-use descendant completed
archive export and a matching complete NativeBackup before native removal. On
2026-12-12 UTC, the following sequence closed on independent NAND copies using
the corrected `nand-program-bits-v5` model:

1. Stage 7 was interrupted by `SIGXCPU`. Its failed report remains unchanged.
   The actual native journal selected generation 19, `FINAL_PURGING`, cursor
   6/9, with no pending action. Same-candidate zero-write revalidation preceded
   a real native resume. The finalizer checked 149 inventory members and
   completed nine owned-resource actions; Stage 9 removed both control files.
2. Original System replicas were restored in order 70 → 60 → 50. Each used
   its own preserved **7,471,104-byte original image**, including its original
   suffix: erase, full-capacity blank read, ordered full programming, then full
   target and protected-peer readback. These were not V1 differential writes.
   Stage 70's native mapper relocation was independently recomputed with all
   mapped user blocks unchanged; its strict raw-difference record remains
   false. Stages 60/50 had no raw data or OOB changes outside the selected System.
3. The original UI showed exactly 15 stock Apps and no Aspex entry, ASPEX5
   returned 5, Note remained empty, and newly entered 2+3 returned 5. Original
   USB HID completed, followed by normal SAVE/OFF with every save check true
   and both global flushes and close returning zero.
4. A separate restart from that saved copy retained Home 2+3=5, the 15 Apps
   and ASPEX5=5. It closed normally without repeating HID or SAVE. Both UI
   sessions exited zero and their input copies remained unchanged. The original
   SAVE report's `cold_persistence_verified=false` was retained; the later
   completion binds the independent restart evidence instead of editing it.

Runtime 140 首次使用后继先完成归档和与完整导出匹配的 NativeBackup，再执行原生卸载。
Stage 7 的 `SIGXCPU` 中断原样保留；真实 journal 为 gen19、`FINAL_PURGING`、cursor6/9、
无 pending，经同候选零写重核后实际续接。最终器核验 149 项清单、完成 9 项所属资源处理，
Stage 9 移除 2 个控制文件。随后按 70 → 60 → 50 逐份擦除、全容量空白检查、完整顺序写入
和目标／保护副本读回，恢复各自保留的 7,471,104 字节原件及原始后缀，不使用 V1 差分覆盖。
第 70 份的原厂映射迁移经独立重算，全部映射用户块不变；严格 raw 差异的 false 记录保留。
第 60、50 份系统范围外的 data/OOB 全等。原厂 Apps15／无 Aspex、ASPEX5=5、空 Note、
新计算 2+3=5、HID 和正常 SAVE/OFF 均通过；独立短重启再次看到保存的 2+3=5、Apps15
和 ASPEX5=5，随后正常关闭，不重复 HID／SAVE，也不改写原 SAVE 报告。

Private audit locators under `aspex-v5-lifecycle-r1` / 私有审计根下的小回执定位：

| Receipt / 回执 | SHA-256 |
|---|---|
| `terminal-v3/terminal-receipt.json` | `3217d5f1ffc6d736f4013ff933245cd3938facf244ad26ce23e12625068908c6` |
| `stock-restore-full/overall-restoration.json` | `06e2fdc7f3e92988777653e3035d115bce7da632bb55d7953ce2e62e6e7e2cb5` |
| `stock-ui/completion.json` | `52f8e038b8df37a0e5bcb2fd6084d92ade572ca8197f98b5618ad44c75fde1a0` |

This is exact-build, model-only lifecycle evidence using **SB RAM bootstrap,
not ROM cold boot**. It neither authorizes physical writes nor establishes
physical-device acceptance, every original object type, another Runtime/revision,
or a complete 3.1 release. No firmware, NAND, disassembly or raw trace is included
in this documentation update.

本记录只覆盖上述精确构建的模型生命周期。**SB RAM 引导不等于 ROM 冷启动**；它不授权
实机写入，不证明实体机、全部原厂对象类型、其他 Runtime／revision 或完整 3.1 发行已通过。
此文档更新不包含固件、NAND、反汇编或原始日志。

## Earlier 3.1 original-OS runs / 较早的 3.1 原厂系统运行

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
| C++17 on Runtime `0x30106` | Exact 9-page example runs twice in a fresh process; three LCD states, file readback, deferred display restore and normal OFF / 精确 9 页示例在新进程运行两次，三幅 LCD、文件读回、延后显示恢复与正常 OFF | [Two-phase evidence and retained 17-page failure](acceptance/cpp-30106.md), [actual media](media/3.1-cpp/README.md) |
| C++ synchronization on Core `0x30121` / C++ 同步组合 | 19-page Core; two computation tasks plus a periodic notifier, normal completion and real early cancellation, complete release/HID/OFF / 19 页 Core、两计算线程与周期通知、自然完成与实际提前取消、完整释放及关机 | [Exact artifacts, two independent audits and actual LCDs](acceptance/cpp-sync-30121.md) |
| Optional mixed Runtime `0x30109` / 可选混合 Runtime | 32-page Runtime, ordinary update and two cold-process C++ launches; actual original-function/ARM-adapter/Thumb-restore returns, USB/HID/OFF / 32 页 Runtime、普通更新与两次冷进程应用启动，三层实际返回及正常 OFF | [Exact profile, memory observations and audit revision](acceptance/runtime-profiles-3.1.md) |
| Experimental memory admission `0x30108` / 实验性内存准入 | Unchanged 17-page C++ control runs once; a later image allocation is released before entry and reports a normal resource error; files, Shell, USB/HID/OFF pass / 原 17 页 C++ 对照首次运行，后续映像在进入前释放并正常报资源不足，文件、Shell、USB/HID/OFF 通过 | [Exact policy, page accounting and limits](acceptance/memory-admission-3.1.md) |
| Settings and Unicode / 设置与 Unicode | English/Chinese Shell, two volume bars, long names, previews and capacity pages; 50 commands, 710 calls / 中英文、双卷条、长文件名、预览与容量页 | [Actual LCDs](media/3.1-settings/README.md), [record](acceptance/settings-3.1.md) |
| Settings cold start and update / 设置冷启动与更新 | Separate process, ordinary Runtime update and two subsequent USB sessions; both slot hashes retained / 独立进程、普通更新及随后两次 USB，配置双槽哈希保持 | [Exact versions and persistence](acceptance/settings-3.1.md) |
| Paged-file cleanup after cold start / 分页文件冷启动清理 | Both temporary files absent, empty directory before/after real remount, 17 retained members / 两份临时文件不存在，实际重新挂载前后目录为空，17 项保全清单匹配 | [Cold-start evidence and limits](acceptance/paged-memory-cold-3.1.md) |
| SDK math and graphics / SDK 数学编辑与图形 | 13 structured editing states, original Unicode glyphs and packed gradient; independent MIT example / 13 个结构编辑状态、原厂 Unicode 字形与打包渐变，独立 MIT 示例 | [Actual LCDs and source](media/3.1-sdk/README.md) |
| Original archive v2 / 原厂 v2 归档 | Initial 88-file and later 89-file backups verified through read-only USB; later run observes 242 raw slots and 89 handle identities / 首次 88 文件与后续 89 文件备份经只读 USB 核验，后续观察 242 原始槽及 89 句柄身份 | [Record and remaining removal gates](acceptance/archive-v2-3.1.md), [LCDs](media/3.1-archive/README.md) |
| 104 launches and 52 Standard C workloads / 104 次启动与 52 次 Standard C 工作负载 | Four independent AXFs × 26; counters 13–64; three USB readbacks; 182 LCD states, 106 heap captures and normal OFF on Runtime `0x30103` / 四个独立 AXF 各 26 次、三次 USB、182 幅 LCD、106 次堆快照及正常 OFF | [Time-bound independent audit](acceptance/long-sequence-3.1.md), [actual media](media/3.1-long-sequence/README.md) |
| Original Home scalar / 原厂 Home 标量 | `Z` written through the original UI, cold-read before and after an ordinary Runtime update; bounded saved-file comparison / 原厂界面写入 Z，普通 Runtime 更新前后冷读，并比对有界已保存文件 | [Exact object, update and cold-start scope](acceptance/original-data-3.1.md) |

The runs after the initial Shell record ended on 2026-12-07 UTC, or
**2026-12-08 in UTC+08:00**.
All selected application LCD states have zero differences across 32,512 pixels
against their real G0 backing. Each accepted run checks invocation cleanup and
successful ordinary original OFF/save. A successful display request alone is
not a hardware completion fence. The GIFs use fixed holds; they are neither
real-time footage nor performance measurements.

首组 Shell 之后的运行在 UTC 12 月 7 日结束，对应中国时间 **12 月 8 日**。选用应用画面逐一核对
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

Service discovery being present does not establish provider availability. Use
the selected build's declared providers and the [SDK](../sdk/README.md), including
its owned computation-task and copied original-object contracts. The explicit
paged library is not transparent `malloc`/`new`, an MMU replacement or process
isolation; [the original pager investigation](development/memory-paging-research.md)
records the supported alternative and the unresolved transparent-paging boundary.

查询接口存在不表示服务可用。请以所选构建声明的提供程序及[中文 SDK](../sdk/README.zh-CN.md)
中的计算任务、原厂对象复制契约为准。显式分页不是透明 `malloc`／`new`、新 MMU 或进程隔离；
[原厂分页调查](development/memory-paging-research.md)保留实际替代机制及透明分页的未闭合边界。

## Boundaries still requiring separate evidence / 仍需单独验收的边界

The linked records do not by themselves establish the final combined candidate,
all typed original-user-object retention, complete uninstall/pure-stock
restoration on both supported revisions, or physical deployment and recovery.
No UI prototype, host decoder, archive receipt or diagnostic entry is
counted as an implemented full-removal operation. Use the working
[backup/recovery steps](user/backup-recovery.md) within their stated scope.

上述记录不能直接证明最终组合候选、全部类型原厂对象保持、两个受支持版本的完整卸载与
纯原厂恢复，或实体机部署及恢复。界面、宿主解码器、归档回执和诊断
入口均不视为完整卸载实现。现有可执行操作见[备份恢复指南](zh-CN/backup-recovery.md)。

The Settings cold/update, temporary-paging cleanup, 104-launch and two C++ launch records
above close their specific checks on their stated inputs. The earlier 17-page C++
pressure runs remain failed; the smaller example does not repair them. A separate
opt-in `0x30108` experiment now demonstrates one normal execution followed by a
bounded rejection of a later low-margin load. It does not establish a general
original-service out-of-memory guarantee. Later exit-path changes and a final
release candidate still require the applicable reruns. The MIT SDK math example
does not establish Eigenmath CAS execution or physical LCD gray-level precision.

上面的设置冷启动／更新、分页临时文件、104 次启动及两次 C++ 运行记录闭合了各自精确输入上的检查。
早期 17 页 C++ 压力运行仍保留失败，较小示例的成功不是其修复。独立、默认关闭的
`0x30108` 实验已验证首次正常运行，后续低余量装载在进入前受控拒绝；这不构成原厂
服务在任意内存不足条件下都能正常返回的保证。后续退出路径变更和最终候选
仍需适用复测。MIT SDK 数学示例不证明 Eigenmath CAS 已运行，也不证明
实体 LCD 的灰度级数。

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
