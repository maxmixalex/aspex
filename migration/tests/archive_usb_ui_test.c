/* Synthetic font/canvas contracts. These are not original-LCD evidence. */
#include "ax_archive_usb_ui.h"
#include "aspex_display.h"
#include "ax_ui.h"
#include "ax_decimal.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static ax_u8 canvas[127][256];
static unsigned font_calls, glyph_calls, queries, presents, pixels, lines;
static ax_u32 display_flags;
static int sealed, fault;
static ax_u8* borrowed_bits;
static void pixel(void* surface, ax_i32 x, ax_i32 y, ax_u32 shade) {
  assert(surface == canvas && x >= 0 && x < 256 && y >= 0 && y < 127 && shade <= 7);
  canvas[y][x] = (ax_u8)shade;
  pixels++;
}
static void line(void* surface, ax_i32 x, ax_i32 y, ax_i32 right, ax_i32 bottom, ax_u32 shade) {
  assert(surface == canvas && x >= 0 && right < 256 && x <= right && y == bottom && y >= 0 &&
         y < 127 && shade <= 7);
  for (; x <= right; ++x)
    canvas[y][x] = (ax_u8)shade;
  lines++;
}
static ax_status present(void* context) {
  assert(context == canvas);
  presents++;
  return AX_OK;
}
static const struct ax_display_api display = {sizeof(display), present};
static ax_status query(void* context, ax_u32 id, ax_u32 version, struct ax_service* out) {
  assert(!sealed && context == canvas && id == AX_SERVICE_DISPLAY && version == AX_DISPLAY_VERSION);
  queries++;
  *out = (struct ax_service){sizeof(*out),    id,       version, display_flags,
                             sizeof(display), &display, canvas};
  return AX_OK;
}
static const struct ax_api api = {.magic = AX_API_MAGIC,
                                  .size = sizeof(api),
                                  .major = 1,
                                  .minor = 8,
                                  .context = canvas,
                                  .capabilities = AX_CAP_SYSTEM_SERVICES,
                                  .pixel = pixel,
                                  .line = line,
                                  .query_service = query};
static ax_status font(void* context, ax_u32 id, struct ax_text_font_info* out) {
  assert(!sealed && context == &fault && id == AX_TEXT_FONT_SMALL);
  font_calls++;
  *out = (struct ax_text_font_info){sizeof(*out), id, fault == 1 ? 13 : 11, 9};
  return fault == 2 ? AX_E_IO : AX_OK;
}
static ax_status glyph(void* context, ax_u32 id, ax_u32 scalar, struct ax_text_glyph* out) {
  assert(!sealed && context == &fault && id == AX_TEXT_FONT_SMALL && borrowed_bits);
  glyph_calls++;
  ax_u32 width = scalar >= 0x100 ? 10u : 5u;
  *out = (struct ax_text_glyph){borrowed_bits, 24, width, 9, width + 1u, 0, 1};
  if (scalar == 0xff1fu) {
    /* The verified original full-width question mark has a positive bearing. */
    out->width = 4;
    out->left = 3;
    out->advance = 12;
  }
  if (fault == 3 && glyph_calls > 8)
    return AX_E_NOT_FOUND;
  if (fault == 4)
    out->width = 17;
  if (fault == 5)
    out->height = 13;
  if (fault == 6)
    out->top = -1;
  if (fault == 7)
    out->bits = 0;
  if (fault == 8)
    out->bytes = 1;
  if (fault == 9 && scalar >= '0' && scalar <= '9')
    out->advance = 11;
  if (fault == 10)
    out->left = 17;
  return AX_OK;
}
static const struct ax_text_backend source = {.context = &fault, .font_info = font, .glyph = glyph};
static void setup(void) {
  sealed = fault = 0;
  font_calls = glyph_calls = queries = presents = pixels = lines = 0;
  display_flags = AX_SERVICE_UI_THREAD | AX_SERVICE_EXPERIMENTAL;
  borrowed_bits = malloc(24);
  assert(borrowed_bits);
  for (ax_u32 i = 0; i < 24; ++i)
    borrowed_bits[i] = 0xa5;
  for (ax_u32 y = 0; y < 127; ++y)
    for (ax_u32 x = 0; x < 256; ++x)
      canvas[y][x] = 0x55;
}
static void seal(void) {
  sealed = 1;
  for (ax_u32 i = 0; i < 24; ++i)
    borrowed_bits[i] = 0;
  free(borrowed_bits);
  borrowed_bits = 0;
}
static void draw_all(struct ax_archive_usb_ui* ui) {
  unsigned before_font = font_calls, before_glyph = glyph_calls, before_query = queries;
  struct ax_storage_view view = {sizeof(view), AX_STORAGE_VIEW_USB, AX_STORAGE_VIEW_FULL,
                                 0xffffffffu, 0xffffffffu};
  ax_archive_usb_draw(ui, &view);
  assert(!ui->status && pixels && lines && presents == 1);
  for (ax_u32 flags = 0; flags < 128; ++flags) {
    view.flags = flags;
    view.read_kib = flags;
    view.written_kib = 0xffffffffu - flags;
    ax_archive_usb_draw(ui, &view);
  }
  view.phase = AX_STORAGE_VIEW_CONFIRM;
  view.flags = AX_STORAGE_VIEW_FULL | AX_STORAGE_VIEW_DISCONNECTED;
  ax_archive_usb_draw(ui, &view);
  view.flags = AX_STORAGE_VIEW_FULL;
  ax_archive_usb_draw(ui, &view);
  view.phase = AX_STORAGE_VIEW_FINISH;
  ax_archive_usb_draw(ui, &view);
  assert(!ui->status && presents == 132);
  assert(font_calls == before_font && glyph_calls == before_glyph && queries == before_query);
}
int main(void) {
  const ax_u32 values[] = {0,   1,          9,           10,          11,          99,
                           100, 999999999u, 1000000000u, 2147483647u, 2147483648u, 4294967295u};
  const char* const expected[] = {"0",          "1",          "9",          "10",
                                  "11",         "99",         "100",        "999999999",
                                  "1000000000", "2147483647", "2147483648", "4294967295"};
  for (ax_u32 i = 0; i < sizeof(values) / sizeof(values[0]); ++i) {
    char actual[11];
    ax_u32 count = ax_decimal_u32(actual, values[i]);
    assert(count == strlen(expected[i]) && !strcmp(actual, expected[i]));
  }
  /* The complete optional cache costs at most one 4-KiB page on ARM and host. */
  _Static_assert(sizeof(struct ax_archive_usb_ui) <= 4096, "bounded archive font cache");
  struct ax_archive_usb_ui ui;
  for (ax_u32 language = AXUI_ENGLISH; language <= AXUI_CHINESE; ++language) {
    setup();
    assert(ax_archive_usb_prepare(&ui, &api, canvas, language, &source) == AX_OK);
    assert(ui.prepared && ui.count && ui.language == language && ui.line_height == 11);
    assert(ui.count < AX_ARCHIVE_USB_GLYPHS && font_calls == 1 && queries == 1);
    seal();
    draw_all(&ui);
  }
  for (int failure = 1; failure <= 10; ++failure) {
    setup();
    fault = failure;
    assert(ax_archive_usb_prepare(&ui, &api, canvas, AXUI_CHINESE, &source) == AX_OK);
    assert(ui.prepared && !ui.count && ui.language == AXUI_ENGLISH && ui.line_height == 7);
    seal();
    draw_all(&ui);
  }
  setup();
  assert(ax_archive_usb_prepare(&ui, &api, canvas, AXUI_CHINESE, 0) == AX_OK);
  assert(!ui.count && ui.language == AXUI_ENGLISH && !font_calls && !glyph_calls);
  seal();
  draw_all(&ui);
  const ax_u32 flag_cases[] = {AX_SERVICE_UI_THREAD, 0, AX_SERVICE_EXPERIMENTAL,
                               AX_SERVICE_UI_THREAD | 0x80000000u};
  for (ax_u32 i = 0; i < sizeof(flag_cases) / sizeof(flag_cases[0]); ++i) {
    setup();
    display_flags = flag_cases[i];
    assert(ax_archive_usb_prepare(&ui, &api, canvas, AXUI_ENGLISH, 0) == AX_OK);
    assert((ui.present != 0) == (i == 0));
    seal();
    struct ax_storage_view view = {sizeof(view), AX_STORAGE_VIEW_FINISH, AX_STORAGE_VIEW_FULL, 0,
                                   0};
    ax_archive_usb_draw(&ui, &view);
    assert(!ui.status && presents == (i == 0) && queries == 1);
  }
  assert(ax_archive_usb_prepare(0, &api, canvas, AXUI_ENGLISH, 0) == AX_E_ARGUMENT);
  assert(ax_archive_usb_prepare(&ui, &api, 0, AXUI_ENGLISH, 0) == AX_E_ARGUMENT);
  assert(ax_archive_usb_prepare(&ui, &api, canvas, 99, 0) == AX_E_ARGUMENT);
  puts("Archive cached USB UI: EN/ZH, 1720 view updates, source freed before draw, fallback/bounds "
       "PASS");
  return 0;
}
