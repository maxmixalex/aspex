# Aspex 3.1: selected original-OS LCD states

![Shell, Hello World, GraphPad and Tally in the original OS model](overview.png)

These are actual LCD pixels from the original **Rev19148 OS running in the
maintained EmuGII ARM model**, captured on 2026-12-07. They are not physical-device
images. Labels are outside the LCD; no application interface or result was drawn
over a screenshot. The captures retain the model's original LCD colors.

![Operation-selected model frames](shell-tour.gif)

[MP4 viewing copy](shell-tour.mp4). The eight frames follow recorded operation
order, each displayed for **2.5 seconds**. This is a slideshow of selected states,
not continuous video, original elapsed timing, a loading-time measurement or FPS
evidence. The final frame is original Home; successful ordinary OFF is recorded
by the separate audit, not depicted as an invented animation.

| Frame | Observed state |
|---|---|
| 028 | Updated resident Shell browsing `/Inbox` |
| 032 | Hello World displayed in its active invocation |
| 034 | Return to the selected Hello World AXF |
| 039 | GraphPad displayed in its active invocation |
| 041 | Return to the selected GraphPad AXF |
| 046 | Tally displayed in its active invocation |
| 048 | Return to the selected Tally AXF |
| 053 | Original Home after leaving Shell |

## Evidence scope

The private `display-run2` independent audit returned PASS. It independently
checked the three exact loaded/relocated AXFs, invocation and cleanup sequence,
all **32,512 drawable pixels** against the real G0 backing for each application,
original HID restoration and ordinary original OFF/save. Each LCD comparison had
zero differing pixels. No guest memory/register writes occurred after observation
began. The display request is not claimed as a hardware completion fence.

This set does **not** establish cold-start data persistence, all user-object
preservation, diagnostic AXF execution, C++ or CAS execution, optional Unicode or
batch rendering, physical-device deployment, or complete uninstall. Tally's
visible zero/new-file state is not evidence of saved counters. These frames show
the tested development candidate, not every subsequent source revision.

[`sources.json`](sources.json) contains the exact full-source screenshot SHA-256
values, independent-audit digest, relevant artifact identities and the three LCD
check results. The eight selected full-panel PNGs are preserved unchanged under
[`source/`](source/). Firmware, NAND, device data and raw execution logs are not
part of this presentation directory.

## Reproduce the presentation

From the repository with its locked Python environment:

```sh
poetry run python tools/render_model_media.py --out build/media-3.1 --video
```

Use a new output directory. Omit `--video` when FFmpeg is unavailable. The script
verifies every source hash, crops `(32,156)-(544,410)`, and verifies that this
512×254 area is exactly a 2× representation of **256×127** drawable pixels. It
uses nearest-neighbor scaling only, with no stretching or interpolation. This
drawable area omits the original OS's separate top indicator band.

The GIF preserves every RGB value, uses no color quantization or dithering, and
is reopened to compare every frame pixel. The MP4 is a compressed H.264 viewing
copy; use PNG/GIF for exact pixels. [`render.json`](render.json) records script,
Pillow and FFmpeg versions, reproducible arguments and output hashes. The current
MP4 is 512×286 including its external caption, 20 seconds, 10 encoded FPS with
repeated still frames; 10 FPS is an encoding choice, not measured LCD speed.

## 中文

本页来自 2026-12-07 同一次已独立核查通过的 Rev19148 **原厂操作系统 ARM 模型**运行，
不是实体机拍摄。Shell、Hello World、GraphPad、Tally 及原厂 Home 均为实际 LCD 像素；
说明文字放在 LCD 之外，未合成应用界面或结果。三个应用分别核对全部 32,512 个可绘制
像素，与实际 G0 一致，随后完成作用域清理、原厂 HID 恢复和普通 OFF 保存。

GIF 按操作顺序展示八个真实状态，每幅固定停留 2.5 秒；它不是连续录像、不保留操作
耗时，也不能作为加载速度或帧率证据。最后一幅是原厂 Home，OFF 的成功来自独立核查，
没有虚构关机画面。未用这组画面证明冷启动数据保持、原厂全部对象、诊断工具、C++、CAS、
Unicode／批量服务、实体机部署或完整卸载。Tally 的零值／新文件提示不表示已保存计数。

来源摘要见 `sources.json`，选用的完整原始 PNG 保持不变；此目录不包含固件、NAND 或
原始执行日志。上面的命令可重建媒体。裁剪区域保持 256×127 的可绘制比例，以最近邻
整数放大；GIF 重开后逐像素核对，MP4 仅作为压缩观看副本。精确像素以 PNG／GIF 为准。
