# Optional SDK math and graphics: actual original-OS LCD

![Actual fraction, root, matrix selection and editable source reuse](overview.png)

This small, independent **MIT SDK example** ran in the **Rev19148 original OS
under the maintained ARM model**. It demonstrates reusable Unicode, batch
graphics, two-dimensional layout, field editing and exact subexpression reuse.
It contains no evaluation engine and is separate from the GPL Eigenmath
companion. These screenshots do not establish that the larger CAS runs.

The states were recorded on **2026-12-07 UTC**, or **2026-12-08 UTC+08:00**.
They are model screenshots, not photographs of a physical calculator.

![Thirteen actual SDK editor and document states, held for 2.5 seconds each](sdk-math.gif)

The GIF preserves the thirteen recorded states in operation order, each held
for **2.5 seconds**. This is a slideshow of selected observations, not continuous
capture, elapsed execution time or a frame-rate measurement. The source PNGs
remain unchanged in [`source/`](source/).

| States | Actual operation |
| --- | --- |
| 1–4 | Fraction, power, root and 2×2 matrix templates |
| 5–7 | Insert `1` into the first matrix field, move down, then edit the lower field |
| 8–10 | Select the whole document, its first row, then the exact `1/2` source span |
| 11–13 | Reuse `1/2` in an editable field, insert `1` to obtain `1/21`, then delete it |

The matrix document displays fraction, power and root notation together. Its
selection underline changes from the whole matrix to its first row and then
the fraction; the other mathematical pixels remain unchanged. Reuse copies
the original source span into an editable leaf. It does not evaluate or
automatically convert that leaf back into a structured fraction. The top-right
template label retains the last selected template during this reuse step.

The `Unicode: A中π` line uses the original small font. All twelve input glyphs
were present, with no question-mark substitutions. An independent decoder of
the pinned original image matched all 4,096 pixels in this text region for
every frame. The optional batch service submitted a Mono1 canvas and a separate
Gray8 rectangle; all 512 rectangle pixels per frame matched the documented
positional 3/3/2-bit backing format.

**Gray8 describes an input format, not 256 physical LCD levels.** The pinned
panel model uses four gray values, with reserved 3-bit codes rendered white.
Every one of the 256 packed-byte combinations and all 256 palette inputs was
checked against the pinned model C implementation. The gradient therefore
includes the model's positional quantization and reserved-code behavior.
Physical LCD gray-level precision is outside this run.

## Exact acceptance scope

| Item | Independently checked result |
| --- | --- |
| Application | `optional-sdk-0.2.0.axf`, app ID `0x41584C42`, 31,504 file bytes |
| AXF SHA-256 | `2d5e89cfb9491f392afa798bc60eb4b3c5cdd19b6d6abc4aaf307ab0f8ba16d0` |
| Runtime SHA-256 | `bb489afd6ba58772efb465d22ecf0c20de5016b39cc33cf8310df8e62a8b92fd` |
| Complete run | 67 commands and 715 observed calls; independent audit PASS |
| Actual load | 30,440 relocated image bytes and 8,336 initially zero BSS bytes |
| Application budget | 8,192 declared stack bytes; 46,999-byte loader request including alignment; zero application working-heap allocations |
| Page recovery | Pool 0 unlocked pages: 23 before application, 11 while active, 23 after return |
| Display | 13 distinct application ID5 requests, each followed by `key_wait(100)` |
| Actual LCD | 32,512 logical pixels and all 130,048 scaled screenshot pixels checked per frame; zero differences from G0 |
| Exit | F6 returned status zero, cleared the complete invocation scope and unloaded the image |
| Storage and original UI | Ordinary USB staging and independent USB readback passed; retained files/settings unchanged; original HID restored; normal OFF/save completed |

The budget is for this application. Runtime and original-OS residency are
additional, and the declared stack is not a measured physical peak. The app
performed no application file operations. No guest memory or register writes
occurred after observation began. ID5 returning success is not treated as a
hardware completion fence: LCD comparison took place after original processing.

This evidence belongs to the exact AXF, Runtime and model recorded in
[`sources.json`](sources.json). It does not transfer automatically to another
build. Physical-device execution, the ON alternate exit in the original OS,
cold-start persistence, global original-data retention/uninstall, and execution
of the larger CAS remain outside this acceptance.

## Reproduce the presentation

```sh
poetry run python tools/render_sdk_media.py --out build/media-3.1-sdk
```

The renderer reuses the existing model gallery path. It checks original PNG
hashes and their audit summaries, crops `(32,156)-(544,410)`, and verifies exact
nearest-neighbor 2× scaling of the 256×127 drawable LCD. Overview captions lie
outside the LCD. It never smooths, stretches or redraws the application pixels.
The separate original-OS indicator band is outside this crop.

The GIF is reopened and checked for frame count, 2,500 ms holds and exact RGB
equality, without color quantization or dithering. [`render.json`](render.json)
records renderer and output hashes. This reproduces the presentation; it does
not rerun the private original-OS audit. Firmware, font data, NAND, user data
and raw execution traces are not distributed here.

Build and controls: [optional SDK example](../../../sdk/examples/optional-libraries/README.md).
Reusable components: [optional SDK libraries](../../../sdk/optional-libraries.md).

## 中文

这是一个独立、可复用的 **MIT SDK 数学与图形示例**，已在维护中的 ARM 模型里实际运行
**Rev19148 原厂操作系统**。它展示 Unicode、批量图形、二维排版、字段编辑和子表达式
原文复用，不含求值引擎，与 GPL Eigenmath companion 分开。这里的成功不表示大型 CAS
已经运行。画面采集于 UTC 2026-12-07、中国时间 **2026-12-08**，不是实体机照片。

GIF 按操作先后展示十三个真实状态：分数、乘方、根式、矩阵；矩阵首格与下方字段编辑；
文档整矩阵、首行和 `1/2` 的选择；以及原文复用后的 `1/2 → 1/21 → 1/2`。每幅固定停留
**2.5 秒**，它是操作状态幻灯片，不是连续录像，不能用于推断真实耗时或帧率。

矩阵文档同时含分数、乘方和根式。选择下划线从整矩阵缩小到首行，再缩小到分数，其余
数学图形像素保持不变。复用将选定原文复制到可编辑的文本字段，不进行求值，也不自动把
文本字段重新解析为二维分数；复用时右上角仍保留上一次模板名称。

`Unicode: A中π` 使用原厂小字体，十二个字符均有字形，没有问号替代。独立解析固定原厂
映像字形后，每帧文字区域的 4,096 个像素均相同。批量图形服务提交 Mono1 画布及独立
Gray8 区域，每帧 512 个灰度区域像素均匹配位置相关的 3/3/2 位底层格式。
**Gray8 是输入格式，不表示实体 LCD 有 256 级灰度。** 固定面板模型使用四个灰度值，
3 位保留码显示为白色。全部 256 种打包字节组合和 256 个调色输入均与固定模型 C 实现
逐项核对，灰度条保留了该量化和保留码效果；实体灰阶精度未在本次验证。

完整会话为 **67 条命令、715 次观察调用，独立审计 PASS**。精确 AXF 实际加载并核对
30,440 字节重定位映像、8,336 字节初始零 BSS；声明栈为 8,192 字节，含对齐余量的
普通分配请求为 **46,999 字节**，应用工作堆分配为零。Pool 0 未锁页数由启动前 23 页
降至运行时 11 页，退出后恢复至 23 页。Runtime 和原厂系统驻留不包含在此应用预算内，
声明栈也不是实测物理峰值。

十三个独立 ID5 显示请求后均进入 `key_wait(100)`；每帧 32,512 个逻辑像素与截图中
130,048 个放大像素均与实际 G0 零差异。F6 正常返回零状态、清空完整作用域并卸载映像，
普通 USB 加入文件与第二次独立读回均通过，保留文件及设置未改变，原厂 HID 恢复，正常
OFF 保存路径完成。应用没有文件操作，观察开始后没有写入客体内存或寄存器；并未把
ID5 返回值当作硬件显示完成栅栏。

本目录只含精确身份、精简审计摘要、未修改的选用 PNG 及展示图，不含原厂固件、字库
数据、NAND、用户数据或原始轨迹。上述重建命令只重建媒体：最近邻整数放大，标题在 LCD
之外，GIF 重开后逐像素核对。实体机运行、原厂系统中的 ON 退出、冷启动保持、全部
原厂用户数据保持／完整卸载及大型 CAS 执行，仍不在本次验收范围内。
