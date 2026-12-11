# Performance observations and acceptance scope

This page retains the earlier Benchmark and drawing measurements. For later
actual matrix-policy timings and Core33 CAS behavior, use
[CAS product evidence](cas-product-evidence.md). The current maximum-input
SDK measurement is in [the large-application run](sdk-original-model-3.1.md).
The historical Core-size target below is not the current fifteen-page target.

本页保留较早的 Benchmark 与绘图测量。较新的实际矩阵策略耗时和 Core33 CAS 行为见
[CAS 记录](cas-product-evidence.md)，最大数据量 SDK 实测见
[大型应用记录](sdk-original-model-3.1.md)。下文的历史 Core 体积目标不是当前的 15 页目标。

The available measurements answer two separate questions: what one bounded
Benchmark invocation displayed while running under the original OS model, and
how many ARM instructions the optional software renderer executes for one fill.
They are not a physical-calculator speed comparison. A smaller new Core also
needs its own original-OS run; a build-size result cannot inherit these records.

## Closed Benchmark run

`benchmark-graphics-30113-run` completed 79 commands on the Rev19148 original OS
model. The saved record includes two successful ordinary USB file readbacks and
normal OFF/save. An independent read-only review checked all eight result
structures against the saved raw memory reads, preserved application registers,
and compared each result's captured LCD with the G0 buffer from the same stopped
boundary. All 32,512 logical LCD pixels per result matched: 1,040,384 displayed
RGB pixels across the eight 2× captures, with zero differences. All eight result
pages and the timer-detail page were also visually reviewed: labels, complete
numbers and softkeys are legible, with no clipping or striped gray fills.

These are **single observations**, not averages or a controlled before/after
speed test. The guest hardware counter has a nominal 1 MHz scale, independent of
CPU frequency. Readings include workload key checks and may include effects of
observation/model scheduling. They are not host elapsed time, CPU cycles, FPS or
an externally calibrated physical-device measurement.

| Workload | Completed work | Guest nominal microseconds | Checksum |
| --- | ---: | ---: | ---: |
| Integer math | 16,384 iterations | 94,066 | 4,165,470,357 |
| Decimal math | 4,096 iterations | 115,877 | 1,073,032,785 |
| Memory copy | 524,288 bytes | 105,055 | 65,280 |
| Memory blocks | 256 blocks | 2,059,871 | 8,448 |
| Pixels | 8,192 pixels | 46,247 | 0 |
| Image draw | 8,192 pixels | 33,824 | 0 |
| Simple text | 256 characters | 25,321 | 0 |
| System text | 256 characters | 54,538 | 1,536 |

A zero checksum in a drawing workload is the returned field value, not a pixel
hash or an indication of no work. The separate LCD comparison checks the result
screen; it does not turn the checksum into an image oracle.

The unchanged source screenshots for the [integer result](../media/3.1-benchmark-counter/integer-result.png)
and [timer details](../media/3.1-benchmark-counter/timer-details.png) retain the
original front panel. Their timing is not an animation or a response-time
measurement. The [machine-readable summary](performance-evidence-3.1.json)
contains all eight values, image/check hashes and exact application identities.
It excludes firmware, NAND, user data and raw execution logs.

| Artifact | SHA-256 |
| --- | --- |
| Runtime used by this run | `576fbd6e6b38bc049ebfd000bad591ef0b88013c50187c75d393cc7fcba6e8a0` |
| Benchmark AXF | `8ffffd7af9227cd721a26d10ca646aa251e78bf9083f344f1d2489f153854b19` |
| Benchmark ELF | `11fd3289a1c85821ee701b3d14bf8aee958a766b2c7391712eb1feb871530e75` |
| Benchmark source file | `7add7bf59d5651538f2480863137569ed1c60b2c5af84a331c3125e03ee3abfe` |

The [older diagnostics gallery](../media/3.1-diagnostics/README.md) belongs to
different binaries using firmware-unit ticks. Its four-page information display
and tick values remain historical evidence, not screenshots of the current
five-page information application or this nominal-microsecond build.

## Drawing optimization: a separate instruction measurement

The [packed-fill review](packed-fill-performance.md) compares the actual ARM
instructions of the old and optimized `axg_fill` at the same call boundary.
For a full 256 × 127 Mono1 fill, execution changed from **978,339 to 10,943
instructions**. Gray2 changed from **1,205,918 to 12,723**; Gray4 from
**1,270,937 to 16,275**. Gray8, which already used whole bytes, changed only from
**23,685 to 23,339**. Complete image/padding hashes were identical in each pair,
and the unchanged full companion UI contract then completed within its existing
300-million-instruction budget.

The optimization skips per-pixel work inside complete packed bytes. It has no
allocation or resident Runtime cost. Those function-level instruction counts
do not predict a whole-application speedup or display latency. They also do not
establish that the old monolithic CAS fits the original OS, or transfer earlier
Packed Graphics LCD acceptance to a newly linked application. The linked review
records clipped/inset cases, guards, source-level checks and reproduction commands.

## Historical Core and application candidates

The **23-page Core target was pending original-OS acceptance** in this earlier
evidence set. At 4 KiB per page, that component's page budget was 94,208 bytes. A build
fitting that budget does not measure total free RAM, minimum process footprint,
peak application memory, fragmentation or response time. Shell, application
images, stacks, file state and original-OS resources still contribute to the
live allocation graph.

Acceptance must bind the final Core, Shell, application and overlay/resource
hashes together. It must observe actual application entry/return, Shell unloading
and reloading, allocation failure recovery, resource cleanup and normal OFF on
that combination. CAS results additionally need actual input/result/navigation
frames, including long-number paging and object import; host or ARM fixtures
alone do not establish their original-OS visual behavior. Later candidates must
retain their own measured evidence instead of reusing the 30113 table above.

User controls: [diagnostics](../user/diagnostics.md). Developer counter contract:
[read-only hardware](../../services/HARDWARE.md). Drawing contract:
[optional SDK libraries](../../sdk/optional-libraries.md).

## 中文

现有证据分别回答两个问题：有界 Benchmark 在原厂系统模型中实际显示了什么，以及
可选软件绘图库的一次填充调用执行多少条 ARM 指令。它们不构成实体计算器速度对比。
新 Core 的体积变化也需要自己的原厂运行记录，不能继承旧构建的验收结果。

`benchmark-graphics-30113-run` 在 Rev19148 原厂系统模型中完成 79 条命令，记录了
两次成功的普通 USB 文件读回和正常 OFF／保存。独立只读复核将 8 个结果结构逐字节
对照保存的原始内存读取，核查应用寄存器保持，并比较同一暂停边界的 G0 与实际 LCD。
每帧 32,512 个逻辑像素都相符；8 张二倍画面共比较 1,040,384 个显示 RGB 像素，差异
为零。另逐张检查 8 个结果页及计时详情：标签、完整数字和软键清晰，没有裁切或灰阶条纹。

上表依次为整数运算、小数运算、内存复制、内存块分配／释放、逐像素绘制、图像绘制、
简单文字和系统字体。每行仅是**一次观测**，不是平均值或受控优化前后对比。计数器
标称频率为 1 MHz，独立于 CPU 频率；结果包含按键检查，也可能包含观察器／模型调度
带来的影响。它不是宿主耗时、CPU 周期数、FPS 或经过外部时间基准校准的实体测量。
绘图项目的零校验值只是返回字段，不是图像哈希，也不表示没有绘制；另外的 LCD 比较
验证的是结果画面，不能将该校验值解释为图像验证器。

[整数结果原图](../media/3.1-benchmark-counter/integer-result.png)和
[计时详情原图](../media/3.1-benchmark-counter/timer-details.png)保留原始前面板，没有
重画或叠字。[精简 JSON](performance-evidence-3.1.json)保存全部数值、画面核查哈希及
完整构建身份，不包含固件、NAND、用户数据或原始执行日志。较早的
[诊断图集](../media/3.1-diagnostics/README.md#中文)对应另外的四页系统信息和原始
计时值构建，保持其历史含义，不能视为当前五页系统信息或本次微秒构建的截图。

[packed fill 测量](packed-fill-performance.md)属于另一组证据：相同的 256 × 127
整屏调用，Mono1 从 978,339 降至 10,943 条 ARM 指令，Gray2 从 1,205,918 降至
12,723，Gray4 从 1,270,937 降至 16,275，原本以整字节存储的 Gray8 则从 23,685
变为 23,339。每对完整图像及行填充哈希相同；完整伴随应用原有的 3 亿指令 UI 门禁
也随后通过。优化在完整打包字节中省去逐像素操作，不增加分配或驻留 Runtime 成本。
这些是函数级指令数，不等于整应用加速比、显示响应时间、原有单体 CAS 可装入原厂
系统，或新链接应用的实际 LCD 已验收。

这份历史证据集中的 **23 页 Core 目标当时仍待原厂系统验收**。按每页 4 KiB，该组件的页预算
为 94,208 字节；构建装入此预算不表示整个进程峰值、剩余 RAM、碎片状态或响应时间
已经改善到某个数值。Shell、应用、栈、文件状态和原厂资源仍有独立占用。下一次验收必须
绑定最终 Core、Shell、应用、覆盖模块及资源哈希，观察应用进出、Shell 卸载／恢复、
分配失败恢复、资源释放与正常 OFF。CAS 还需输入、结果、长数翻页及对象导入的实际
画面；宿主或 ARM 夹具通过不能替代原厂系统视觉验收，也不能把上表外推到新候选。

[中文操作说明](../zh-CN/diagnostics.md) · [硬件计数器契约](../../services/HARDWARE.md)
