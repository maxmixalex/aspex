#ifndef ASPEX_LCD19148_H
#define ASPEX_LCD19148_H
#include "aspex.h"

/* Current Rev19148 ST7586S packed interface (3A parameter 02). Sitronix
 * ST7586S v1.1a, 2009-11-30, Fig. 3 uses 000/010/100/111 for the first two
 * pixels and 00/01/10/11 for the third. Do not send reserved 3-bit codes.
 * Input is a validated logical 0..7 shade; preserve the public input range
 * while rounding to the four supported output levels. No spatial dithering. */
static inline ax_u32 ax_lcd19148_shade(ax_u32 value) {
  return value >= 6u ? 7u : value & ~1u;
}
/* Gray8 remains an application-side 0-white..255-black representation.
 * Nearest of four output levels; exact thresholds avoid per-pixel division. */
static inline ax_u32 ax_lcd19148_gray8(ax_u8 value) {
  return value < 43u ? 0u : value < 128u ? 2u : value < 213u ? 4u : 7u;
}
#endif
