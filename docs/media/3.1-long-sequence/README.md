# Original-OS long-sequence media / 原厂 OS 长序列画面

These are unchanged LCD screenshots from `long-sequence-run3`, which completed
104 ordinary application returns, 52 Standard C workloads and three USB
readbacks on the exact `bb489… / 0x00030103` Runtime. The
[acceptance note](../../acceptance/long-sequence-3.1.md) explains the audits,
retained failures and remaining gates.

这里保留原厂 OS 模型长序列中的真实画面：104 次应用返回、52 次 Standard C
工作负载、三批 USB 读回。图片对应精确的 `bb489… / 0x00030103` Runtime，
不能代替更新版本或实机验收；大型 Eigenmath CAS 没有在此序列中运行。

![Selected real application screens](overview.png)

![Seven sampled states; fixed holds, not real-time playback](sequence.gif)

The GIF presents seven selected states with **fixed 2,500 ms holds**. It is not
real-time playback and conveys no frame-rate or performance measurement. The
LCD crop preserves its 256:127 aspect ratio at exactly 2× nearest-neighbor
scale. GIF pixels were reopened and compared exactly with the source crops;
there is no interpolation, dithering, recoloring or replacement text inside
the LCD. Overview captions sit outside the LCD areas.

GIF 仅选择七个操作状态，各固定停留 **2.5 秒**，不是实时录像，也不表示刷新率或
性能。LCD 按原比例最近邻放大两倍；重新读取 GIF 后，逐像素确认与原截图裁剪一致。
画面内没有插值、抖动、改色或替换文字，总览标题位于 LCD 区域之外。

| State / 状态 | Command / 命令 | Evidence / 证据 |
| --- | ---: | --- |
| Hello | 14 | First application launch / 第一次应用启动 |
| GraphPad | 26 | Saved edit / 已保存笔迹 |
| Tally | 38 | Private/public count 1 saved / 私有与公共计数 1 已保存 |
| Standard C | 47 | Private/public counter 13 / 私有与公共计数 13 |
| Standard C | 455 | Counter 32, before the first USB readback / 第一次 USB 读回前计数 32 |
| Standard C | 908 | Counter 52, before the second USB readback / 第二次 USB 读回前计数 52 |
| Standard C | 1181 | Counter 64, before the final USB readback / 最终 USB 读回前计数 64 |

All seven AXF screenshots are among the 182 temporally bound G0/LCD frames.
Every logical pixel and all four of its scaled RGB pixels matched. The pinned
model displays four decoded gray values; Gray8 software values are not a claim
of 256 physical LCD gray levels.

这七个 AXF 画面均属于按时间边界绑定的 182 次 G0/LCD 核验。每个逻辑像素的全部
四个放大 RGB 像素一致。模型解码为四种灰度值；软件 Gray8 不等于实机有 256 级灰度。

![Shell after the final USB readback](shell-after-usb.png)

This additional screenshot is the ordinary Shell after the third USB readback
(command 1189). Its original command-journal identity and selection are checked.
It is classified separately: no extra G0 comparison was performed for this
Shell frame. Its presentation crop preserves the original pixels exactly.

这一额外截图来自第三批 USB 读回后的普通 Shell（命令 1189），原命令记录中的
图片身份与选择状态已核对。它单独标注，未把这张 Shell 图计入 182 次 G0/LCD
比较；展示图仅按原像素裁剪。

The [source manifest](sources.json) records the exact inputs, audit hashes and
selected screenshot hashes. [render.json](render.json) records the presentation
outputs. The eight full screenshots in [source/](source/) are unchanged.
Firmware, NAND, raw traces and original font bytes are not included.

[源清单](sources.json)记录精确输入、审计收据及截图哈希；[渲染收据](render.json)
记录展示产物。`source/` 的八张完整截图保持原样，不包含固件、NAND、原始跟踪或
原厂字库字节。

Reproduce the presentation from the repository root / 从仓库根目录复现：

```sh
python tools/render_long_sequence_media.py --out /tmp/aspex-long-sequence-media
```

The output directory must be new. This reads the bundled real screenshots;
it does not execute the model or synthesize an application screen.

输出目录须为新目录。该命令读取已经保存的真实截图，不运行模型，也不合成应用画面。
