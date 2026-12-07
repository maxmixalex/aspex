#ifndef ASPEX_GRAPHICS_SERVICE_H
#define ASPEX_GRAPHICS_SERVICE_H
#include "aspex.h"

/* Optional service table, independent of the ax_api prefix. The broker supplies
 * the borrowed context with this table; it is not a surface or framebuffer.
 * Every call is synchronous on the original UI thread, within that invocation.
 * No source or result pointer is retained after return. The caller supplies
 * accessible input/output memory; bounds checks are not address isolation. */
#define AX_GRAPHICS_VERSION 1u
#define AX_GRAPHICS_GRAY8 1u
#define AX_GRAPHICS_MONO1_MSB 2u
#define AX_GRAPHICS_FORMAT_GRAY8 (1u << AX_GRAPHICS_GRAY8)
#define AX_GRAPHICS_FORMAT_MONO1 (1u << AX_GRAPHICS_MONO1_MSB)
#define AX_GRAPHICS_MAPPING_STOCK_332 1u

struct ax_graphics_image {
  const ax_u8* pixels;
  ax_u32 bytes, stride, width, height, format;
};
struct ax_graphics_rectangle {
  ax_i32 x, y;
  ax_u32 width, height;
};
struct ax_graphics_blit {
  ax_u32 size;
  struct ax_graphics_image image;
  struct ax_graphics_rectangle source;
  ax_i32 destination_x, destination_y;
  ax_u32 flags; /* Version 1 requires zero: opaque copy, no blending/dither. */
};
struct ax_graphics_info {
  ax_u32 size, version, width, height, source_formats, mapping;
  /* precision_bits[n] is the logical storage precision at destination x%3==n. */
  ax_u32 logical_shade_max, pixels_per_group, precision_bits[3];
};
struct ax_graphics_api {
  ax_u32 size, version;
  ax_status (*describe)(void* context, struct ax_graphics_info*);
  ax_status (*submit)(void* context, const struct ax_graphics_blit*);
};
#if defined(__SIZEOF_POINTER__) && __SIZEOF_POINTER__ == 4
#ifdef __cplusplus
#define AX_GRAPHICS_ASSERT static_assert
#else
#define AX_GRAPHICS_ASSERT _Static_assert
#endif
AX_GRAPHICS_ASSERT(sizeof(struct ax_graphics_image) == 24, "graphics image ABI");
AX_GRAPHICS_ASSERT(sizeof(struct ax_graphics_rectangle) == 16, "graphics ROI ABI");
AX_GRAPHICS_ASSERT(sizeof(struct ax_graphics_blit) == 56, "graphics submission ABI");
AX_GRAPHICS_ASSERT(sizeof(struct ax_graphics_info) == 44, "graphics description ABI");
AX_GRAPHICS_ASSERT(sizeof(struct ax_graphics_api) == 16, "graphics table ABI");
#undef AX_GRAPHICS_ASSERT
#endif

/* Inputs: Gray8 is 0 white..255 black; Mono1 is MSB-first, 1 black. Gray8
 * quantizes to round(value*7/255), then uses the original positional packing.
 * At destination x%3==2 the low shade bit is discarded: readback shades are
 * 0,2,4,6. The other two positions preserve all three logical bits.
 * This does not describe LCD physical gray levels. The ordinary drawable
 * surface is 256x127; a physical 256x128 panel is a different property.
 *
 * The image must be nonempty, dimensions <= INT32_MAX, stride >= row bytes,
 * and its checked last-row extent <= bytes. Source/destination rectangles are
 * clipped together. Empty clipped transfers succeed without borrowing G0.
 * Source overlap with any part of the borrowed pixel span or surface prefix
 * is rejected. No destination pointer is accepted from the application.
 * Initialize request.size and info.size to their structure sizes. A failed
 * describe does not modify info. An unavailable ordinary G0 returns
 * AX_E_UNAVAILABLE; an owner suspended by a child scope returns AX_E_BUSY.
 * submit is not a redraw, flush, DMA operation, or transactional update. */
#endif
