/* SPDX-License-Identifier: MIT. Optional libraries belong to this AXF. */
#include "aspex_sdk.h"
#include "aspex_text.h"
#include "aspex_unicode.h"
#include "ax_mathui.h"
#include "ax_softgfx.h"
#include <string.h>

static uint8_t pixels[96 * 24];
static struct axm_node nodes[16];
static struct axm_box boxes[16];
static uint8_t workspace[16];

struct painter_context {
  const struct ax_api* api;
  void* surface;
};

static void text(void* context, int32_t x, int32_t baseline, const char* value, size_t length) {
  const struct painter_context* painter = context;
  char terminated[32];
  if (length >= sizeof(terminated))
    return;
  for (size_t i = 0; i < length; ++i)
    terminated[i] = value[i];
  terminated[length] = 0;
  aspex_draw_text(painter->api, painter->surface, x, baseline - 7, terminated, 7);
}

static void line(void* context, int32_t x, int32_t y, int32_t x2, int32_t y2) {
  const struct painter_context* painter = context;
  painter->api->line(painter->surface, x, y, x2, y2, 7);
}

static int unicode_roundtrip(void) {
  const char mixed[] = "Aspex \xe4\xb8\xad\xe6\x96\x87 \xf0\x9f\x93\x81";
  ax_u16 utf16[32];
  char restored[sizeof(mixed)];
  ax_u32 units = 0, bytes = 0;
  return aspex_utf8_to_utf16(mixed, sizeof(mixed) - 1, utf16, 32, &units) == AX_OK &&
         aspex_utf16_to_utf8(utf16, units, restored, sizeof(restored), &bytes) == AX_OK &&
         bytes == sizeof(mixed) - 1 && !memcmp(mixed, restored, bytes);
}

static int example(struct axm_tree* tree, unsigned page) {
  static const enum axm_kind kind[] = {AXM_FRACTION, AXM_POWER,    AXM_ROOT,
                                       AXM_MATRIX2,  AXM_INTEGRAL, AXM_SUM};
  static const char* const values[][4] = {{"1", "x+1", "", ""},   {"x", "2", "", ""},
                                          {"x+1", "", "", ""},    {"1", "2", "3", "4"},
                                          {"x^2", "0", "1", "x"}, {"n", "1", "9", "n"}};
  if (axm_init(tree, nodes, 16) != AXM_OK || axm_wrap(tree, kind[page]) != AXM_OK)
    return 0;
  for (unsigned child = 0; child < 4; ++child) {
    uint16_t id = nodes[tree->root].child[child];
    if (id == AXM_NONE)
      continue;
    if (axm_select(tree, id, 0) != AXM_OK)
      return 0;
    for (const char* p = values[page][child]; *p; ++p)
      if (axm_insert(tree, *p) != AXM_OK)
        return 0;
  }
  return axm_layout(tree, boxes, 16, workspace, sizeof(workspace), NULL, NULL) == AXM_OK;
}

static int draw(struct painter_context* painter, unsigned page) {
  const struct ax_api* api = painter->api;
  void* surface = painter->surface;
  for (ax_i32 y = 0; y < 127; ++y)
    api->line(surface, 0, y, 255, y, 0);
  aspex_draw_text(api, surface, 5, 4, "OPTIONAL SDK LIBRARIES", 7);
  aspex_draw_text(api, surface, 5, 16, "UTF-8 / UTF-16 ROUND TRIP: PASS", 7);

  struct axg_image image = {pixels, sizeof(pixels), 96, 96, 24, AXG_GRAY8};
  for (int32_t x = 0; x < 96; ++x)
    if (axg_fill(&image, (struct axg_rect){x, 0, 1, 24}, (uint8_t)(x * 255 / 95)) != AXG_OK)
      return 0;
  if (axg_text(&image, 2, 8, "Gray8 image", 11, 255) != AXG_OK)
    return 0;
  /* ABI 1.7 adapter: merge equal logical shades into horizontal lines.
   * This is not a hardware Gray8 mode or a graphics performance benchmark. */
  for (ax_i32 y = 0; y < 24; ++y) {
    ax_i32 start = 0;
    while (start < 96) {
      ax_u32 shade = (ax_u32)pixels[y * 96 + start] * 7 / 255;
      ax_i32 end = start + 1;
      while (end < 96 && (ax_u32)pixels[y * 96 + end] * 7 / 255 == shade)
        ++end;
      api->line(surface, 5 + start, 29 + y, 4 + end, 29 + y, shade);
      start = end;
    }
  }
  aspex_draw_text(api, surface, 111, 33, "LOGICAL PIXELS", 7);
  aspex_draw_text(api, surface, 111, 44, "STOCK DISPLAY", 7);
  struct axm_tree tree;
  if (!example(&tree, page))
    return 0;
  const struct axm_painter callbacks = {painter, text, line};
  const struct axm_box* box = &boxes[tree.root];
  if (axm_render(&tree, boxes, (256 - box->width) / 2, 83, &callbacks) != AXM_OK)
    return 0;
  aspex_draw_text(api, surface, 5, 116, "F1 NEXT TEMPLATE       F6 EXIT", 7);
  return 1;
}

int main(void) {
  const struct ax_api* api = aspex_api();
  struct painter_context painter = {api, api->managed_surface(api->context)};
  if (!painter.surface || !unicode_roundtrip())
    return 1;
  unsigned page = 0;
  for (;;) {
    if (!draw(&painter, page))
      return 2;
    for (;;) {
      ax_u32 key = api->key_wait(100);
      if (key == AX_KEY_F6 || key == AX_KEY_ON_C)
        return api->managed_redraw(api->context) == AX_OK ? 0 : 3;
      if (key == AX_KEY_F1) {
        page = (page + 1) % 6;
        break;
      }
    }
  }
}
