# C++17: cold file preview and two ordinary launches

![Three actual original-OS observations](overview.png)

These are three real screenshots from the **Rev19148 original-OS model**, using
Runtime **`0x30106 / c0e42652…`** and the optimized **9-page `1ef5c0cb…` C++ AXF**.
The independent audits passed the ordinary USB update/OFF phase and the fresh
process with two consecutive launches, final USB readback, original HID and OFF.
The [acceptance record](../../acceptance/cpp-30106.md) gives exact identities,
ownership order, memory counters and limits.

![Three observations, each held for 2.5 seconds](cpp-sequence.gif)

The first state previews a pre-existing retained 17-byte file before any AXF or
MSC in the new process. The next two show separate successful C++ executions.
Their application pixels happen to be identical; different call IDs, ID5
requests and command-bound raw reads prove two observations. Captions are outside
the LCD and distinguish the two launches without modifying application pixels.

Each selected frame passed all **130,048 scaled RGB-pixel** comparisons with G0.
The GIF holds each observation for **2.5 seconds**. It is a selected-state
slideshow, not real execution timing or a frame-rate measurement. The source
PNGs in [`source/`](source/) are unchanged, and the individual LCD crops are
[`01-lcd.png`](01-lcd.png), [`02-lcd.png`](02-lcd.png) and [`03-lcd.png`](03-lcd.png).

The **17-page pressure/reset test remains FAIL**. This smaller app's success
does not establish its repair, large CAS execution, physical-device acceptance
or acceptance of later Thumb Runtime candidates. The file was rewritten with
identical contents and checked through final USB; persistence of a new write
after a further restart was not tested.

The update phase retains one explicit terminal USB condition: a successful
eject was followed by a zero-byte, 20-second timeout of the last read-only
REQUEST SENSE, then verified original HID descriptors and Linux block-device
removal. All completed READ/WRITE commands, input-file readback, subsequent HID
and OFF passed. The cold execution phase did not have this terminal timeout.

## Reproduce the presentation

```sh
poetry run python tools/render_cpp_media.py --out build/media-3.1-cpp
```

The renderer verifies PNG hashes and the command-bound audit summaries in
[`sources.json`](sources.json), crops `(32,156)-(544,410)` and preserves the
256×127 drawable LCD at exact nearest-neighbor 2× scale. The separate original
indicator band is outside this crop. The GIF is reopened to verify three frames,
2,500 ms holds and every RGB pixel. No dithering, smoothing or stretching is used.
[`render.json`](render.json) records renderer and output hashes.

This command reproduces the presentation, not the private original-OS audit.
The directory contains no firmware, font bytes, NAND or raw trace records.
The panel model's four gray values are preserved; these images make no claim
of 256 physical LCD gray levels.

## 中文

三幅图片来自实际运行 **Rev19148 原厂 OS 的模型**，对应精确 `0x30106 / c0e42652…`
Runtime 和 `1ef5c0cb…`、9 页 C++ 示例。先在新进程中预览此前保留的 17 字节文件，再
连续运行两次 C++。两次应用画面相同，但调用、ID5 和原始读取区间各自独立；LCD 外的
标题标明运行次数，应用像素保持原样。

全部三帧各 130,048 个放大像素均与 G0 相同。GIF 每幅固定停留 **2.5 秒**，是选择状态
的幻灯片，不表示真实耗时或帧率。上述命令只重建展示图，不重新执行私有模型审计；
最近邻整数放大、重开 GIF 逐像素核对，原始 PNG 保留在 `source/`。

两阶段更新、两次资源释放、最终 17 字节文件读回、原厂 HID 与正常 OFF 均已审计。
更新阶段明确保留一次成功 eject 后的只读 REQUEST SENSE 零字节超时及随后原厂 HID
恢复证据，未称整条 USB 轨迹无错误；冷执行阶段没有该超时。文件内容重复写入相同字节，
未追加重启来区分新写入代次。

**17 页压力/重置测试仍失败**。这里不表示其已修复，也不覆盖后续 Thumb Runtime、实机
或大型 CAS 执行。详细边界与原厂分配计数见[验收记录](../../acceptance/cpp-30106.md)。
目录不含原厂固件、字库字节、NAND 或原始轨迹。
