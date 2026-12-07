/* SPDX-License-Identifier: MIT
 * Caller-owned software images. Gray8 is a logical intensity, not an LCD mode.
 * 0 = white, 255 = black; Mono1 is MSB-first with 1 = black. */
#ifndef AX_SOFTGFX_H
#define AX_SOFTGFX_H
#include <stddef.h>
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
enum axg_format { AXG_GRAY8 = 1, AXG_MONO1 = 2 };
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
/* A valid nonempty image has dimensions <= INT32_MAX and a checked last-row
 * extent within bytes. Padding bytes/bits are never written. */
int axg_valid(const struct axg_image* image);
int axg_fill(struct axg_image* image, struct axg_rect rectangle, uint8_t shade);
int axg_pixel(struct axg_image* image, int32_t x, int32_t y, uint8_t shade);
/* NULL blend = opaque copy. alpha is uniform 0..255, key compares the logical
 * source intensity before blending. Out-of-bounds source/destination clips.
 * Same-image overlap has memmove semantics; overlapping different views are
 * rejected. Gray8 -> Mono1 thresholds at128. No allocation or hardware I/O. */
int axg_blit(struct axg_image* dst, int32_t dx, int32_t dy, const struct axg_image* src,
             struct axg_rect source, const struct axg_rect* clip, const struct axg_blend* blend);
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
