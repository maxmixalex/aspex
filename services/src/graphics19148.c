#include "graphics19148.h"
#include "stock19148_profile.h"
#include <stdint.h>

static int span(const void* p, ax_u32 n) {
  return p && n && (uintptr_t)p <= UINTPTR_MAX - n;
}
static int overlap(const void* a, ax_u32 an, const void* b, ax_u32 bn) {
  uintptr_t aa = (uintptr_t)a, bb = (uintptr_t)b;
  return aa < bb + bn && bb < aa + an;
}
ax_status ax_graphics19148_validate(const struct ax_graphics19148_lease* lease) {
  if (!lease || lease->prefix_bytes < 48 ||
      !span((const void*)lease->prefix, lease->prefix_bytes) || ((uintptr_t)lease->prefix & 3u) ||
      !span(lease->pixels, lease->pixel_bytes) ||
      lease->pixel_bytes < AX19148_G0_STRIDE * AX19148_G0_HEIGHT ||
      (uintptr_t)lease->pixels > UINT32_MAX ||
      overlap((const void*)lease->prefix, lease->prefix_bytes, lease->pixels, lease->pixel_bytes))
    return AX_E_ARGUMENT;
  volatile ax_u32* p = lease->prefix;
  /* Only a root G0 is supported. Do not follow p[5] or p[6], even on failure. */
  if (p[0] || p[1] || p[2] != AX19148_G0_WIDTH || p[3] != AX19148_G0_HEIGHT ||
      p[4] != (ax_u32)(uintptr_t)lease->pixels || p[5] || p[9] != AX19148_G0_STRIDE ||
      p[11] != AX19148_G0_VTABLE)
    return AX_E_UNAVAILABLE;
  return AX_OK;
}
static ax_u32 quantize(ax_u8 value) {
  ax_u32 scaled = (ax_u32)value * 7u + 127u;
  /* Exact floor(scaled/255) for this bounded 127..1912 range. Avoid the
   * ARM926 size-optimized compiler's software division call per pixel. */
  return (scaled + 1u + (scaled >> 8)) >> 8;
}
static ax_u32 shade(const struct ax_graphics_image* image, const ax_u8* row, ax_u32 x) {
  return image->format == AX_GRAPHICS_GRAY8    ? quantize(row[x])
         : (row[x / 8u] & (0x80u >> (x & 7u))) ? 7u
                                               : 0u;
}
static void edge(volatile ax_u8* dst, ax_u32 position, ax_u32 value) {
  ax_u32 mask = position == 0 ? 0xe0u : position == 1 ? 0x1cu : 0x03u;
  ax_u32 bits = position == 0 ? value << 5 : position == 1 ? value << 2 : value >> 1;
  *dst = (ax_u8)((*dst & ~mask) | bits);
}
ax_status ax_graphics19148_transfer(const struct ax_graphics19148_lease* lease,
                                    const struct ax_graphics_image* image,
                                    const struct ax_graphics_region* r) {
  ax_status status = ax_graphics19148_validate(lease);
  if (status != AX_OK)
    return status;
  if (!ax_graphics_image_valid(image) || !r || !r->width || !r->height ||
      r->destination_x >= AX19148_G0_WIDTH || r->destination_y >= AX19148_G0_HEIGHT ||
      r->width > AX19148_G0_WIDTH - r->destination_x ||
      r->height > AX19148_G0_HEIGHT - r->destination_y || r->source_x >= image->width ||
      r->source_y >= image->height || r->width > image->width - r->source_x ||
      r->height > image->height - r->source_y)
    return AX_E_ARGUMENT;
  /* Reject every declared source byte, including padding, before child change.
   * No attempt is made to support aliasing through a temporary framebuffer. */
  if (!span(image->pixels, image->bytes) ||
      overlap(image->pixels, image->bytes, lease->pixels, lease->pixel_bytes) ||
      overlap(image->pixels, image->bytes, (const void*)lease->prefix, lease->prefix_bytes))
    return AX_E_ARGUMENT;
  ax_u32 saved_child = lease->prefix[6];
  lease->prefix[6] = 0;
  for (ax_u32 y = 0; y < r->height; ++y) {
    const ax_u8* source = image->pixels + (r->source_y + y) * image->stride;
    volatile ax_u8* destination =
        lease->pixels + (r->destination_y + y) * AX19148_G0_STRIDE + r->destination_x / 3u;
    ax_u32 position = r->destination_x % 3u, x = r->source_x, count = r->width;
    while (position && count) {
      edge(destination, position, shade(image, source, x++));
      --count;
      if (++position == 3) {
        position = 0;
        ++destination;
      }
    }
    while (count >= 3) {
      ax_u32 a = shade(image, source, x), b = shade(image, source, x + 1),
             c = shade(image, source, x + 2);
      *destination++ = (ax_u8)((a << 5) | (b << 2) | (c >> 1));
      x += 3;
      count -= 3;
    }
    for (position = 0; count; ++position, --count)
      edge(destination, position, shade(image, source, x++));
  }
  lease->prefix[6] = saved_child;
  return AX_OK;
}
