/* SPDX-License-Identifier: MIT. Independent bit-wise/snapshot image oracle. */
#include "ax_softgfx.h"
#include <assert.h>
#include <limits.h>
#include <stdio.h>
#include <string.h>

#ifdef AXG_TARGET_CONTRACT
#define ROUNDS 48u
#else
#define ROUNDS 1000u
#endif
static unsigned state = 7;
static unsigned random_u(void) {
  state ^= state << 13;
  state ^= state >> 17;
  state ^= state << 5;
  return state;
}
static unsigned bits(int format) {
  const unsigned depths[] = {0, 8, 1, 2, 4};
  assert(format >= 1 && format <= 4);
  return depths[format];
}
static size_t row_bytes(unsigned width, int format) {
  return ((size_t)width * bits(format) + 7u) / 8u;
}
/* Walk individual bits and use a rational scale, independently of the
 * production format-specific shifts and nearest-step divisions. */
static unsigned sample(const unsigned char* p, size_t stride, int format, unsigned x, unsigned y) {
  unsigned depth = bits(format), value = 0;
  assert(depth >= 1 && depth <= 8);
  for (unsigned k = 0; k < depth; ++k) {
    size_t bit = (size_t)x * depth + k;
    value = 2u * value + ((p[y * stride + bit / 8u] >> (7u - bit % 8u)) & 1u);
  }
  return value * 255u / ((1u << depth) - 1u);
}
static void assign(unsigned char* p, size_t stride, int format, unsigned x, unsigned y,
                   unsigned shade) {
  unsigned depth = bits(format), value = (shade * ((1u << depth) - 1u) + 127u) / 255u;
  for (unsigned k = 0; k < depth; ++k) {
    size_t bit = (size_t)x * depth + k;
    unsigned char mask = (unsigned char)(1u << (7u - bit % 8u));
    unsigned char* byte = p + y * stride + bit / 8u;
    *byte = (unsigned char)((*byte & ~mask) | ((value >> (depth - k - 1u)) & 1u ? mask : 0u));
  }
}
static void reference(struct axg_image* destination, int32_t dx, int32_t dy,
                      const struct axg_image* original, struct axg_rect source,
                      const struct axg_rect* clip, const struct axg_blend* blend,
                      const struct axg_mask* mask) {
  for (unsigned y = 0; y < destination->height; ++y)
    for (unsigned x = 0; x < destination->width; ++x) {
      int64_t ox = (int64_t)x - dx, oy = (int64_t)y - dy;
      int64_t sx = (int64_t)source.x + ox, sy = (int64_t)source.y + oy;
      if (ox < 0 || oy < 0 || ox >= source.width || oy >= source.height || sx < 0 || sy < 0 ||
          sx >= original->width || sy >= original->height)
        continue;
      if (clip && ((int64_t)x < clip->x || (int64_t)y < clip->y ||
                   (int64_t)x - clip->x >= clip->width || (int64_t)y - clip->y >= clip->height))
        continue;
      unsigned alpha = blend ? blend->alpha : 255u;
      if (mask) {
        int64_t mx = (int64_t)mask->x + ox, my = (int64_t)mask->y + oy;
        if (mx < 0 || my < 0 || mx >= mask->image->width || my >= mask->image->height)
          continue;
        unsigned coverage = sample(mask->image->pixels, mask->image->stride, mask->image->format,
                                   (unsigned)mx, (unsigned)my);
        alpha = (alpha * coverage + 127u) / 255u;
      }
      unsigned value =
          sample(original->pixels, original->stride, original->format, (unsigned)sx, (unsigned)sy);
      if (blend && blend->use_key && value == blend->key)
        continue;
      unsigned old = sample(destination->pixels, destination->stride, destination->format, x, y);
      value = (value * alpha + old * (255u - alpha) + 127u) / 255u;
      assign(destination->pixels, destination->stride, destination->format, x, y, value);
    }
}
static unsigned random_blits(void) {
  unsigned trials = 0;
  for (int df = 1; df <= 4; ++df)
    for (int sf = 1; sf <= 4; ++sf)
      for (int self = 0; self <= 1; ++self) {
        if (self && df != sf)
          continue;
        for (int mf = 0; mf <= 4; ++mf)
          for (unsigned round = 0; round < ROUNDS; ++round) {
            unsigned char dst[256], src[256], original[256], expected[256], coverage[256],
                mask_before[256];
            for (unsigned i = 0; i < 256; ++i) {
              dst[i] = (unsigned char)random_u();
              src[i] = (unsigned char)random_u();
              coverage[i] = (unsigned char)random_u();
              mask_before[i] = coverage[i];
              expected[i] = dst[i];
              original[i] = self ? dst[i] : src[i];
            }
            size_t ds = row_bytes(13, df) + 3u, ss = row_bytes(13, sf) + 3u;
            size_t ms = row_bytes(11, mf ? mf : AXG_MONO1) + 2u;
            struct axg_image d = {dst + 16, 8u * ds + row_bytes(13, df), ds, 13,
                                  9,        (enum axg_format)df};
            struct axg_image s = {
                self ? dst + 16 : src + 16, 8u * ss + row_bytes(13, sf), ss, 13, 9,
                (enum axg_format)sf};
            struct axg_image m = {coverage + 16,
                                  7u * ms + row_bytes(11, mf ? mf : AXG_MONO1),
                                  ms,
                                  11,
                                  8,
                                  (enum axg_format)(mf ? mf : AXG_MONO1)};
            struct axg_rect r = {(int)(random_u() % 19u) - 7, (int)(random_u() % 15u) - 5,
                                 random_u() % 25u, random_u() % 19u};
            struct axg_rect clip = {(int)(random_u() % 19u) - 7, (int)(random_u() % 15u) - 5,
                                    random_u() % 25u, random_u() % 19u};
            int dx = (int)(random_u() % 19u) - 7, dy = (int)(random_u() % 15u) - 5;
            struct axg_mask mask = {&m, (int)(random_u() % 17u) - 6, (int)(random_u() % 13u) - 5};
            struct axg_blend blend = {(unsigned char)random_u(), (unsigned char)random_u(),
                                      (int)(random_u() % 2u)};
            if (round % 3u == 0)
              blend.alpha = 255;
            if (round % 5u == 0)
              blend.key = (unsigned char)((round % 4u) * 85u);
            if (round % 7u == 0)
              blend.alpha = 0;
            if (round % 11u == 0) {
              r = (struct axg_rect){0, 0, 13, 9};
              dx = dy = 0;
              mask.x = mask.y = 0;
            }
            const struct axg_rect* cp = round & 1u ? &clip : NULL;
            const struct axg_blend* bp = round % 13u ? &blend : NULL;
            const struct axg_mask* mp = mf ? &mask : NULL;
            struct axg_image want = d, snapshot = s;
            want.pixels = expected + 16;
            snapshot.pixels = original + 16;
            reference(&want, dx, dy, &snapshot, r, cp, bp, mp);
            int status = !mf && (round & 1u) ? axg_blit(&d, dx, dy, &s, r, cp, bp)
                                             : axg_blit_masked(&d, dx, dy, &s, r, cp, bp, mp);
            assert(status == AXG_OK && !memcmp(dst, expected, sizeof(dst)));
            assert(self || !memcmp(src, original, sizeof(src)));
            assert(!memcmp(coverage, mask_before, sizeof(coverage)));
            ++trials;
          }
      }
  return trials;
}
static void quantization_padding(void) {
  unsigned char actual[128], expected[128], shades[128];
  for (int format = 1; format <= 4; ++format)
    for (unsigned width = 1; width <= 17; ++width)
      for (unsigned shade = 0; shade < 256; ++shade) {
        size_t stride = row_bytes(width, format) + 3u;
        for (unsigned i = 0; i < sizeof(actual); ++i)
          actual[i] = expected[i] = shades[i] = 0xa5;
        struct axg_image image = {actual + 8, 2u * stride + row_bytes(width, format),
                                  stride,     width,
                                  3,          (enum axg_format)format};
        assert(axg_fill(&image, (struct axg_rect){INT32_MIN, INT32_MIN, UINT32_MAX, UINT32_MAX},
                        (uint8_t)shade) == AXG_OK);
        for (unsigned y = 0; y < 3; ++y)
          for (unsigned x = 0; x < width; ++x)
            assign(expected + 8, stride, format, x, y, shade);
        assert(!memcmp(actual, expected, sizeof(actual)));
        assert(axg_export_shades(&image, shades + 8, 3u * (width + 1u), width + 1u, 7, 0) ==
               AXG_OK);
        for (unsigned y = 0; y < 3; ++y) {
          for (unsigned x = 0; x < width; ++x)
            assert(shades[8 + y * (width + 1u) + x] ==
                   (sample(expected + 8, stride, format, x, y) * 7u + 127u) / 255u);
          assert(shades[8 + y * (width + 1u) + width] == 0xa5);
        }
        assert(shades[7] == 0xa5 && shades[8 + 3u * (width + 1u)] == 0xa5);
      }
}
static unsigned packed_fill_edges(void) {
  static const unsigned char shades[] = {0, 1, 42, 43, 84, 127, 128, 212, 213, 255};
  unsigned trials = 0;
  for (int format = 1; format <= 4; ++format)
    for (int x = -1; x <= 14; ++x)
      for (unsigned width = 0; width <= 16; ++width)
        for (unsigned s = 0; s < sizeof(shades); ++s) {
          unsigned char actual[128], expected[128];
          for (unsigned i = 0; i < sizeof(actual); ++i)
            actual[i] = expected[i] = 0xa5;
          size_t stride = row_bytes(13, format) + 3u;
          struct axg_image image = {actual + 8, 2u * stride + row_bytes(13, format),
                                    stride,     13,
                                    3,          (enum axg_format)format};
          struct axg_rect r = {x, (int)((unsigned)(x + 1) + width) % 5 - 1, width, 2};
          for (unsigned yy = 0; yy < 3; ++yy)
            for (unsigned xx = 0; xx < 13; ++xx)
              if ((int64_t)xx >= r.x && (int64_t)xx - r.x < r.width && (int64_t)yy >= r.y &&
                  (int64_t)yy - r.y < r.height)
                assign(expected + 8, stride, format, xx, yy, shades[s]);
          assert(axg_fill(&image, r, shades[s]) == AXG_OK);
          assert(!memcmp(actual, expected, sizeof(actual)));
          ++trials;
        }
  return trials;
}
static unsigned alpha_coverage(void) {
  unsigned trials = 0;
  unsigned char source = 171, coverage, destination;
  struct axg_image s = {&source, 1, 1, 1, 1, AXG_GRAY8};
  struct axg_image d = {&destination, 1, 1, 1, 1, AXG_GRAY8};
  struct axg_image m = {&coverage, 1, 1, 1, 1, AXG_GRAY8};
  struct axg_mask mask = {&m, 0, 0};
  for (unsigned alpha = 0; alpha < 256; ++alpha)
    for (unsigned c = 0; c < 256; ++c) {
#ifdef AXG_TARGET_CONTRACT
      if ((alpha > 1 && alpha < 254 && alpha != 127 && alpha != 128) ||
          (c > 1 && c < 254 && c != 127 && c != 128))
        continue;
#endif
      destination = 38;
      coverage = (unsigned char)c;
      struct axg_blend blend = {(uint8_t)alpha, 0, 0};
      unsigned effective = (alpha * c + 127u) / 255u;
      assert(axg_blit_masked(&d, 0, 0, &s, (struct axg_rect){0, 0, 1, 1}, NULL, &blend, &mask) ==
             AXG_OK);
      assert(destination == (171u * effective + 38u * (255u - effective) + 127u) / 255u);
      ++trials;
    }
  return trials;
}
static void directed_overlap_and_key(void) {
  unsigned char actual[256], before[256], expected[256], coverage[64];
  for (unsigned i = 0; i < sizeof(coverage); ++i)
    coverage[i] = (unsigned char)(i * 19u + 11u);
  struct axg_image m = {coverage, sizeof(coverage), 7, 13, 9, AXG_GRAY4};
  struct axg_mask mask = {&m, 0, 0};
  struct axg_rect rectangle = {1, 1, 10, 7};
  struct axg_blend blend = {127, 170, 1};
  for (int format = 1; format <= 4; ++format)
    for (int shift_y = -2; shift_y <= 2; ++shift_y)
      for (int shift_x = -2; shift_x <= 2; ++shift_x)
        for (unsigned masked = 0; masked < 2; ++masked) {
          for (unsigned i = 0; i < sizeof(actual); ++i)
            actual[i] = before[i] = expected[i] = (unsigned char)(i * 23u + 5u);
          size_t stride = row_bytes(13, format) + 2u;
          struct axg_image d = {actual + 8, 8u * stride + row_bytes(13, format),
                                stride,     13,
                                9,          (enum axg_format)format};
          struct axg_image original = d, want = d;
          original.pixels = before + 8;
          want.pixels = expected + 8;
          reference(&want, 1 + shift_x, 1 + shift_y, &original, rectangle, NULL, &blend,
                    masked ? &mask : NULL);
          assert(axg_blit_masked(&d, 1 + shift_x, 1 + shift_y, &d, rectangle, NULL, &blend,
                                 masked ? &mask : NULL) == AXG_OK);
          assert(!memcmp(actual, expected, sizeof(actual)));
        }
  unsigned char source = 0x1b, destination[2] = {0x11, 0x11}, stencil = 0xa0;
  struct axg_image s = {&source, 1, 1, 4, 1, AXG_GRAY2};
  struct axg_image d = {destination, 2, 2, 4, 1, AXG_GRAY4};
  m = (struct axg_image){&stencil, 1, 1, 4, 1, AXG_MONO1};
  mask = (struct axg_mask){&m, 0, 0};
  blend = (struct axg_blend){255, 85, 1};
  assert(axg_blit_masked(&d, 0, 0, &s, (struct axg_rect){0, 0, 4, 1}, NULL, &blend, &mask) ==
         AXG_OK);
  assert(destination[0] == 0x01 && destination[1] == 0xa1);
  destination[0] = destination[1] = 0x11;
  /* Mask origin follows the requested source rectangle, not source-image x. */
  assert(axg_blit_masked(&d, 0, 0, &s, (struct axg_rect){1, 0, 3, 1}, NULL, &blend, &mask) ==
         AXG_OK);
  assert(destination[0] == 0x11 && destination[1] == 0xf1);
  destination[0] = destination[1] = 0x11;
  blend.key = 170; /* Compare expanded intensity, not packed code 2. */
  assert(axg_blit(&d, 0, 0, &s, (struct axg_rect){2, 0, 1, 1}, NULL, &blend) == AXG_OK);
  assert(destination[0] == 0x11);
  blend.key = 2;
  assert(axg_blit(&d, 0, 0, &s, (struct axg_rect){2, 0, 1, 1}, NULL, &blend) == AXG_OK);
  assert(destination[0] == 0xa1);
}
static void errors_and_extremes(void) {
  unsigned char dst[64], src[64], saved[64];
  for (unsigned i = 0; i < sizeof(dst); ++i)
    dst[i] = saved[i] = (unsigned char)(i * 29u + 3u), src[i] = (unsigned char)(i * 47u);
  for (int format = 1; format <= 4; ++format) {
    size_t row = row_bytes(9, format);
    struct axg_image d = {dst + 8, row * 3u, row, 9, 3, (enum axg_format)format};
    struct axg_image s = d;
    s.pixels = src + 8;
    struct axg_image bad = d;
    bad.stride = row - 1u;
    assert(!axg_valid(&bad));
    bad = d;
    --bad.bytes;
    assert(!axg_valid(&bad));
    bad = d;
    bad.width = UINT32_MAX;
    assert(!axg_valid(&bad));
    bad = d;
    bad.stride = SIZE_MAX;
    assert(!axg_valid(&bad));
    bad = d;
    /* Deliberately invalid address: validation must reject wrapping extents
     * without reading any pixel through this pointer. */
    // NOLINTNEXTLINE(performance-no-int-to-ptr)
    bad.pixels = (unsigned char*)(UINTPTR_MAX - 1u);
    assert(!axg_valid(&bad));
    bad = d;
    bad.format = (enum axg_format)99;
    assert(!axg_valid(&bad));
    bad = d;
    bad.height = 1;
    bad.stride = SIZE_MAX; /* Only the last occupied row counts toward extent. */
    assert(axg_valid(&bad));
    struct axg_rect r = {INT32_MIN, INT32_MAX, UINT32_MAX, UINT32_MAX};
    struct axg_rect empty = {0, 0, 0, 0};
    struct axg_mask mask = {&s, INT32_MIN, INT32_MAX};
    assert(axg_blit_masked(&d, INT32_MAX, INT32_MIN, &s, r, NULL, NULL, &mask) == AXG_OK);
    struct axg_blend transparent = {0, 0, 0};
    mask.image = NULL;
    assert(axg_blit_masked(&d, 0, 0, &s, r, &empty, &transparent, &mask) == AXG_INVALID);
    mask.image = &d;
    assert(axg_blit_masked(&d, 0, 0, &s, r, &empty, &transparent, &mask) == AXG_OVERLAP);
    struct axg_image view = d;
    ++view.pixels;
    assert(axg_blit(&d, 0, 0, &view, r, &empty, &transparent) == AXG_OVERLAP);
    mask.image = &s; /* Source and mask may alias because both are read-only. */
    mask.x = mask.y = 0;
    assert(axg_blit_masked(&d, 0, 0, &s, (struct axg_rect){0, 0, 9, 3}, NULL, &transparent,
                           &mask) == AXG_OK);
    assert(!memcmp(dst, saved, sizeof(dst)));
    assert(axg_text(&d, INT32_MAX, INT32_MIN, "x+1", 3, 0) == AXG_OK);
    assert(!memcmp(dst, saved, sizeof(dst)));
    unsigned char expected[64];
    for (unsigned n = 0; n < sizeof(dst); ++n)
      expected[n] = dst[n];
    struct axg_image want = d;
    want.pixels = expected + 8;
    struct axg_blend partial = {128, 0, 0};
    reference(&want, 0, 0, &s, (struct axg_rect){0, 0, 9, 3}, NULL, &partial, &mask);
    assert(axg_blit_masked(&d, 0, 0, &s, (struct axg_rect){0, 0, 9, 3}, NULL, &partial, &mask) ==
           AXG_OK);
    assert(!memcmp(dst, expected, sizeof(dst)));
    for (unsigned n = 0; n < sizeof(dst); ++n)
      dst[n] = saved[n];
  }
  unsigned char gray[16], quantized[16];
  for (unsigned i = 0; i < sizeof(gray); ++i)
    gray[i] = 128;
  struct axg_image g = {gray, 16, 4, 4, 4, AXG_GRAY8};
  assert(axg_export_shades(&g, quantized, 16, 4, 1, 1) == AXG_OK);
  unsigned black = 0;
  for (unsigned i = 0; i < 16; ++i)
    black += quantized[i];
  assert(black == 8);
  assert(axg_export_shades(&g, gray, 16, 4, 7, 0) == AXG_OVERLAP);
  assert(!axg_valid(NULL));
}
int main(void) {
  assert(AXG_GRAY8 == 1 && AXG_MONO1 == 2);
  unsigned blits = random_blits();
  quantization_padding();
  unsigned fills = packed_fill_edges();
  unsigned alpha = alpha_coverage();
  directed_overlap_and_key();
  errors_and_extremes();
  printf("{\"status\":\"passed\",\"snapshot_reference_blits\":%u,\"alpha_coverage_pairs\":%u,"
         "\"quantization_padding_cases\":17408,\"packed_fill_rectangles\":%u}\n",
         blits, alpha, fills);
  return 0;
}
