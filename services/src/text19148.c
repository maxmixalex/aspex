#include "text19148.h"
#include "stock19148_profile.h"
#include "lcd19148.h"

static const ax_u8* span(const struct ax_text19148_image* image, ax_u32 address, ax_u32 bytes) {
  if (address < image->base)
    return 0;
  ax_u32 offset = address - image->base;
  return offset <= image->bytes && bytes <= image->bytes - offset ? image->data + offset : 0;
}

static ax_u32 le32(const ax_u8* data) {
  return (ax_u32)data[0] | ((ax_u32)data[1] << 8) | ((ax_u32)data[2] << 16) |
         ((ax_u32)data[3] << 24);
}

static ax_status font_header(const struct ax_text19148_image* image, ax_u32 font,
                             const ax_u8** header) {
  if (font < 1u || font > 2u)
    return AX_E_ARGUMENT;
  *header = span(image, image->font[font - 1u], 8u + 256u * 4u);
  if (!*header || !(*header)[0] || (*header)[0] > 31u || (*header)[1] > (*header)[0])
    return AX_E_FIRMWARE;
  return AX_OK;
}

static ax_status font_info(void* opaque, ax_u32 font, struct ax_text_font_info* out) {
  const struct ax_text19148_context* context = opaque;
  const ax_u8* header;
  ax_status status = font_header(&context->image, font, &header);
  if (status != AX_OK)
    return status;
  *out = (struct ax_text_font_info){sizeof(*out), font, header[0], header[1]};
  return AX_OK;
}

static ax_status glyph(void* opaque, ax_u32 font, ax_u32 scalar, struct ax_text_glyph* out) {
  const struct ax_text19148_context* context = opaque;
  const struct ax_text19148_image* image = &context->image;
  const ax_u8* header;
  ax_status status = font_header(image, font, &header);
  if (status != AX_OK)
    return status;
  if (scalar > 0xFFFFu || (scalar >= 0xD800u && scalar <= 0xDFFFu))
    return AX_E_NOT_FOUND;
  ax_u32 page_address = le32(header + 8u + (scalar >> 8) * 4u);
  if (!page_address)
    return AX_E_NOT_FOUND;
  const ax_u8* page = span(image, page_address, 5u);
  if (!page || page[4] < 1u || page[4] > 16u)
    return AX_E_FIRMWARE;
  ax_u32 position = (scalar & 255u) * page[4];
  ax_u32 byte_offset = 5u + position / 8u;
  ax_u32 packed_bytes = ((position & 7u) + page[4] + 7u) / 8u;
  if (page_address > 0xFFFFFFFFu - byte_offset)
    return AX_E_FIRMWARE;
  const ax_u8* packed = span(image, page_address + byte_offset, packed_bytes);
  if (!packed)
    return AX_E_FIRMWARE;
  ax_u32 value = 0;
  for (ax_u32 index = 0; index < packed_bytes; ++index)
    value |= (ax_u32)packed[index] << (index * 8u);
  ax_u32 offset = (value >> (position & 7u)) & ((1u << page[4]) - 1u);
  if (!offset)
    return AX_E_NOT_FOUND;
  ax_u32 data_address = le32(page);
  if (data_address > 0xFFFFFFFFu - (offset - 1u))
    return AX_E_FIRMWARE;
  data_address += offset - 1u;
  const ax_u8* data = span(image, data_address, 3u);
  if (!data)
    return AX_E_FIRMWARE;
  ax_u32 metrics = (ax_u32)data[0] | ((ax_u32)data[1] << 8) | ((ax_u32)data[2] << 16);
  ax_u32 width = metrics & 31u, height = (metrics >> 5) & 31u;
  ax_u32 bytes = (width * height + 7u) / 8u;
  data = span(image, data_address, 3u + bytes);
  if (!data)
    return AX_E_FIRMWARE;
  *out = (struct ax_text_glyph){data + 3u,
                                bytes,
                                width,
                                height,
                                metrics >> 19,
                                (ax_i32)((metrics >> 10) & 31u) - 2,
                                (ax_i32)header[1] + 4 - (ax_i32)((metrics >> 15) & 15u) -
                                    (ax_i32)height};
  return AX_OK;
}

static ax_status begin(void* opaque) {
  struct ax_text19148_context* context = opaque;
  if (context->active)
    return AX_E_BUSY;
  ax_u32* surface = context->surface;
  if (!surface || !context->stock_pixel)
    return AX_E_UNAVAILABLE;
  /* Valid extent comes from the private broker contract, not these fields. */
  if (surface[0] || surface[1] || surface[5] || surface[2] != AX19148_G0_WIDTH ||
      surface[3] != AX19148_G0_HEIGHT || !surface[4] || surface[9] != AX19148_G0_STRIDE ||
      surface[11] != AX19148_G0_VTABLE)
    return AX_E_FIRMWARE;
  context->saved_child = surface[6];
  surface[6] = 0;
  context->active = 1;
  return AX_OK;
}

static void pixel(void* opaque, ax_i32 x, ax_i32 y, ax_u32 shade) {
  struct ax_text19148_context* context = opaque;
  context->stock_pixel(context->surface, x, y, ax_lcd19148_shade(shade));
}

static void end(void* opaque) {
  struct ax_text19148_context* context = opaque;
  if (context->active) {
    context->surface[6] = context->saved_child;
    context->active = 0;
  }
}

ax_status ax_text19148_init(struct ax_text19148_context* context,
                            const struct ax_text19148_image* image, ax_u32* surface,
                            void (*stock_pixel)(void*, ax_i32, ax_i32, ax_u32)) {
  if (!context || !image || !image->data || !image->bytes ||
      image->bytes - 1u > 0xFFFFFFFFu - image->base)
    return AX_E_ARGUMENT;
  context->image = *image;
  context->surface = surface;
  context->stock_pixel = stock_pixel;
  context->active = 0;
  context->saved_child = 0;
  context->backend = (struct ax_text_backend){
      context, AX19148_G0_WIDTH, AX19148_G0_HEIGHT, font_info, glyph, begin, pixel, end};
  return AX_OK;
}

ax_status ax_text19148_target(struct ax_text19148_context* context, ax_u32* surface) {
#ifdef __arm__
  /* Data and code remain in the verified original image. The image builder
   * pins its SHA256; these constants do not establish another firmware ABI.
   * HVMI: 7ffc5ddfa8990b8e282c660f5dd42f14eb00a956493e29a99a7d8493e0d0d602. */
  const struct ax_text19148_image image = {
      (const ax_u8*)0x000E8000u, 0x000E8000u, 6096304u, {0x00593BA4u, 0x00604C08u}};
  return ax_text19148_init(context, &image, surface,
                           (void (*)(void*, ax_i32, ax_i32, ax_u32))AX19148_PIXEL);
#else
  (void)context;
  (void)surface;
  return AX_E_UNAVAILABLE;
#endif
}
