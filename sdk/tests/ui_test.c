/* SPDX-License-Identifier: MIT. Public LCD contract; no original-OS claim. */
#include "ax_ui.h"
#include "aspex_services.h"
#include "aspex_text_service.h"
#include <assert.h>
#include <limits.h>
#include <stdio.h>
#include <string.h>

static unsigned char pixels[127][256];
static unsigned draws, measured, native, invalid, fail_draw, token;
static struct ax_text_rect last_rect;
static ax_u32 last_bytes;
static void pixel(void* surface, ax_i32 x, ax_i32 y, ax_u32 shade) {
  assert(surface == pixels && x >= 0 && x < 256 && y >= 0 && y < 127 && shade <= 7);
  assert(shade == AX_LCD_WHITE || shade == AX_LCD_LIGHT || shade == AX_LCD_DARK ||
         shade == AX_LCD_BLACK);
  pixels[y][x] = (unsigned char)shade;
  ++draws;
}
static void line(void* surface, ax_i32 x, ax_i32 y, ax_i32 right, ax_i32 bottom, ax_u32 shade) {
  assert(y == bottom && x <= right);
  for (; x <= right; ++x)
    pixel(surface, x, y, shade);
}
static ax_status font(void* context, ax_u32 id, struct ax_text_font_info* out) {
  assert(context == &token && id == AX_TEXT_FONT_SMALL && out->size == sizeof(*out));
  *out = (struct ax_text_font_info){sizeof(*out), id, invalid == 2 ? 16 : 12, 9};
  return AX_OK;
}
static ax_status language(void* context, struct ax_text_language_info* out) {
  assert(context == &token && out->size == sizeof(*out));
  *out = (struct ax_text_language_info){sizeof(*out), "zh-Hans"};
  return AX_OK;
}
static ax_status measure(void* context, const char* text, ax_u32 bytes,
                         const struct ax_text_style* style, ax_u32 width,
                         struct ax_text_metrics* out) {
  assert(context == &token && text && bytes <= AX_TEXT_MAX_BYTES && width);
  assert(style->font == AX_TEXT_FONT_SMALL && out->size == sizeof(*out));
  *out = (struct ax_text_metrics){.size = sizeof(*out), .advance = bytes * 6u};
  ++measured;
  return AX_OK;
}
static ax_status draw(void* context, const char* text, ax_u32 bytes,
                      const struct ax_text_style* style, const struct ax_text_rect* rect,
                      struct ax_text_metrics* out) {
  assert(context == &token && text && bytes <= AX_TEXT_MAX_BYTES && out->size == sizeof(*out));
  assert(style->font == AX_TEXT_FONT_SMALL && style->flags == AX_TEXT_ELLIPSIS);
  assert(rect->x >= 0 && rect->y >= 0 && rect->width && rect->height &&
         rect->x + rect->width <= 256 && rect->y + rect->height <= 127);
  last_rect = *rect;
  last_bytes = bytes;
  ++draws;
  return fail_draw ? AX_E_IO : AX_OK;
}
static struct ax_text_service fonts = {sizeof(fonts), AX_TEXT_VERSION, font, measure,
                                       draw,          language};
static ax_status query(void* context, ax_u32 id, ax_u32 version, struct ax_service* out) {
  assert(context == &token && id == AX_SERVICE_TEXT && version == 1);
  if (!native)
    return AX_E_UNAVAILABLE;
  *out = (struct ax_service){sizeof(*out),  id,     version, AX_SERVICE_UI_THREAD,
                             sizeof(fonts), &fonts, context};
  if (invalid == 1)
    out->table_bytes = 4;
  return AX_OK;
}
int main(void) {
  struct ax_api api = {.magic = AX_API_MAGIC,
                       .major = 1,
                       .minor = 8,
                       .size = sizeof(api),
                       .capabilities = AX_CAP_SYSTEM_SERVICES,
                       .context = &token,
                       .pixel = pixel,
                       .line = line,
                       .query_service = query};
  struct axui ui;
  assert(axui_init(&ui, &api, pixels) == AX_OK && !ui.text && ui.line_height == 7);
  assert(!strcmp(axui_label(&ui, "Files", "文件"), "Files"));
  axui_begin(&ui, "Test");
  assert(pixels[0][0] == 7 && pixels[126][255] == 0);
  axui_fill(&ui, INT_MIN, INT_MIN, UINT_MAX, UINT_MAX, 2);
  for (unsigned y = 0; y < 127; ++y)
    for (unsigned x = 0; x < 256; ++x)
      assert(pixels[y][x] == 2);
  axui_fill(&ui, INT_MAX, INT_MAX, UINT_MAX, UINT_MAX, 7);
  assert(pixels[126][255] == 2);
  axui_progress(&ui, 30, UINT_MAX / 2u, UINT_MAX);
  unsigned filled = 0;
  for (unsigned x = 7; x < 249; ++x)
    filled += pixels[32][x] == AX_LCD_DARK;
  assert(filled == 120);
  axui_progress(&ui, 30, 7, 0);
  assert(pixels[32][7] == 0 && pixels[30][5] == AX_LCD_DARK);
  axui_begin(&ui, "Test");
  const char* const keys[6] = {"Open", "", "", "", "", "Exit"};
  axui_softkeys(&ui, keys);
  assert(pixels[115][1] == 7 && pixels[115][43] == 0 && pixels[115][214] == 7);
  axui_row(&ui, 40, "Name", "Value", 1);
  assert(pixels[39][1] == AX_LCD_DARK && pixels[52][254] == AX_LCD_DARK);
  axui_text(&ui, 250, 120, UINT_MAX, "abcdef", 7);
  axui_text(&ui, 0, 100, 256, "\xf0\x9f\x98\x80", 7);
  assert(ui.status == AX_OK);
  char long_text[257];
  /* The exact local array extent deliberately exercises the text limit. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(long_text, 'a', sizeof(long_text));
  long_text[256] = 0;
  axui_text(&ui, 0, 0, 256, long_text, 7);
  assert(ui.status == AX_E_RANGE);
  native = 1;
  assert(axui_init(&ui, &api, pixels) == AX_OK && ui.text && ui.language == AXUI_CHINESE);
  assert(!strcmp(axui_label(&ui, "Files", "文件"), "文件"));
  axui_text(&ui, 240, 123, UINT_MAX, "文件", 7);
  assert(last_bytes == 6 && last_rect.width == 16 && last_rect.height == 4);
  axui_row(&ui, 40, "Name", "Value", 0);
  assert(measured && last_rect.x == 220 && last_rect.width == 30);
  fail_draw = 1;
  axui_text(&ui, 0, 0, 256, "Failed", 7);
  assert(ui.status == AX_E_IO);
  unsigned before = draws;
  axui_begin(&ui, "No partial follow-up");
  assert(draws == before);
  fail_draw = 0;
  for (invalid = 1; invalid <= 2; ++invalid)
    assert(axui_init(&ui, &api, pixels) == AX_OK && !ui.text);
  assert(axui_init(NULL, &api, pixels) == AX_E_ARGUMENT);
  assert(axui_init(&ui, &api, NULL) == AX_E_ARGUMENT);
  puts("LCD clipping, selection, exact capacity, UTF-8 bounds and optional native fonts passed");
}
