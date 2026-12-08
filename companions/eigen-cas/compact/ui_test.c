/* SPDX-License-Identifier: GPL-2.0-or-later. Phase API fixture, not an OS run. */
#include "phase.h"
#include "aspex_display.h"
#include "aspex_services.h"
#include "ax_mathdoc.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static unsigned char raster[127][256];
static ax_u32 keys[32];
static unsigned key_count, key_at, draws, presents, presented_draws, restored, surface_calls;
static int display_error, surface_error, token;
static void* surface(void* context) {
  assert(context == &token);
  ++surface_calls;
  return surface_error ? NULL : raster;
}
static ax_status redraw(void* context) {
  assert(context == &token);
  ++restored;
  return AX_OK;
}
static void line(void* target, ax_i32 left, ax_i32 top, ax_i32 right, ax_i32 bottom, ax_u32 shade) {
  assert(target == raster && left >= 0 && left <= right && right < 256 && top >= 0 &&
         top == bottom && top < 127 && shade <= 7);
  for (ax_i32 x = left; x <= right; ++x)
    raster[top][x] = (unsigned char)(shade ? 0 : 255);
  ++draws;
}
static ax_u32 wait_key(ax_u32 timeout) {
  assert(timeout == 100 && key_at < key_count);
  assert(presents && presented_draws == draws);
  return keys[key_at++];
}
static ax_status present(void* context) {
  assert(context == &token);
  ++presents;
  presented_draws = draws;
  return display_error ? AX_E_IO : AX_OK;
}
static const struct ax_display_api display = {sizeof(display), present};
static ax_status query(void* context, ax_u32 id, ax_u32 version, struct ax_service* out) {
  assert(context == &token && id == AX_SERVICE_DISPLAY && version == 1 &&
         out->size == sizeof(*out));
  *out = (struct ax_service){sizeof(*out),    id,       version, AX_SERVICE_UI_THREAD,
                             sizeof(display), &display, context};
  return AX_OK;
}
static const struct ax_api api = {.magic = AX_API_MAGIC,
                                  .major = 1,
                                  .minor = 8,
                                  .size = sizeof(api),
                                  .capabilities = AX_CAP_SYSTEM_SERVICES,
                                  .context = &token,
                                  .key_wait = wait_key,
                                  .line = line,
                                  .managed_surface = surface,
                                  .managed_redraw = redraw,
                                  .query_service = query};
static int32_t run(struct cas_view* view, const ax_u32* input, unsigned count) {
  assert(count <= sizeof(keys) / sizeof(keys[0]));
  memcpy(keys, input, count * sizeof(*keys));
  key_count = count;
  key_at = 0;
  int32_t result = cas_ui_entry(&api, view);
  assert(key_at == count && !restored);
  return result;
}
static void capture(const char* name) {
  const char* folder = getenv("CAS_UI_CAPTURE_DIR");
  if (!folder)
    return;
  char path[512];
  int length = snprintf(path, sizeof(path), "%s/%s.pgm", folder, name);
  assert(length > 0 && (size_t)length < sizeof(path));
  FILE* output = fopen(path, "wb");
  assert(output);
  static const char header[] = "P5\n256 127\n255\n";
  assert(fwrite(header, 1, sizeof(header) - 1, output) == sizeof(header) - 1);
  assert(fwrite(raster, 1, sizeof(raster), output) == sizeof(raster));
  assert(fclose(output) == 0);
}
static struct cas_view fresh(void) {
  struct cas_view view = {
      .magic = CAS_PHASE_MAGIC, .version = CAS_PHASE_VERSION, .bytes = sizeof(view)};
  const ax_u32 save[] = {AX_KEY_F5};
  assert(run(&view, save, 1) == CAS_UI_SAVE);
  return view;
}
static void natural_view(struct cas_view* view, enum axm_kind kind) {
  struct axm_tree tree;
  assert(!axm_init(&tree, view->math_nodes, CAS_MATH_NODES));
  assert(!axm_insert(&tree, '1') && !axm_wrap(&tree, kind));
  for (unsigned i = 0; i < 4; ++i) {
    uint16_t child = tree.nodes[tree.root].child[i];
    if (child != AXM_NONE && !tree.nodes[child].text[0]) {
      assert(!axm_select(&tree, child, 0));
      assert(!axm_insert(&tree, i == 3 ? 'x' : (char)('2' + i)));
    }
  }
  view->natural = 1;
  view->math_used = tree.used;
  view->math_root = tree.root;
  view->math_selected = tree.selected;
  view->math_cursor = tree.cursor;
  strcpy(view->answer, "1/3+sqrt(2)");
}
int main(void) {
  struct cas_view original = fresh();
  assert(original.initialized && !strcmp(original.expression, "1/3+1/6") && original.cursor == 7);
  const ax_u32 evaluate[] = {AX_KEY_F1}, save[] = {AX_KEY_F5}, exit[] = {AX_KEY_F6};
  assert(run(&original, evaluate, 1) == CAS_UI_EVALUATE);
  assert(original.command_history.count == 1 &&
         !strcmp(original.command_history.entry[0], "1/3+1/6"));
  assert(presented_draws == draws);
  /* A different address plus poisoned prior state detects borrowed state pointers. */
  struct cas_view moved = original;
  memset(&original, 0xa5, sizeof(original));
  strcpy(moved.answer, "1/2");
  assert(run(&moved, save, 1) == CAS_UI_SAVE && !strcmp(moved.answer, "1/2"));
  capture("result-fraction");
  assert(run(&moved, exit, 1) == CAS_UI_SAVE_EXIT);
  moved.save_failed = 1;
  assert(run(&moved, exit, 1) == CAS_UI_EXIT_UNSAVED);
  moved.save_failed = 1;
  const ax_u32 edit_after_error[] = {AX_KEY_LEFT, AX_KEY_F5};
  assert(run(&moved, edit_after_error, 2) == CAS_UI_SAVE && !moved.save_failed &&
         moved.cursor == 6);

  const enum axm_kind kinds[] = {AXM_FRACTION, AXM_POWER,    AXM_ROOT,
                                 AXM_MATRIX2,  AXM_INTEGRAL, AXM_SUM};
  const char* names[] = {"input-fraction", "input-power",    "input-root",
                         "input-matrix",   "input-integral", "input-sum"};
  for (unsigned i = 0; i < sizeof(kinds) / sizeof(kinds[0]); ++i) {
    struct cas_view view = fresh();
    natural_view(&view, kinds[i]);
    struct axm_node before[CAS_MATH_NODES];
    memcpy(before, view.math_nodes, sizeof(before));
    assert(run(&view, save, 1) == CAS_UI_SAVE);
    assert(!memcmp(before, view.math_nodes, sizeof(before)));
    capture(names[i]);
    struct cas_view relocated = view;
    memset(&view, 0xa5, sizeof(view));
    /* Result layout overwrote the shared scratch: moving must rebuild natural layout. */
    const ax_u32 move[] = {AX_KEY_LEFT, AX_KEY_RIGHT, AX_KEY_F1};
    assert(run(&relocated, move, 3) == CAS_UI_EVALUATE);
    assert(relocated.natural && relocated.command_history.count == 1 && relocated.expression[0]);
    if (kinds[i] == AXM_FRACTION)
      assert(!strcmp(relocated.expression, "((1)/(3))"));
    assert(run(&relocated, save, 1) == CAS_UI_SAVE);
  }
  struct cas_view view = fresh();
  natural_view(&view, AXM_FRACTION);
  view.math_nodes[view.math_selected].text[0] = 0;
  view.math_cursor = 0;
  const ax_u32 incomplete[] = {AX_KEY_F1, AX_KEY_F5};
  assert(run(&view, incomplete, 2) == CAS_UI_SAVE && !strcmp(view.expression, "1/3+1/6") &&
         !view.command_history.count);
  assert(run(&view, save, 1) == CAS_UI_SAVE && view.natural);
  view = fresh();
  strcpy(view.answer, "1/(2+3)");
  view.function_mode = 2;
  const ax_u32 reuse[] = {AX_KEY_DOWN, AX_KEY_F2, AX_KEY_F5};
  assert(run(&view, reuse, 3) == CAS_UI_SAVE && !strcmp(view.expression, "1") && view.cursor == 1);
  view.function_mode = 4;
  history_push(&view.command_history, "factor(x^4-1)");
  view.selected = 0;
  const ax_u32 recall[] = {AX_KEY_F2, AX_KEY_F5};
  assert(run(&view, recall, 2) == CAS_UI_SAVE && !strcmp(view.expression, "factor(x^4-1)"));
  view.function_mode = 6;
  view.matrix_rows = 3;
  view.matrix_columns = 4;
  const ax_u32 matrix[] = {AX_KEY_F2, AX_KEY_F5};
  assert(run(&view, matrix, 2) == CAS_UI_SAVE && view.function_mode == 5 &&
         !strcmp(view.expression, "((0,0,0,0),(0,0,0,0),(0,0,0,0))"));
  capture("matrix-builder");
  view = fresh();
  const ax_u32 physical[] = {AX_KEY_ON_C, 42, 43, 48, 44, 20, 45, 36, 16, 50};
  assert(run(&view, physical, sizeof(physical) / sizeof(physical[0])) == CAS_UI_EVALUATE &&
         !strcmp(view.expression, "12.+a") && !view.input_flags);
  const ax_u32 locked[] = {36, 36, 41, 17, AX_KEY_F5};
  assert(run(&view, locked, 5) == CAS_UI_SAVE && view.input_flags == 7);
  struct cas_view keyboard = view;
  memset(&view, 0xa5, sizeof(view));
  const ax_u32 more[] = {18, 36, 42, AX_KEY_F5};
  assert(run(&keyboard, more, 4) == CAS_UI_SAVE && !strcmp(keyboard.expression, "12.+aBC1") &&
         keyboard.input_flags == 4);
  view = keyboard;
  unsigned before_calls = surface_calls;
  struct cas_view bad = view;
  bad.cursor = 999;
  assert(cas_ui_entry(&api, &bad) == AX_E_TYPE && surface_calls == before_calls);
  bad = view;
  bad.command_history.count = HISTORY_COUNT + 1;
  assert(cas_ui_entry(&api, &bad) == AX_E_TYPE);
  bad = view;
  memset(bad.answer, 'x', sizeof(bad.answer));
  assert(cas_ui_entry(&api, &bad) == AX_E_TYPE);
  bad = view;
  natural_view(&bad, AXM_FRACTION);
  bad.math_nodes[bad.math_root].child[0] = bad.math_root;
  assert(cas_ui_entry(&api, &bad) == AX_E_TYPE);
  bad = view;
  bad.bytes--;
  assert(cas_ui_entry(&api, &bad) == AX_E_ARGUMENT);
  surface_error = 1;
  assert(cas_ui_entry(&api, &view) == AX_E_UNAVAILABLE);
  surface_error = 0;
  display_error = 1;
  assert(cas_ui_entry(&api, &view) == AX_E_IO && !restored);
  printf("CAS UI phases passed; pointer-free view=%zu bytes; restores=%u\n", sizeof(view),
         restored);
}
