# Archive v2 original-OS acceptance / 原厂系统归档 v2 验收

The later [Core30125 full lifecycle](archive-core30125.md) records the complete
18-step export, external USB verification, resource release and normal OFF on
the 15-page Core. It has its own exact artifacts and scope; the historical
receipts below remain unchanged.

后续 [Core30125 完整生命周期](archive-core30125.md)记录 15 页 Core 上的 18 步导出、
外部 USB 核验、释放及正常 OFF，精确构建与范围单独列出；下列历史回执保持不变。

**PASS for the recorded artifact and run:** `archive-v2-export-run2` completed
on 2026-12-07 UTC (2026-12-08 UTC+08:00). This is actual execution of the original
Rev19148 ARM OS in the maintained model, followed by an independent offline
audit. It is a logical saved-file backup result, not complete uninstall,
original-object reconstruction or physical-device acceptance.

**所记录构建与运行已通过：** `archive-v2-export-run2` 于 UTC 2026-12-07 完成，
对应中国时间 12 月 8 日。该结果来自模型中的原厂 Rev19148 ARM 系统实际执行及随后
独立离线审计，范围为已保存文件的逻辑备份，不代表完整卸载、原厂对象重建或实体机验收。

## Exact inputs / 精确输入

| Component / 组件 | Identity / 身份 |
|---|---|
| Archive-only helper | AXDG `0x41584447`, helper `0x00030001`, disk/transport v2; `aspex-original-archive-v2.axf` |
| Helper SHA-256 | `5b8b8d93f7ce3ca78923b746f5a3b05444146598ec7dc273efc88771066dd730` |
| Runtime SHA-256 | `9e378979d3a4ca69f55497ee4ca350897b63ee6b10601e40c4e54d2649e1541a` (`0x00030102`) |
| Host source commit | `b386cb621f672491ccba947069e817438ec1c9d1` |
| Independent audit SHA-256 | `acaf2a16e15caa09e5b4b2b7801eb486ddfd41711e212cab5ce84c21647bfe0f` |
| External backup receipt SHA-256 | `385225325a41d8e56994d1c4d1bb7effb024ceedac12b6bd0a7714e68eb87dbe` |

[The compact source record](../media/3.1-archive/sources.json) additionally binds
the model binary, firmware digest, checkpoint, source screenshots and renderer.
The helper was staged through ordinary Shell and USB input, followed by a
separately audited ordinary OFF. A new model process then consumed that one-time
request. The helper's relocated image, fresh BSS and private v2 context were
checked against its exact build. A later Runtime binary requires its own
applicable execution evidence.

[精简记录](../media/3.1-archive/sources.json)还绑定模型、固件摘要、检查点及原始截图。
helper 经普通 Shell／USB 暂存并完成单独审计的 OFF，再由新模型进程消费一次性请求；
实际重定位映像、清零 BSS 和私有 v2 上下文均与构建核对。该结果不自动覆盖后续 Runtime。

## What the audit independently checked / 独立核验内容

| Observation / 观察项 | Verified result / 已验证结果 |
|---|---|
| Complete command sequence | 14 commands, 2,254 completed observed calls, no pending calls at ordinary return/OFF |
| Original directory capture | 89 ordinal records; 88 content files and exactly one excluded active FAT container |
| Actual original content reads | 514,390 bytes from 299 original read calls; opened UTF16 arguments, per-read hashes and closed-file hashes agree with archived payloads |
| Raw identities | 1,543 original raw-slot returns; each retained slot/token matches its pre-content and post-content observations |
| Native stream | 482 frames, 830,059 bytes; independently observed stream and the mounted-MSC copy have identical SHA-256 |
| External ordinary FAT tree | 28 files, 14 directories, 3,825,867 file bytes; separate host destination, output readback and second source pass verified |
| Host DMA | 1,498 transfers; live dQH/dTD/buffer exclusion sets reconstructed from original RSP replies; 1,105 used another staging span; all temporary SRAM restored before CPU resume |
| Actual LCD | Menu and result: each 32,512 pixels equals its real G0 backing |
| Exit and save | Source handles closed before USB; safe eject, F6 return, scope cleanup, restored original HID and successful ordinary original OFF/save |

The stream SHA-256 is
`2c45bf5a6ae1a9d588521df763ae15c97861a1bc924d65aae9631bc96f02a7c0`.
The active container was captured as its logical FAT tree, avoiding recursive
capture of the archive itself. One original name remained an unresolved LFN
observation and used its recorded alias; the original raw bytes were retained.
The host did not normalize that observation into a stronger identity claim.

活动容器按逻辑 FAT 树备份，避免把归档自身递归收入内容。存在一项未解决的 LFN 观察，
通过记录的别名读取，并保留原始目录字节；主机没有把别名升级为更强的名称身份保证。
设备完成、主机复制及读回、资源关闭和普通 OFF 分别核验，不能互相替代。

The separate [original saved-data cases](original-data-3.1.md) track newly
created typed sentinels. Their individual results do not change this archive
receipt's authority. 新建类型哨兵见[原厂保存数据案例](original-data-3.1.md)，
各项结果不会更改本归档回执的权限。

## Later update and observed identity case / 后续更新及实际身份观察

`archive-v2-export-run5` also passes a complete independent audit after the
[ordinary scalar-Z update and fresh cold readback](original-data-3.1.md). It uses
the same helper with Runtime `0x30103`, SHA-256
`bb489afd6ba58772efb465d22ecf0c20de5016b39cc33cf8310df8e62a8b92fd`.
All 14 commands and 2,296 calls complete, including original HID and normal OFF.
Its 489-frame native stream contains 848,817 bytes, with 89 content files and
one excluded active container. All 1,743 actual DMA staging operations avoid
their independently reconstructed live ranges. This allocation layout needs
no alternate span; the earlier run2 remains the separate positive overlap-fix
regression.

`archive-v2-export-run5` 在[普通 Z 变量更新及再次冷读](original-data-3.1.md)后，也完成
整轮独立审计。它使用同一 helper 和上述精确 `0x30103` Runtime；14 条命令、2,296 次
调用全部完成，包括原厂 HID 和正常 OFF。原生流含 489 帧、848,817 字节，归档 89 个
内容文件并单独排除一个活动容器。1,743 次实际 DMA 暂存均避开独立重建的活动范围。
该分配布局不需要替代页；此前 run2 仍单独承担实际重叠修复正例。

Additional read-only breakpoints observe the original directory-copy and file
descriptor boundaries, without invoking a new original function. Independent
RSP reconstruction verifies **24,868 memory captures** and **6,584 register/thread
snapshots**. In this exact current directory, slots **0 through 241** are observed
continuously, slot 241 has a zero first byte, and all **90 active SFN slots** match
the emitted identities. All **1,557 raw reads** execute the fixed-directory
32-byte copy branch. All **89 opened content handles** retain directory-origin
fields matching their recorded SFN location. The cluster-read branch is not
covered by this run.

额外只读断点观察原厂目录复制及文件描述符边界，没有调用新的原厂函数。独立 RSP
重建核对 **24,868 项内存采集**及 **6,584 组寄存器／线程快照**。在本次精确当前目录中，
连续观察到 **0 至 241 槽**，第 241 槽首字节为零，全部 **90 个活动 SFN 槽**与输出身份
一致；**1,557 次原始槽读取**均走固定目录的 32 字节复制分支。**89 个实际内容句柄**
保留的目录来源字段与所记录 SFN 位置对应。本次没有覆盖 cluster-read 分支。

| Independent evidence / 独立证据 | SHA-256 |
|---|---|
| Complete post-update archive audit | `7b1ba515866f80746af24cb78192fd447197a2100f060bf8ec676df0c97fa39f` |
| Additional identity observation audit | `514c46ac591b3ba29efdc16e3883a25ecc99510b0d7d35466a173ac15b0bd1ce` |
| Native stream | `e8f8dfb209a737297c971f34af7e5e8177e626596f7eb3d8d27335cc4720c50e` |

These are observations of one serialized directory in one complete model run.
They do not change the v2 receipt's guarantee flags, supply a durable
device-enforced identity protocol, prove an atomic whole-device snapshot, or
authorize conversion or deletion. The earlier failed run3 and observer-failed
run4 remain failed; run5 starts afresh from the independently accepted post-update
cold checkpoint. Raw logs and original data remain private.

这些证据只覆盖一次完整模型运行中的一个串行访问目录。它们不更改 v2 回执的保证标志，
不构成设备持久强制执行的身份协议、整机原子快照或转换／删除授权。此前退出失败的 run3
和观察器失败的 run4 仍为失败；run5 从已独立通过的更新后冷启动 checkpoint 重新开始。
原始日志和原厂数据保持私有。

## Earlier scope and retained failure / 早期范围与保留的失败

The first `archive-v2-export-run` completed device export but failed at the host
DMA overlap guard during MSC INQUIRY. It remains **FAILED**, with full journals
and its failed NAND retained privately; it did not complete ordinary OFF. The
host fix preserves every live exclusion range and the original deadlines, and
selects another contiguous span only inside the existing physical staging
window. It refuses without writes when no span fits. The successful run started
fresh from the original healthy staged seed.

首次运行设备导出成功，但主机在 MSC INQUIRY 遇到 DMA 重叠保护，仍记为 **FAILED**；
完整日志及失败 NAND 私下保留，该次没有正常 OFF。修复保留全部排除范围和原期限，
仅在原有临时区内另选连续页，无合适空间则不写入。通过运行重新使用原健康暂存种子。

All v2 receipts retain `conversion_authorized: false`,
`raw_directory_end_proven: false` and
`opened_handle_to_raw_slot_proven: false`. The source directory is the original
current directory enumerated by `*.*`; its FindNext terminal sentinel is not a
separate raw-directory completeness proof. Matching actual open arguments,
content and raw observations does not establish an original handle-to-slot
lookup contract. The earlier run2 alone does not claim newly typed
Home/List/Matrix/Note/Program retention or post-update semantic reconstruction.
The linked scalar case and later observation have their separate bounds; other types need
normal-input, save, cold-readback and update cases. The diagnostic finalizer
still has no linked transaction/apply path.

回执继续保持“不授权转换”“未证明原始目录完整终止”“未证明句柄到原始槽绑定”。
`*.*` 当前目录与 FindNext 终止码不等于完整物理目录证明；参数、内容、原始槽相符也不
替代原厂句柄身份接口。早期 run2 本身不宣称新建 Home／列表／矩阵／Note／Program 哨兵在
冷启动或升级后语义保持；所链接实数案例和后续观察各有精确边界，其他类型仍需单独正常
输入、保存及读回。诊断 finalizer 仍无已链接
事务／apply 路径。

Use the [archive procedure](../../migration/ARCHIVE_USER.md) and
[backup/recovery guide](../user/backup-recovery.md) within these limits. The
normal package still selects its existing v1 helper; this v2 result belongs to
the explicit `build-helper --mode archive-v2` artifact, not a silent package
upgrade. See the [v2 protocol](../development/original-archive-v2.md) and
[actual LCD frames](../media/3.1-archive/README.md).

正常发行打包仍选择既有 v1 helper；本次 v2 通过属于显式 `build-helper --mode archive-v2`
构建，不能默认为所有维护包已替换版本。可执行步骤见[归档指南](../../migration/ARCHIVE_USER.md)
及[备份恢复指南](../zh-CN/backup-recovery.md)。

## Display restoration ordering — source and host tests

The resident archive helpers now leave their borrowed display with the caller
when they return. The resident closes the archive and USB quiet lease, retires
the service scope, unloads the helper, then restores the original display.
Previously the helper requested that redraw before archive cleanup. The v1
helper retains its direct redraw for the supported standalone mode without a
resident archive transport; v2 requires that transport before acquiring a
display. Host fixtures cover cancellation, normal export, failed capture and
busy cleanup ownership without executing original firmware or a USB controller.

This corrects the demonstrated premature redraw order. It does not identify the
first cause of the separately retained L9 quiet-exit abort, whose saved trace
contains a terminal nested handler fault but no first-exception register set.
The changed helpers have no new original-OS or physical-device USB acceptance.

归档工具返回时保留借用画面的所有权，由驻留调用者依次关闭归档和 USB 静默租约、
清理服务作用域、卸载工具，最后恢复原厂画面。此前工具会在归档清理前请求重绘。
v1 没有驻留归档传输上下文的独立调用方式仍自行重绘；v2 在借用画面前必须具有该上下文。
主机测试覆盖取消、正常导出、采集失败与忙碌清理时的所有权保持，不执行原厂固件或 USB 控制器。
此修正只证明恢复顺序问题已处理，未确定既有 L9 静默退出异常的首次成因，
也不构成修改后工具的原厂系统或实体 USB 验收。
