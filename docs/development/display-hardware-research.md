# LCD format and ownership investigation

The supported graphics path remains the original display service. Logical
Mono1, Gray2, Gray4 and Gray8 surfaces describe application buffers; they do not
advertise that many distinguishable shades on the calculator. The current
model cannot establish a physical panel's higher grayscale modes.

## Controller revisions matter

Two manufacturer documents use the same ST7586S family name:

| Document | Listed part | DDRAM | Stated grayscale |
| --- | --- | --- | --- |
| [Sitronix v1.1a, 2009-11-30](https://focuslcds.com/wp-content/uploads/Drivers/ST7586S.pdf), pp. 1–2 | ST7586S-G | 384 × 160 × 2 bits | Four levels |
| [Sitronix v1.6, 2012-09-24](https://support.newhavendisplay.com/hc/en-us/article_attachments/4414879677207), pp. 1–2 | ST7586S-G4 | 384 × 160 × 4 bits | Sixteen levels |

The later document's revision history dates the addition of sixteen-level mode
to v1.4. Its DDRAM-interface command is `0x3A`, with parameter `0x02` for mono/four
levels and `0x03` for sixteen levels; its sixteen-level mapping groups six pixels
into three bytes (pp. 18, 30, 35, 67). These are capabilities of that documented
revision, not an identification of a particular HP 39gII. Neither a Gray8 buffer
nor a family-name match establishes 256 physical shades. The earlier document
also cannot rule out later hardware.

## What the ExistOS implementation establishes

The inspected upstream is fixed at
[`af6233575451e3a6420320223734e35674069d54`](https://github.com/ExistOS-Team/ExistOS-For-HP39GII/tree/af6233575451e3a6420320223734e35674069d54).
Its [`stmp_lcdif.c`](https://github.com/ExistOS-Team/ExistOS-For-HP39GII/blob/af6233575451e3a6420320223734e35674069d54/OSLoader/drivers/display/stmp_lcdif.c)
uses an owned LCDIF/APBH DMA path, sends `0x38`, then `0x3A` with parameter **7**,
and transfers byte samples with column grouping by three. Its initialization
also controls power/reset and display interrupts. The
[`display_up.c`](https://github.com/ExistOS-Team/ExistOS-For-HP39GII/blob/af6233575451e3a6420320223734e35674069d54/OSLoader/drivers/display/display_up.c)
layer serializes requests using its own FreeRTOS queue.

This is a concrete alternate controller path to investigate. Parameter 7 is not
the later datasheet's documented parameter 3; it must not be silently equated
with that mode. Source inspection alone does not measure physical shades or
prove that the path can borrow and restore the original OS's display ownership.
Aspex has not copied that replacement-OS initialization into its MIT service or
added a second scheduler.

## What the pinned model actually simulates

The accepted model source is
[`EmuGII c1d2400d5bf5b6b5868792f61bdf2fe25be5dc99`](https://github.com/ExistOS-Team/EmuGII/tree/c1d2400d5bf5b6b5868792f61bdf2fe25be5dc99).
In [`stmp3770_lcdif.c`](https://github.com/ExistOS-Team/EmuGII/blob/c1d2400d5bf5b6b5868792f61bdf2fe25be5dc99/src/hw/display/stmp3770_lcdif.c),
the panel command switch handles address windows, memory reads/writes and
display on/off. It has no `0x3A` format-selection implementation. The panel
stores byte samples; ID reads `0xDA`, `0xDB`, `0xDC` return fixed `00`, `80`, `00`.

Consequently, a new mode appearing to work in this model would validate only
the modeled byte/command flow. It would not identify the physical controller
revision, validate a newly selected packing mode or measure glass contrast.
Those fixed ID values must never be reported as measured device identification.
Original G0-to-LCD equality remains useful for the existing display path.

## Required boundary for an optional session

The next implementation decision depends on a verified original display lease,
not only on finding the LCDIF register addresses. A candidate must establish:

1. How the original foreground renderer, LCD task, interrupt handler and active
   DMA descriptor reach a quiescent boundary, including a busy return that
   leaves their resources owned.
2. Which original controller state is readable, which state must be preserved
   through a verified software shadow, and how DMA buffers remain resident.
3. The exact controller revision and command/data packing being exercised.
   Reading a panel register still requires bus ownership; calling it read-only
   does not make concurrent access safe.
4. A bounded session with whole-line and clipped-edge patterns, readback where
   meaningful, contrast observations on the actual glass, and redraw after
   restoring all original ownership. Exit, cancellation, sleep/wake and USB
   transitions require their own checks.

Resetting the panel or changing analog/OTP controls cannot substitute for that
restore contract. No higher-mode MMIO setter or performance preset is exposed
by the current hardware service. Existing applications can use packed software
surfaces, mask/alpha operations and the original display service while this
boundary is investigated; see [packed graphics](../../sdk/examples/packed-graphics/README.md)
and [the current hardware contract](../../services/HARDWARE.md).

## 中文说明

高级灰度尚未闭合，但不能仅凭旧资料认定硬件最多四级。上述原厂资料的版本和器件后缀
不同；ExistOS 的实际初始化参数又与所列新版资料不同，必须分别核对。当前模型没有实现
格式选择命令，面板身份也是固定模拟值，因此模型中显示更细的灰阶不能作为实体 LCD
能力证明。

SDK 的 Mono1／Gray2／Gray4／Gray8 是逻辑图面格式。真实控制器格式、原厂显示任务与
DMA 所有权、退出恢复，以及实体玻璃能否分辨相邻灰阶，需要独立证据。后续可选显示
会话应复用原厂可验证的暂停和恢复边界，保留 busy 时的资源；不以重置显示控制器、
复制另一套 RTOS 驱动或暴露任意寄存器写入替代这些条件。
