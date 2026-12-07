# Original archive v2: actual model evidence / 原厂归档 v2 实际模型证据

The two LCD states below come from the original Rev19148 ARM OS model during
`archive-v2-export-run2`. Its independent audit passed the complete startup,
EXPORT, external USB backup/verification, ordinary return, original HID and OFF
sequence. These are operation-selected model frames, **not a physical calculator
or real-time footage**. The GIF holds each observed state for 2.5 seconds; it does
not measure export duration, throughput or FPS.

下面两张 LCD 状态来自 `archive-v2-export-run2` 中实际运行的原厂 Rev19148 ARM 系统。
独立审计覆盖启动、EXPORT、外部 USB 备份／核验、正常返回、原厂 HID 和普通 OFF。
图片为按操作选取的模型帧，**不是实体机或实时录像**；GIF 每帧固定停留 2.5 秒，
不能作为导出耗时、吞吐或帧率测量。

![Actual archive menu and completed device export](original-archive.gif)

The result screen correctly says that the host must verify the backup. Its
zero device status is only one stage: the run subsequently mounted the real MSC
volume read-only in Linux, copied to a separate host filesystem, verified the
receipt, safely ejected, returned with F6 and completed ordinary original OFF.
The [acceptance record](../../acceptance/archive-v2-3.1.md) separates these checks
and the remaining limits.

结果页明确要求主机核验备份。设备状态 0 只是其中一步：本次随后由 Linux 只读挂载真实
MSC 卷，复制到独立主机文件系统，校验凭据，安全弹出，F6 返回并完成原厂普通 OFF。
[验收记录](../../acceptance/archive-v2-3.1.md)分别列出这些证据及尚未覆盖的边界。

## Reproduce this presentation / 重建展示

The original 576×1152 source PNGs are included under `source/`. Their exact
hashes and 32,512-pixel LCD/G0 checks are in [sources.json](sources.json). The
renderer extracts the 256×127 LCD and preserves its exact nearest-neighbor 2×
pixels and palette. No generated content, text replacement, retouching or
interpolated frames are used.

```sh
poetry run python tools/render_model_gallery.py \
  --source docs/media/3.1-archive/source \
  --manifest docs/media/3.1-archive/sources.json \
  --out build/media-3.1-archive
```

Choose a new output directory. [render.json](render.json) records the source
manifest, renderer and artifact hashes and the decoded-GIF pixel comparison.
This reproduces the presentation; the private model execution additionally
requires the owner's exact firmware, healthy seed and recorded dependencies.
Original files, archive payloads, NAND and full journals are not in this folder.

原始 PNG、哈希及 LCD/G0 逐像素核对记录均随本目录提供；展示保持 256×127 比例，
仅作最近邻整数缩放，不生成或修补画面。上面的命令重建展示，不等同于重跑私有模型。
原厂文件、备份内容、固件、NAND 和完整日志不进入此目录。
