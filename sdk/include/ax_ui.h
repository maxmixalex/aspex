/* SPDX-License-Identifier: MIT. Optional application-side LCD controls. */
#ifndef AX_UI_H
#define AX_UI_H
#include "aspex.h"
#include "aspex_lcd.h"
#ifdef __cplusplus
extern "C" {
#endif

#define AXUI_ENGLISH 1u
#define AXUI_CHINESE 2u
struct ax_text_service;
/* Caller-owned, no heap, framebuffer, event loop or resident registration.
 * The borrowed surface and service context must belong to the current app.
 * With original fonts, language follows the invocation's effective Shell UI
 * preference when available, otherwise the original OS language. Callers may
 * set language explicitly. ASCII fallback always uses English labels. */
struct axui {
  const struct ax_api* api;
  void* surface;
  const struct ax_text_service* text;
  void* text_context;
  ax_u32 line_height, language;
  ax_status status;
};
ax_status axui_init(struct axui*, const struct ax_api*, void* borrowed_surface);
const char* axui_label(const struct axui*, const char* english, const char* chinese);
/* Rectangles clip to 256x127. Text is one bounded UTF-8 line (<=255 scalars,
 * <=1020 bytes); native fonts use measured ellipsis, fallback uses 6x7 cells.
 * Unexpected drawing errors latch in status; the caller decides when to exit.
 * Helpers only draw: use the public display service before waiting for input. */
void axui_fill(struct axui*, ax_i32 x, ax_i32 y, ax_u32 width, ax_u32 height, ax_u32 shade);
void axui_text(struct axui*, ax_i32 x, ax_i32 y, ax_u32 width, const char*, ax_u32 shade);
void axui_header(struct axui*, const char* title);
void axui_begin(struct axui*, const char* title);
void axui_section(struct axui*, ax_i32 y, const char* label);
void axui_row(struct axui*, ax_i32 y, const char* label, const char* value, int selected);
/* A zero total draws an empty outline; no invented percentage. */
void axui_progress(struct axui*, ax_i32 y, ax_u32 completed, ax_u32 total);
void axui_softkeys(struct axui*, const char* const labels[6]);

#ifdef __cplusplus
}
#endif
#endif
