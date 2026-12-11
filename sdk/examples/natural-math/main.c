/* SPDX-License-Identifier: MIT. Optional editor only: no CAS engine. */
#include "aspex_sdk.h"
#include "aspex_display.h"
#include "ax_mathedit.h"
#include "ax_softgfx.h"
#include "ax_ui.h"
#include <string.h>
static uint8_t pixels[32u * 127u];
static struct axg_image pane = {pixels + 24u * 32u + 1u, 32u * 72u - 1u, 32, 240, 72, AXG_MONO1};
static const char* samples[] = {"(x^2+1)/(sqrt(3)+2)",
                                "d(x^3,x,2)",
                                "defint(sin(x),x,0,pi)",
                                "sum(k^2,k,1,10)",
                                "product(k,k,1,9)",
                                "limit(sin(x)/x,x,0)",
                                "((1,222),(10000,2))",
                                "system(eq(x+y,3),eq(x-y,1))",
                                "root(theta,3)",
                                "complex(1,2)",
                                "vector(7)",
                                "matrix(vector(1,2,3))",
                                "list(1,vector(2),\"label\")"};
static void* take(void* context, size_t bytes) {
  const struct ax_api* api = context;
  return bytes > UINT32_MAX ? NULL : api->mem_alloc(api->context, (ax_u32)bytes);
}
static void drop(void* context, void* allocation) {
  const struct ax_api* api = context;
  (void)api->mem_free(api->context, allocation);
}
static int finish(const struct ax_api* api, int status) {
  ax_status restored = api->managed_redraw(api->context);
  return status ? status : restored ? 5 : 0;
}
static void text(void* context, int32_t x, int32_t baseline, const char* value, size_t length) {
  (void)context;
  (void)axg_text(&pane, x, baseline - 7, value, length, 255);
}
static void line(void* context, int32_t x, int32_t y, int32_t xx, int32_t yy) {
  (void)context;
  int32_t dx = xx - x, dy = yy - y, nx = dx < 0 ? -dx : dx, ny = dy < 0 ? -dy : dy,
          steps = nx > ny ? nx : ny;
  if (!steps) {
    (void)axg_pixel(&pane, x, y, 255);
    return;
  }
  for (int32_t i = 0; i <= steps; ++i)
    (void)axg_pixel(&pane, x + (int32_t)((int64_t)dx * i / steps),
                    y + (int32_t)((int64_t)dy * i / steps), 255);
}
int main(void) {
  const struct ax_api* api = aspex_api();
  void* surface = api->managed_surface(api->context);
  if (!surface)
    return 1;
  if (!api->mem_alloc || !api->mem_free)
    return finish(api, 1);
  struct axui ui;
  if (axui_init(&ui, api, surface))
    return finish(api, 2);
  struct axme_allocator memory = {(void*)api, take, drop};
  struct axme_editor editor;
  if (axme_init(&editor, &memory, 32, 256))
    return finish(api, 3);
  axme_history_limit(&editor, 1);
  unsigned sample = 0;
  int rc = axme_load(&editor, samples[0], strlen(samples[0]), 0);
  const char* status = "Arrows move through fields";
  while (rc >= 0) {
    for (size_t i = 0; i < sizeof(pixels); ++i)
      pixels[i] = 0;
    rc = axme_scroll(&editor, 240, 72);
    if (rc)
      break;
    /* The editor follows the caret. A complete expression that fits the pane
     * should remain visible even when its numerator is above baseline zero. */
    const struct axm_box* root = &editor.boxes[editor.tree.root];
    if (root->width <= 236)
      editor.scroll_x = -2;
    if (root->ascent + root->descent <= 68)
      editor.scroll_y = -root->ascent - 2;
    struct axm_painter painter = {NULL, text, line};
    rc = axme_render(&editor, -editor.scroll_x, -editor.scroll_y, &painter);
    if (rc)
      break;
    int32_t x, y;
    if (!axme_cursor_position(&editor, &x, &y))
      line(NULL, x - editor.scroll_x, y - 7 - editor.scroll_y, x - editor.scroll_x,
           y + 1 - editor.scroll_y);
    for (unsigned yy = 0; yy < 127; ++yy)
      for (unsigned xx = 0; xx < 256; ++xx)
        api->pixel(surface, (ax_i32)xx, (ax_i32)yy,
                   pixels[yy * 32 + xx / 8] & (0x80u >> (xx % 8)) ? 7 : 0);
    axui_header(&ui, "Natural math SDK");
    axui_text(&ui, 4, 101, 248, status, 7);
    const char* keys[6] = {"Next", "Root", "Square", "Undo", "Redo", "Exit"};
    axui_softkeys(&ui, keys);
    if (ui.status) {
      rc = ui.status;
      break;
    }
    ax_status presented = aspex_display_present(api);
    if (presented != AX_OK && presented != AX_E_UNAVAILABLE) {
      rc = presented;
      break;
    }
    ax_u32 key;
    do {
      key = api->key_wait(100);
    } while (key == AX_KEY_NONE || key == AX_KEY_INTERNAL);
    if (key == AX_KEY_F6 || key == AX_KEY_ON_C)
      break;
    if (key == AX_KEY_F1) {
      sample = (sample + 1) % (sizeof(samples) / sizeof(*samples));
      rc = axme_load(&editor, samples[sample], strlen(samples[sample]), 0);
    } else if (key == AX_KEY_F2)
      rc = axme_wrap(&editor, AXM_ROOT);
    else if (key == AX_KEY_F3)
      rc = axme_power(&editor, "2");
    else if (key == AX_KEY_F4)
      rc = axme_undo(&editor);
    else if (key == AX_KEY_F5)
      rc = axme_redo(&editor);
    else if (key == AX_KEY_LEFT || key == AX_KEY_RIGHT || key == AX_KEY_UP || key == AX_KEY_DOWN)
      rc = axme_move(&editor, key == AX_KEY_LEFT    ? AXM_LEFT
                              : key == AX_KEY_RIGHT ? AXM_RIGHT
                              : key == AX_KEY_UP    ? AXM_UP
                                                    : AXM_DOWN);
    status = rc < 0 ? "Action unavailable; input preserved" : "Arrows move through fields";
    rc = 0;
  }
  axme_destroy(&editor);
  return finish(api, rc < 0 ? 4 : 0);
}
