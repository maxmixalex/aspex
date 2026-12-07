/* SPDX-License-Identifier: MIT */
#include "ax_softgfx.h"
#include <assert.h>
#include <limits.h>
#include <stdio.h>
#include <string.h>
static unsigned state = 7;
static unsigned random_u(void) {
  state = state * 1664525u + 1013904223u;
  return state;
}
static unsigned sample(const unsigned char* p, int stride, int fmt, int x, int y) {
  return fmt == AXG_GRAY8 ? p[y * stride + x]
                          : ((p[y * stride + x / 8] >> (7 - x % 8)) & 1u) * 255u;
}
static void assign(unsigned char* p, int stride, int fmt, int x, int y, unsigned v) {
  if (fmt == AXG_GRAY8)
    p[y * stride + x] = (unsigned char)v;
  else {
    unsigned char m = (unsigned char)(0x80u >> (x % 8));
    p[y * stride + x / 8] = (unsigned char)((p[y * stride + x / 8] & ~m) | (v >= 128 ? m : 0));
  }
}
int main(void) {
  unsigned trials = 0;
  for (int df = 1; df <= 2; ++df)
    for (int sf = 1; sf <= 2; ++sf)
      for (int self = 0; self <= 1; ++self) {
        if (self && df != sf)
          continue;
        for (unsigned round = 0; round < 1000; ++round) {
          unsigned char dst[256], src[256], original[256], expected[256];
          for (unsigned i = 0; i < 256; ++i) {
            dst[i] = (unsigned char)random_u();
            src[i] = (unsigned char)random_u();
          }
          for (unsigned i = 0; i < 256; ++i) {
            expected[i] = dst[i];
            original[i] = self ? dst[i] : src[i];
          }
          int ds = df == AXG_GRAY8 ? 17 : 4, ss = sf == AXG_GRAY8 ? 17 : 4;
          struct axg_image d = {dst + 16, 9u * (size_t)ds, (size_t)ds, 13, 9, (enum axg_format)df};
          struct axg_image s = {self ? dst + 16 : src + 16, 9u * (size_t)ss, (size_t)ss, 13, 9,
                                (enum axg_format)sf};
          struct axg_rect r = {(int)(random_u() % 25) - 12, (int)(random_u() % 19) - 9,
                               random_u() % 25, random_u() % 19};
          struct axg_rect clip = {(int)(random_u() % 25) - 12, (int)(random_u() % 19) - 9,
                                  random_u() % 25, random_u() % 19};
          int dx = (int)(random_u() % 25) - 12, dy = (int)(random_u() % 19) - 9;
          struct axg_blend b = {(unsigned char)random_u(), (unsigned char)random_u(),
                                (int)(random_u() % 2)};
          if (round % 3 == 0)
            b.alpha = 255;
          if (round % 5 == 0)
            b.key = 0;
          if (round % 7 == 0)
            b.alpha = 0;
          for (int y = 0; y < 9; ++y)
            for (int x = 0; x < 13; ++x) {
              int sx = r.x + x - dx, sy = r.y + y - dy;
              if (x < dx || y < dy || (unsigned)(x - dx) >= r.width ||
                  (unsigned)(y - dy) >= r.height || sx < 0 || sx >= 13 || sy < 0 || sy >= 9 ||
                  x < clip.x || y < clip.y || (unsigned)(x - clip.x) >= clip.width ||
                  (unsigned)(y - clip.y) >= clip.height)
                continue;
              unsigned v = sample(original + 16, ss, sf, sx, sy);
              if (b.use_key && v == b.key)
                continue;
              unsigned old = sample(expected + 16, ds, df, x, y);
              v = (v * b.alpha + old * (255u - b.alpha) + 127u) / 255u;
              assign(expected + 16, ds, df, x, y, v);
            }
          assert(axg_blit(&d, dx, dy, &s, r, &clip, &b) == AXG_OK);
          assert(!memcmp(dst, expected, sizeof(dst)));
          ++trials;
        }
      }
  unsigned char small[64];
  for (unsigned n = 0; n < sizeof(small); ++n)
    small[n] = 0xaa;
  struct axg_image i = {small + 8, 16, 2, 9, 8, AXG_MONO1};
  assert(axg_fill(&i, (struct axg_rect){INT32_MIN, INT32_MIN, UINT32_MAX, UINT32_MAX}, 255) ==
         AXG_OK);
  for (unsigned y = 0; y < 8; ++y) {
    assert(small[8 + 2 * y] == 255);
    assert(small[9 + 2 * y] == 0xaa);
  }
  assert(small[7] == 0xaa && small[24] == 0xaa);
  struct axg_image bad = i;
  bad.stride = 1;
  assert(!axg_valid(&bad));
  bad = i;
  bad.bytes = 15;
  assert(!axg_valid(&bad));
  bad = i;
  bad.width = UINT32_MAX;
  assert(!axg_valid(&bad));
  bad = i;
  bad.stride = SIZE_MAX;
  assert(!axg_valid(&bad));
  struct axg_image view = i;
  view.pixels++;
  view.bytes = 16;
  assert(axg_blit(&i, 0, 0, &view, (struct axg_rect){0, 0, 1, 1}, NULL, NULL) == AXG_OVERLAP);
  unsigned char gray[16], quantized[16];
  for (unsigned n = 0; n < sizeof(gray); ++n)
    gray[n] = 128;
  struct axg_image g = {gray, 16, 4, 4, 4, AXG_GRAY8};
  assert(axg_export_shades(&g, quantized, 16, 4, 1, 1) == AXG_OK);
  unsigned black = 0;
  for (unsigned n = 0; n < 16; ++n)
    black += quantized[n];
  assert(black == 8);
  assert(axg_export_shades(&g, gray, 16, 4, 7, 0) == AXG_OVERLAP);
  assert(axg_text(&i, INT32_MAX, INT32_MIN, "x+1", 3, 0) == AXG_OK);
  assert(axg_text(&i, -3, -4, "x+1", 3, 0) == AXG_OK);
  printf("{\"status\":\"passed\",\"snapshot_reference_blits\":%u,\"guard_"
         "stride_extreme_alpha_overlap_dither\":true}\n",
         trials);
}
