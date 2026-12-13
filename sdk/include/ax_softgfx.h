/* SPDX-License-Identifier: MIT
 * Caller-owned software images; these formats do not select an LCD mode.
 * Gray8 intensity is 0 = white, 255 = black. Packed Mono1/Gray2/Gray4
 * samples are MSB-first, with 0 = white and the largest sample = black. */
#ifndef AX_SOFTGFX_H
#define AX_SOFTGFX_H
#include <stddef.h>
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
enum axg_format { AXG_GRAY8 = 1, AXG_MONO1 = 2, AXG_GRAY2 = 3, AXG_GRAY4 = 4 };
enum axg_status { AXG_OK = 0, AXG_INVALID = -1, AXG_OVERLAP = -2 };
struct axg_image {
  uint8_t* pixels;
  size_t bytes, stride;
  uint32_t width, height;
  enum axg_format format;
};
struct axg_rect {
  int32_t x, y;
  uint32_t width, height;
};
struct axg_blend {
  uint8_t alpha, key;
  int use_key;
};
/* Mask x/y correspond to the requested source rectangle's top-left corner.
 * Its decoded intensity is coverage: 0 skips, 255 fully covers. The mask may
 * use any axg_format. Out-of-bounds mask pixels clip the operation. */
struct axg_mask {
  const struct axg_image* image;
  int32_t x, y;
};
/* A valid nonempty image has dimensions <= INT32_MAX and a checked last-row
 * extent within bytes. Minimum row bytes are width for Gray8, ceil(width/8)
 * for Mono1, ceil(width/4) for Gray2, ceil(width/2) for Gray4. Padding bytes
 * and unused low bits of the final row byte are never written. Pixel/fill
 * shades always use 0..255; packed writes round to the nearest sample. */
int axg_valid(const struct axg_image* image);
int axg_fill(struct axg_image* image, struct axg_rect rectangle, uint8_t shade);
int axg_pixel(struct axg_image* image, int32_t x, int32_t y, uint8_t shade);
/* NULL blend = opaque copy. alpha is uniform 0..255, key compares the logical
 * source intensity before blending. Out-of-bounds source/destination clips.
 * Same-image overlap has memmove semantics; overlapping different views are
 * rejected. Packed samples decode to 0/255, 0/85/170/255 or 17*n. Mono1
 * thresholds at128; Gray2/Gray4 round to the nearest sample after blending.
 * No allocation or hardware I/O. */
int axg_blit(struct axg_image* dst, int32_t dx, int32_t dy, const struct axg_image* src,
             struct axg_rect source, const struct axg_rect* clip, const struct axg_blend* blend);
/* Additive masked copy; NULL mask is exactly axg_blit. Mask coverage c combines
 * with uniform alpha a as (a*c+127)/255; the result then blends source and
 * destination with (src*a + dst*(255-a) + 127)/255. The key still compares the
 * decoded source before blending. A mask's complete checked byte extent must
 * not overlap the destination (even for alpha0 or an empty clip); read-only
 * source/mask aliasing is allowed. All validation precedes any pixel write.
 * Image/rect/blend/mask descriptors must stay immutable and outside writable
 * destination storage during the call. Work is O(clipped pixels), storage O(1).
 */
int axg_blit_masked(struct axg_image* dst, int32_t dx, int32_t dy, const struct axg_image* src,
                    struct axg_rect source, const struct axg_rect* clip,
                    const struct axg_blend* blend, const struct axg_mask* mask);
/* Convert to unpacked 0..levels (levels=1 or7). Optional fixed4x4 spatial
 * dithering, not temporal refresh. Source and destination must not overlap. */
int axg_export_shades(const struct axg_image* src, uint8_t* dst, size_t bytes, size_t stride,
                      uint8_t levels, int dither);
/* Compact ASCII bitmap font with distinct lowercase and math punctuation. */
int axg_text(struct axg_image* image, int32_t x, int32_t y, const char* text, size_t length,
             uint8_t shade);
#ifdef __cplusplus
}
#endif
#endif
