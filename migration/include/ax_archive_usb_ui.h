/* SPDX-License-Identifier: MIT. Optional archive-helper presentation. */
#ifndef ASPEX_ARCHIVE_USB_UI_H
#define ASPEX_ARCHIVE_USB_UI_H
#include "aspex.h"
#include "ax_storage_view.h"
#include "text_services.h"

/* Only copied small-font glyphs live here. No original font/image pointer,
 * allocator, pager or text-service callback survives prepare(). The helper
 * owns this fixed, bounded object until synchronous transfer returns. */
#define AX_ARCHIVE_USB_GLYPHS 112u
struct ax_archive_usb_glyph {
  ax_u32 scalar;
  ax_u8 width, height, advance;
  signed char left, top;
  ax_u8 bits[24];
};
struct ax_archive_usb_ui {
  const struct ax_api* api;
  void* surface;
  ax_status (*present)(void*);
  void* display_context;
  ax_u32 language, count, line_height, prepared;
  ax_status status;
  struct ax_archive_usb_glyph glyphs[AX_ARCHIVE_USB_GLYPHS];
};

/* Called before archive/USB ownership begins. A missing/malformed font falls
 * back to complete resident English labels, never partial Chinese. The source
 * backend is borrowed only here; callers can discard it after this returns. */
ax_status ax_archive_usb_prepare(struct ax_archive_usb_ui*, const struct ax_api*, void* surface,
                                 ax_u32 language, const struct ax_text_backend* source);
void ax_archive_usb_draw(void*, const struct ax_storage_view*);
#endif
