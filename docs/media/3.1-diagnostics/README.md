# Diagnostics and explicit paging: actual model LCD states

These selected states come from three independently audited **Rev19148 original
OS runs in the maintained EmuGII ARM model**. They were recorded on 2026-12-07
UTC (2026-12-08 in UTC+08:00), and are not physical-calculator photographs.
Each GIF shows recorded operations in order, with a fixed **2.5-second hold per
state**. It is a slideshow, not continuous capture or a frame-rate measurement.

## System Information

![Four actual System Information pages](system-information.gif)

The four pages show API/firmware, separate Aspex and original-storage capacities,
advertised capabilities, and hardware information availability. CPU frequency,
RTC date/time and battery remain explicitly unavailable. Physical gray-level
precision is unverified. The capability page's `TIME / KEY` entry refers to the
existing tick/key API; it does not provide a wall clock or a calibrated time unit.

## Bounded Benchmark

![Eight actual bounded workload results](benchmark.gif)

The eight results are integer arithmetic, software floating point, memory copy,
allocation/free, pixels, optional batch drawing, ASCII text and optional font
drawing. Raw timer deltas are **not milliseconds, MHz or FPS**. A zero delta
means the two observed raw readings were equal; it does not mean instantaneous
execution. Polling remains part of the workload. These screenshots are evidence
of the tested operations and displayed values, not a speed comparison.

## Memory Benchmark

![Actual 256 KiB and 1 MiB paged workloads and allocation trials](memory.gif)

The five states show the 256 KiB result/details, the 1 MiB result/details, and
bounded ordinary allocation trials. Both workloads use an 8 KiB cache. The
**1 MiB logical workload uses a 9,408-byte library allocation, including 8,192
cache bytes**; Runtime, AXF, stack, file-layer and original-OS allocations are
additional. This is explicit temporary storage accessed through library calls.
It does not make a 1 MiB ordinary pointer, expand `malloc`/`new`, or measure total
physical peak RAM. The allocation trial's largest successful tested request and
first failure are not an exact heap limit. Both workload detail pages report
zero workload and cleanup errors in this run.

## Standard C

![Actual Standard C results at private and public counters 13 and 14](standard-c.gif)

Two successive runs show C-library checks, private/public file counters **13
and 14**, OOM recovery, a resource file and the 1 MiB resource check. Independent
USB file readback matched the counters. This short session is separate from the
long 104-launch / 52-Standard-C acceptance sequence; it does not complete that
sequence or establish cold-start persistence by itself.

## Provenance and reproduction

| Private run identifier | Selected states | Full run | Runtime SHA-256 prefix |
|---|---:|---|---|
| `diagnostics-run4` | 4 information + 8 benchmark | 83 commands, 2,070 observed calls | `ce73c3371358272c` |
| `memory-run3` | 5 memory | 40 commands, 664 observed calls | `ce73c3371358272c` |
| `standard-c-run` | 2 Standard C | 27 commands, 1,176 observed calls | `9e378979d3a4ca69` |

Every selected frame matches a PASS audit entry with all **32,512 drawable LCD
pixels** compared against the actual G0 backing and zero differences. Each run
checked exact loaded/relocated AXF identity, invocation cleanup, return through
the original UI and successful ordinary OFF/save. No guest memory/register
writes occurred after observation began. A display request is not claimed to
be a hardware completion fence. These are specific development artifacts;
results do not automatically transfer to another Runtime or AXF build.

[`sources.json`](sources.json) retains full source PNG and independent-audit
hashes, exact application and Runtime identities, selected LCD checks and
timestamps with offsets. The selected original front-panel PNGs remain
unchanged in [`source/`](source/). Firmware, NAND, user data and raw execution
logs are excluded. Cold-start persistence, all original user-object retention,
complete uninstall, large CAS execution and physical Rev17818 deployment remain
outside these three runs. Failed or interrupted diagnostic attempts are not
used here.

Rebuild from the repository's locked Python environment into a new directory:

```sh
poetry run python tools/render_model_gallery.py --out build/media-3.1-diagnostics
```

The script checks the source hashes and stored LCD check summaries, crops
`(32,156)-(544,410)`, and verifies exact nearest-neighbor **2× scaling of
256×127 pixels**. It does not redraw, stretch, smooth or overlay the LCD. The
original OS's separate indicator band lies outside this drawable area. It
reopens every GIF and checks frame count, hold duration and exact RGB equality;
no GIF color quantization or dithering is used. Static PNGs preserve the first
state of each sequence. [`render.json`](render.json) records the source manifest,
renderer and output hashes. This reproduces the presentation, not the private
original-OS execution audit.

Controls and interpretation: [diagnostics guide](../../user/diagnostics.md),
[explicit paged-storage SDK](../../../sdk/paged-memory.md).
The earlier [Shell / Hello World / GraphPad / Tally media](../3.1/README.md)
retains its own run and date.

## 中文

本页展示三次已独立验收通过的 **Rev19148 原厂操作系统 ARM 模型**运行中的实际 LCD
状态。采集日期为 UTC 2026-12-07，中国时间为 **2026-12-08**；不是实体机照片。每幅
GIF 按本组操作先后顺序展示真实画面，每幅固定停留 2.5 秒，不是连续录像，也不能作为
加载速度、真实耗时或帧率证据。较早的 Shell 演示保留自己的日期和来源。

System Information 展示 API、固件、Aspex 与原厂存储的独立容量、能力和硬件信息边界。
CPU 频率、RTC 日期／时间、电量仍显示不可用，实体 LCD 灰阶精度未验证。`TIME / KEY`
表示已有的计数／按键接口，不等于提供了日历时钟或已校准的计时单位。

Benchmark 的八幅结果依次为整数、软件浮点、内存复制、分配／释放、像素、可选批量
绘图、ASCII 文字和可选原厂字体。**原始计数差不是毫秒、MHz 或 FPS**；差值为零只表示
起止读数相等，不能解释为零耗时。按键轮询也包含在工作负载中。

Memory Benchmark 展示 256 KiB 与 1 MiB 显式分页的结果和详细计数，以及有界分配尝试。
两个分页案例都使用 8 KiB 缓存。1 MiB 是逻辑工作区大小，库自身一次分配 **9,408 字节**，
其中缓存 8,192 字节；Runtime、AXF、栈、文件层和原厂系统另有开销。它不是总进程物理
峰值，也不把普通 `malloc`／`new` 变成透明分页。分配尝试只报告本轮最大成功请求和
首次失败请求，不代表精确可用内存上限。本次两个分页案例的工作负载和清理错误均为零。

Standard C 两幅结果显示私有与公共计数 **13、14**，以及 C 库、OOM 恢复、资源文件和
1 MiB 资源检查通过；独立 USB 文件读回与计数一致。它是短会话，不能替代 104 次启动／
52 次 Standard C 的长序列，也不能单凭这些画面证明冷启动后数据保持。

每幅选用画面均有原始 PNG 哈希及全部 32,512 个像素与真实 G0 零差异的独立记录；
各运行均核对实际 AXF、调用清理、返回原厂界面和正常 OFF 保存。不同 Runtime 身份
分别记录，未把这些结果外推到后续所有源码版本。观察开始后没有写入客体内存或寄存器。
这里不包含未完成／中断的诊断尝试，也不宣称全部原厂对象保持、完整卸载、大型 CAS
或 Rev17818 实体机部署已经通过。

`sources.json` 提供精简来源，完整选用 PNG 保持不变；固件、NAND、用户数据及原始日志
不进入本目录。上述命令只重建媒体：256×127 的 LCD 保持最近邻整数放大，未重画、插值
或叠字。GIF 会重开并核对所有 RGB 像素、画面数量和停留时间。操作说明见
[中文诊断指南](../../zh-CN/diagnostics.md)。
