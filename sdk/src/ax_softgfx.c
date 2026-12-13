/* SPDX-License-Identifier: MIT */
#include "ax_softgfx.h"
#include <limits.h>
#include <string.h>

static int extent(const struct axg_image* i, size_t* n) {
  if (!i || !i->pixels || !i->width || !i->height || i->width > INT32_MAX ||
      i->height > INT32_MAX ||
      (i->format != AXG_GRAY8 && i->format != AXG_MONO1 && i->format != AXG_GRAY2 &&
       i->format != AXG_GRAY4))
    return 0;
  unsigned per_byte = i->format == AXG_GRAY8   ? 1u
                      : i->format == AXG_MONO1 ? 8u
                      : i->format == AXG_GRAY2 ? 4u
                                               : 2u;
  size_t row = (i->width + per_byte - 1u) / per_byte;
  if (i->stride < row || (i->height - 1u) > (SIZE_MAX - row) / i->stride)
    return 0;
  *n = (i->height - 1u) * i->stride + row;
  return *n <= i->bytes && (uintptr_t)i->pixels <= UINTPTR_MAX - *n;
}
int axg_valid(const struct axg_image* i) {
  size_t n;
  return extent(i, &n);
}
static uint8_t get(const struct axg_image* i, uint32_t x, uint32_t y) {
  const uint8_t* p = i->pixels + (size_t)y * i->stride;
  if (i->format == AXG_GRAY8)
    return p[x];
  if (i->format == AXG_GRAY2)
    return (uint8_t)(((p[x / 4u] >> (6u - (x & 3u) * 2u)) & 3u) * 85u);
  if (i->format == AXG_GRAY4)
    return (uint8_t)(((p[x / 2u] >> (4u - (x & 1u) * 4u)) & 15u) * 17u);
  return p[x / 8u] & (0x80u >> (x & 7u)) ? 255u : 0u;
}
static void put(struct axg_image* i, uint32_t x, uint32_t y, uint8_t shade) {
  uint8_t* p = i->pixels + (size_t)y * i->stride;
  if (i->format == AXG_GRAY8)
    p[x] = shade;
  else if (i->format == AXG_MONO1) {
    uint8_t mask = (uint8_t)(0x80u >> (x & 7u));
    p[x / 8u] = (uint8_t)((p[x / 8u] & ~mask) | (shade >= 128u ? mask : 0u));
  } else {
    unsigned shift, sample, mask, byte;
    if (i->format == AXG_GRAY2) {
      byte = x / 4u;
      shift = 6u - (x & 3u) * 2u;
      sample = ((unsigned)shade + 42u) / 85u;
      mask = 3u << shift;
    } else {
      byte = x / 2u;
      shift = 4u - (x & 1u) * 4u;
      sample = ((unsigned)shade + 8u) / 17u;
      mask = 15u << shift;
    }
    p[byte] = (uint8_t)((p[byte] & ~mask) | (sample << shift));
  }
}
int axg_pixel(struct axg_image* i, int32_t x, int32_t y, uint8_t shade) {
  if (!axg_valid(i))
    return AXG_INVALID;
  if (x >= 0 && y >= 0 && (uint32_t)x < i->width && (uint32_t)y < i->height)
    put(i, (uint32_t)x, (uint32_t)y, shade);
  return AXG_OK;
}
static int64_t max64(int64_t a, int64_t b) {
  return a > b ? a : b;
}
static int64_t min64(int64_t a, int64_t b) {
  return a < b ? a : b;
}
int axg_fill(struct axg_image* i, struct axg_rect r, uint8_t shade) {
  if (!axg_valid(i))
    return AXG_INVALID;
  int64_t x0 = max64(0, r.x), y0 = max64(0, r.y), x1 = min64(i->width, (int64_t)r.x + r.width),
          y1 = min64(i->height, (int64_t)r.y + r.height);
  if (x0 >= x1 || y0 >= y1)
    return AXG_OK;
  unsigned shift = i->format == AXG_MONO1   ? 3u
                   : i->format == AXG_GRAY2 ? 2u
                   : i->format == AXG_GRAY4 ? 1u
                                            : 0u;
  unsigned depth = 8u >> shift, per_byte = 1u << shift;
  uint8_t value = i->format == AXG_MONO1   ? (shade >= 128u ? 255u : 0u)
                  : i->format == AXG_GRAY2 ? (uint8_t)((((unsigned)shade + 42u) / 85u) * 85u)
                  : i->format == AXG_GRAY4 ? (uint8_t)((((unsigned)shade + 8u) / 17u) * 17u)
                                           : shade;
  size_t first = (size_t)x0 >> shift, last = (size_t)x1 >> shift;
  unsigned left = ((unsigned)x0 & (per_byte - 1u)) * depth;
  unsigned right = ((unsigned)x1 & (per_byte - 1u)) * depth;
  uint8_t left_mask = (uint8_t)(255u >> left);
  uint8_t right_mask = (uint8_t)(255u << (8u - right));
  size_t begin = first + (left != 0u);
  for (uint32_t y = (uint32_t)y0; y < (uint32_t)y1; ++y) {
    uint8_t* row = i->pixels + (size_t)y * i->stride;
    if (first == last) {
      uint8_t mask = (uint8_t)(left_mask & right_mask);
      row[first] = (uint8_t)((row[first] & ~mask) | (value & mask));
      continue;
    }
    if (left)
      row[first] = (uint8_t)((row[first] & ~left_mask) | (value & left_mask));
    /* Quantize once, fill complete packed bytes, and preserve both edge
     * pixels and row padding. The validated extent bounds the clipped span. */
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    memset(row + begin, value, last - begin);
    if (right)
      row[last] = (uint8_t)((row[last] & ~right_mask) | (value & right_mask));
  }
  return AXG_OK;
}
static int overlap(const uint8_t* a, size_t an, const uint8_t* b, size_t bn) {
  uintptr_t aa = (uintptr_t)a, bb = (uintptr_t)b;
  return aa < bb + bn && bb < aa + an;
}
int axg_blit_masked(struct axg_image* d, int32_t dx, int32_t dy, const struct axg_image* s,
                    struct axg_rect r, const struct axg_rect* clip, const struct axg_blend* blend,
                    const struct axg_mask* mask) {
  size_t dn, sn;
  if (!extent(d, &dn) || !extent(s, &sn))
    return AXG_INVALID;
  int same = d->pixels == s->pixels && d->stride == s->stride && d->width == s->width &&
             d->height == s->height && d->format == s->format;
  if (overlap(d->pixels, dn, s->pixels, sn) && !same)
    return AXG_OVERLAP;
  if (mask) {
    size_t mn;
    if (!extent(mask->image, &mn))
      return AXG_INVALID;
    if (overlap(d->pixels, dn, mask->image->pixels, mn))
      return AXG_OVERLAP;
  }
  uint32_t alpha = blend ? blend->alpha : 255u;
  if (!alpha)
    return AXG_OK;
  int64_t x0 = max64(0, max64(-(int64_t)r.x, -(int64_t)dx));
  int64_t y0 = max64(0, max64(-(int64_t)r.y, -(int64_t)dy));
  int64_t x1 = min64(r.width, min64((int64_t)s->width - r.x, (int64_t)d->width - dx));
  int64_t y1 = min64(r.height, min64((int64_t)s->height - r.y, (int64_t)d->height - dy));
  if (clip) {
    x0 = max64(x0, (int64_t)clip->x - dx);
    y0 = max64(y0, (int64_t)clip->y - dy);
    x1 = min64(x1, (int64_t)clip->x + clip->width - dx);
    y1 = min64(y1, (int64_t)clip->y + clip->height - dy);
  }
  if (mask) {
    x0 = max64(x0, -(int64_t)mask->x);
    y0 = max64(y0, -(int64_t)mask->y);
    x1 = min64(x1, (int64_t)mask->image->width - mask->x);
    y1 = min64(y1, (int64_t)mask->image->height - mask->y);
  }
  if (x0 >= x1 || y0 >= y1)
    return AXG_OK;
  int ystep = same && (int64_t)dy > r.y ? -1 : 1;
  int xstep = same && (int64_t)dx > r.x ? -1 : 1;
  for (int64_t y = ystep > 0 ? y0 : y1 - 1; y >= y0 && y < y1; y += ystep) {
    if (!mask && d->format == AXG_GRAY8 && s->format == AXG_GRAY8 && alpha == 255u &&
        (!blend || !blend->use_key)) {
      /* Both extents and clipped row spans were checked; same-image overlap
       * is intentional. Keep the target C library's optimized memmove. */
      // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
      memmove(d->pixels + (size_t)(dy + y) * d->stride + (size_t)(dx + x0),
              s->pixels + (size_t)(r.y + y) * s->stride + (size_t)(r.x + x0), (size_t)(x1 - x0));
      continue;
    }
    for (int64_t x = xstep > 0 ? x0 : x1 - 1; x >= x0 && x < x1; x += xstep) {
      uint8_t value = get(s, (uint32_t)(r.x + x), (uint32_t)(r.y + y));
      if (blend && blend->use_key && value == blend->key)
        continue;
      uint32_t coverage = alpha;
      if (mask)
        coverage =
            (alpha * get(mask->image, (uint32_t)(mask->x + x), (uint32_t)(mask->y + y)) + 127u) /
            255u;
      if (!coverage)
        continue;
      if (coverage != 255u)
        value = (uint8_t)(((uint32_t)value * coverage +
                           (uint32_t)get(d, (uint32_t)(dx + x), (uint32_t)(dy + y)) *
                               (255u - coverage) +
                           127u) /
                          255u);
      put(d, (uint32_t)(dx + x), (uint32_t)(dy + y), value);
    }
  }
  return AXG_OK;
}
int axg_blit(struct axg_image* d, int32_t dx, int32_t dy, const struct axg_image* s,
             struct axg_rect r, const struct axg_rect* clip, const struct axg_blend* blend) {
  return axg_blit_masked(d, dx, dy, s, r, clip, blend, NULL);
}
int axg_export_shades(const struct axg_image* s, uint8_t* d, size_t bytes, size_t stride,
                      uint8_t levels, int dither) {
  static const uint8_t bayer[16] = {0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5};
  size_t sn, dn;
  if (!extent(s, &sn) || !d || (levels != 1u && levels != 7u) || stride < s->width ||
      (s->height - 1u) > (SIZE_MAX - s->width) / stride)
    return AXG_INVALID;
  dn = (s->height - 1u) * stride + s->width;
  if (dn > bytes || (uintptr_t)d > UINTPTR_MAX - dn)
    return AXG_INVALID;
  if (overlap(s->pixels, sn, d, dn))
    return AXG_OVERLAP;
  for (uint32_t y = 0; y < s->height; ++y)
    for (uint32_t x = 0; x < s->width; ++x) {
      unsigned scaled = (unsigned)get(s, x, y) * levels;
      unsigned n = scaled / 255u, remainder = scaled % 255u;
      unsigned threshold = dither ? ((unsigned)bayer[((y & 3u) << 2) | (x & 3u)] * 16u + 8u) : 128u;
      if (remainder >= threshold && n < levels)
        ++n;
      d[(size_t)y * stride + x] = (uint8_t)n;
    }
  return AXG_OK;
}
