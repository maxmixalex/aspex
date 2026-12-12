#ifndef ASPEX_TEXT_SERVICES_H
#define ASPEX_TEXT_SERVICES_H
#include "aspex_text_service.h"

/* Private backend. Glyph rows form one continuous MSB-first 1bpp bitstream;
 * there is no per-row padding. Glyphs/font metadata are immutable. begin/end
 * borrow and restore foreground graphics state; no yield or retained callback.
 * A failing begin must leave state unchanged. pixel cannot fail or reenter. */
struct ax_text_glyph {
  const ax_u8* bits;
  ax_u32 bytes, width, height, advance;
  ax_i32 left, top;
};
struct ax_text_backend {
  void* context;
  ax_u32 canvas_width, canvas_height;
  ax_status (*font_info)(void*, ax_u32, struct ax_text_font_info*);
  ax_status (*glyph)(void*, ax_u32, ax_u32, struct ax_text_glyph*);
  ax_status (*begin)(void*);
  void (*pixel)(void*, ax_i32, ax_i32, ax_u32);
  void (*end)(void*);
};
ax_status ax_text_font_info(const struct ax_text_backend*, ax_u32, struct ax_text_font_info*);
ax_status ax_text_measure(const struct ax_text_backend*, const char*, ax_u32,
                          const struct ax_text_style*, ax_u32, struct ax_text_metrics*);
ax_status ax_text_draw(const struct ax_text_backend*, const char*, ax_u32,
                       const struct ax_text_style*, const struct ax_text_rect*,
                       struct ax_text_metrics*);
#endif
