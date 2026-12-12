# Packed Graphics

This independent standard C AXF demonstrates the optional `softgfx` archive.
It allocates no Runtime heap and adds no resident Runtime code. Its 192×48
caller-owned canvas can use packed Gray2 or Gray4. A Gray4 sprite is composited
through Mono1, Gray2, Gray4 or Gray8 coverage, a uniform alpha and an optional
zero-intensity color key. The inset black border marks the destination clip.

| Input | Action |
| --- | --- |
| F1 | Switch the canvas between Gray2 and Gray4 |
| F2 | Cycle the mask's 1-, 2-, 4- and 8-bit coverage precision |
| F3 | Cycle alpha 64, 128, 192, 255 |
| F4 | Toggle source color key 0; enabled means white source samples skip |
| F5 | Toggle fixed 4×4 spatial dithering during logical-shade export |
| Arrows | Move the sprite in bounded four-pixel steps, including clipped edges |
| F6 or ON | Return through ordinary application cleanup |

The image formats describe software buffers. They do not enable 16- or 256-level
physical LCD output. This example exports unpacked logical shades and draws
horizontal runs through the existing public line API; it does not submit packed
Gray2/Gray4 bytes to the native graphics service. The supported original output
adapter maps those logical values to its existing four LCD levels. Dithering is
spatial, with no alternate framebuffer, MMU, DMA or timing changes.

It uses optional display service 5 to request the completed frame before waiting
for input. ABI 1.7 or an unavailable display provider retains periodic refresh.
Legacy managed redraw is called once on exit, never as a frame fallback. An
unexpected drawing/presentation error also cleans up and returns a nonzero
application result. Labels use the optional original font and language when
available, otherwise the SDK's ASCII fallback.

```sh
python apps/build.py --manifest sdk/examples/packed-graphics/manifest.json \
  --out build/packed-graphics --dist dist/packed-graphics \
  --toolchain-prefix /path/to/arm-none-eabi-
python sdk/examples/packed-graphics/check_packed_graphics_arm.py \
  --axf dist/packed-graphics/packed-graphics-0.1.0.axf \
  --elf build/packed-graphics/packed-graphics-0.1.0.elf \
  --out build/packed-graphics/arm-contract
```

The manifest keeps minimum ABI 1.7, app ID `0x41585050`, an 8 KiB stack and no
reserved image heap. It selects only `softgfx` and `uikit`, with newlib support.
For the recorded development build the image is 15,840 bytes and BSS 15,888 bytes;
with the stack its fixed reservation is 39,920 bytes. Rebuild receipts provide
the exact current sizes rather than assuming these are fixed ABI requirements.
The packed canvas uses 4,608 bytes, the sprite 384, the maximum mask 768 and the
unpacked export 9,216. Packed Gray2 mode uses only half the reserved canvas bytes.

The ARM checker relocates and executes the exact AXF at two bases, follows its
keys, and compares every displayed 192×48 canvas with an independent integer
pixel oracle. It also checks ABI 1.7 fallback, missing/malformed/failing display
services, cancellation, missing surface, bounded stack, callee registers and
normal surface restoration. Its screenshots are rasters of actual application
API calls against authored fixtures, not original-OS or physical-device
acceptance. No model or USB operation is part of this example's test.
