# Packed framebuffer fill measurement

The optional software graphics library fills whole bytes between two masked
edges for all 1/2/4/8-bit formats. It quantizes the requested shade once per
rectangle, preserves unrelated edge pixels and row padding, and performs no
allocation. Runtime residency and the public image/rectangle layouts are unchanged.

This fixes a measured regression in the independent full Eigenmath companion:
the packaged ARM UI exhausted its existing 300,000,000-instruction invocation
budget after 199 of 206 input events, while executing `axg_fill`. The optimized
library completes the unchanged UI contract within that same budget, including
session persistence, natural input, cancellation, allocation failure recovery,
ABI 1.7 fallback and display-service absence. This does not make that old
374 KiB monolithic companion loadable in the original OS; the separate compact
overlay companion has its own native acceptance requirements.

## Same-call comparison

Both calls execute actual ARM GCC 14.2.1/newlib code on an ARM926 instruction
model. A code hook counts executed instructions, including called library
instructions. The image has a 256 × 127 logical extent and three padding bytes
per row. The full rectangle uses shade 128; the inset rectangle `(7, 1, 242, 125)`
uses shade 43. Both versions return success, preserve the stack, retain buffer
guards, and produce identical complete image and padding hashes.

| Format | Full fill before | Full fill after | Inset before | Inset after |
| --- | ---: | ---: | ---: | ---: |
| Gray8 | 23,685 | 23,339 | 22,133 | 21,793 |
| Mono1 | 978,339 | 10,943 | 910,437 | 12,590 |
| Gray2 | 1,205,918 | 12,723 | 1,122,182 | 14,166 |
| Gray4 | 1,270,937 | 16,275 | 1,182,677 | 17,283 |

These are function-level instruction counts, not milliseconds, display latency,
whole-application speedups or physical-device measurements. Logical pixel depth
does not establish a matching hardware gray-level count.

## Reproducible correctness gates

`sdk/tests/graphics_test.c` compares the production implementation against a
separate bit-by-bit oracle. Its 10,880 additional fill rectangles cover clipped
and empty spans, every relevant packed edge offset, quantization boundaries and
untouched row padding. The existing 17,408 full-extent quantization/padding cases,
snapshot blits and alpha checks remain enabled.

Run the same source on the host with ASan/UBSan, or use
`python sdk/tests/check_softgfx_arm.py --toolchain-prefix /path/to/arm-none-eabi-`
for ARM and Thumb execution with write guards and callee/stack preservation.
The full companion's `check_axf_app.py` remains unchanged at its original
instruction budget. Actual LCD acceptance must use the precise rebuilt AXF;
earlier packed-graphics captures do not establish acceptance of a new binary.
