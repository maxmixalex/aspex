/* SPDX-License-Identifier: GPL-2.0-or-later. Phase API fixture, not an OS run. */
#include "phase.h"
#include "aspex_display.h"
#include "aspex_services.h"
#include "aspex_text_service.h"
#include "aspex_system_information_service.h"
#include "ax_mathdoc.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static unsigned char raster[127][256];
static ax_u32 keys[96];
static unsigned key_count, key_at, draws, presents, presented_draws, restored, surface_calls;
static int display_error, surface_error, token;
static unsigned native_fonts, native_calls, chinese_calls, text_error, native_height = 12;
static unsigned information_shape, preference_reads;
static ax_u32 preferred_language;
static const char* waiting_capture;
static unsigned capture_key;
static void capture(const char* name);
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
         top == bottom && top < 127 && (shade == 0 || shade == 2 || shade == 4 || shade == 7));
  for (ax_i32 x = left; x <= right; ++x)
    raster[top][x] = (unsigned char)(shade == 0 ? 255 : shade == 2 ? 170 : shade == 4 ? 85 : 0);
  ++draws;
}
static void pixel(void* target, ax_i32 x, ax_i32 y, ax_u32 shade) {
  line(target, x, y, x, y, shade);
}
static ax_u32 wait_key(ax_u32 timeout) {
  assert(timeout == 100 && key_at < key_count);
  assert(presents && presented_draws == draws);
  if (waiting_capture && key_at == capture_key) {
    if (!strcmp(waiting_capture, "tools-menu"))
      for (unsigned y = 110; y < 114; ++y)
        for (unsigned x = 0; x < 256; ++x)
          assert(raster[y][x] == 255); /* menu covers the preceding status strip */
    capture(waiting_capture);
    waiting_capture = NULL;
  }
  return keys[key_at++];
}
static ax_status present(void* context) {
  assert(context == &token);
  ++presents;
  presented_draws = draws;
  return display_error ? AX_E_IO : AX_OK;
}
static const struct ax_display_api display = {sizeof(display), present};
/* This optional-font fixture verifies calls, language, clipping, and ordering.
 * It intentionally does not manufacture original-OS or Chinese glyph images. */
static ax_status font_info(void* context, ax_u32 id, struct ax_text_font_info* out) {
  assert(context == &token && id == AX_TEXT_FONT_SMALL && out->size == sizeof(*out));
  *out = (struct ax_text_font_info){sizeof(*out), id, native_height, 9};
  return AX_OK;
}
static ax_status language(void* context, struct ax_text_language_info* out) {
  assert(context == &token && out->size == sizeof(*out));
  *out = (struct ax_text_language_info){sizeof(*out), "en"};
  if (native_fonts == 2)
    strcpy(out->tag, "zh-Hans");
  return AX_OK;
}
static ax_status measure(void* context, const char* value, ax_u32 bytes,
                         const struct ax_text_style* style, ax_u32 width,
                         struct ax_text_metrics* out) {
  assert(context == &token && value && bytes <= AX_TEXT_MAX_BYTES && width &&
         style->font == AX_TEXT_FONT_SMALL && out->size == sizeof(*out));
  ax_u32 advance = 0;
  for (ax_u32 i = 0; i < bytes; ++i)
    if (((unsigned char)value[i] & 0xc0u) != 0x80u)
      advance += (unsigned char)value[i] < 0x80u ? 6u : 12u;
  *out = (struct ax_text_metrics){
      .size = sizeof(*out), .advance = advance, .ink_right = (ax_i32)advance};
  return AX_OK;
}
static ax_status native_draw(void* context, const char* value, ax_u32 bytes,
                             const struct ax_text_style* style, const struct ax_text_rect* rect,
                             struct ax_text_metrics* out) {
  assert(context == &token && value && bytes <= AX_TEXT_MAX_BYTES && out->size == sizeof(*out));
  assert(style->font == AX_TEXT_FONT_SMALL && style->flags == AX_TEXT_ELLIPSIS);
  assert(rect->x >= 0 && rect->y >= 0 && rect->width && rect->height &&
         rect->x + rect->width <= 256 && rect->y + rect->height <= 127);
  assert(style->shade == 0 || style->shade == 2 || style->shade == 4 || style->shade == 7);
  if (!strcmp(value, "算式") || !strcmp(value, "结果") || !strcmp(value, "工具") ||
      !strcmp(value, "计算"))
    ++chinese_calls;
  ++native_calls;
  ++draws;
  return text_error ? AX_E_IO : AX_OK;
}
static const struct ax_text_service fonts = {sizeof(fonts), AX_TEXT_VERSION, font_info,
                                             measure,       native_draw,     language};
static ax_status preference(void* context, ax_u32* output) {
  assert(context == &token && output);
  ++preference_reads;
  *output = preferred_language;
  return AX_OK;
}
static struct ax_system_information_api information = {.size = sizeof(information),
                                                       .ui_language = preference};
static ax_status query(void* context, ax_u32 id, ax_u32 version, struct ax_service* out) {
  assert(context == &token && version == 1 && out->size == sizeof(*out));
  if (id == AX_SERVICE_TEXT) {
    if (!native_fonts)
      return AX_E_UNAVAILABLE;
    *out = (struct ax_service){sizeof(*out),  id,     version, AX_SERVICE_UI_THREAD,
                               sizeof(fonts), &fonts, context};
    return AX_OK;
  }
  if (id == AX_SERVICE_SYSTEM_INFORMATION) {
    if (!information_shape)
      return AX_E_UNAVAILABLE; /* Older provider; descriptor must remain untouched. */
    ax_u32 bytes =
        information_shape == 1 ? AX_SYSTEM_INFORMATION_STORAGE_BYTES : sizeof(information);
    information.size = bytes;
    *out = (struct ax_service){sizeof(*out), id,           version, AX_SERVICE_UI_THREAD,
                               bytes,        &information, context};
    return AX_OK;
  }
  assert(id == AX_SERVICE_DISPLAY);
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
                                  .pixel = pixel,
                                  .managed_surface = surface,
                                  .managed_redraw = redraw,
                                  .query_service = query};
static int32_t run(struct cas_view* view, const ax_u32* input, unsigned count) {
  assert(count <= sizeof(keys) / sizeof(keys[0]));
  /* The destination key capacity is asserted immediately above. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(keys, input, count * sizeof(*keys));
  key_count = count;
  key_at = 0;
  int32_t result = cas_ui_entry(&api, view);
  assert(key_at == count && !restored && !waiting_capture);
  return result;
}
static void capture(const char* name) {
  const char* folder = getenv("CAS_UI_CAPTURE_DIR");
  if (!folder)
    return;
  char path[512];
  /* The bounded path and snprintf return value are checked immediately below. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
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
static int complete_bound_glyph(const unsigned char rows[7]) {
  /* A complete upper/lower bound must fit inside the natural input pane.
   * Searching the rendered pixels catches clipping missed by serialization. */
  for (unsigned y = 24; y + 7 <= 62; ++y)
    for (unsigned x = 8; x + 5 <= 30; ++x) {
      unsigned matches = 1;
      for (unsigned row = 0; row < 7; ++row)
        for (unsigned col = 0; col < 5; ++col)
          if (raster[y + row][x + col] != ((rows[row] & (16u >> col)) ? 0 : 255))
            matches = 0;
      if (matches)
        return 1;
    }
  return 0;
}
int main(void) {
  struct ax_service unavailable = {sizeof(unavailable), 99, 98, 97, 96, &fonts, &token};
  struct ax_service unchanged = unavailable;
  assert(query(&token, AX_SERVICE_SYSTEM_INFORMATION, 1, &unavailable) == AX_E_UNAVAILABLE);
  assert(!memcmp(&unavailable, &unchanged, sizeof(unavailable)));
  struct cas_view original = fresh();
  assert(original.initialized && !strcmp(original.expression, "1/3+1/6") && original.cursor == 7);
  const ax_u32 evaluate[] = {AX_KEY_F1}, save[] = {AX_KEY_F5}, exit[] = {AX_KEY_F6};
  assert(run(&original, evaluate, 1) == CAS_UI_EVALUATE);
  assert(original.command_history.count == 1 &&
         !strcmp(original.command_history.entry[0], "1/3+1/6"));
  assert(presented_draws == draws);
  /* A different address plus poisoned prior state detects borrowed state pointers. */
  struct cas_view moved = original;
  /* Exact local object bounds deliberately exercise copies and poisoned input. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(&original, 0xa5, sizeof(original));
  strcpy(moved.answer, "1/2");
  assert(run(&moved, save, 1) == CAS_UI_SAVE && !strcmp(moved.answer, "1/2"));
  capture("result-fraction");
  /* Exact native-engine output, including its implicit product and newline.
   * A linear fallback starts at x=8 and is seven pixels tall; the actual
   * fraction/power layout must occupy the right side and more than one row. */
  strcpy(moved.answer, "1/3 x^3\n");
  assert(run(&moved, save, 1) == CAS_UI_SAVE && !moved.result_text);
  unsigned min_x = 256, min_y = 127, max_y = 0;
  for (unsigned y = 60; y < 102; ++y)
    for (unsigned x = 0; x < 256; ++x)
      if (raster[y][x] == 0) {
        if (x < min_x)
          min_x = x;
        if (y < min_y)
          min_y = y;
        if (y > max_y)
          max_y = y;
      }
  assert(min_x > 128 && min_x < 256 && max_y >= min_y + 15);
  capture("result-spaced-integral");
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
    /* Exact local object bounds deliberately exercise copies and poisoned input. */
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    memcpy(before, view.math_nodes, sizeof(before));
    assert(run(&view, save, 1) == CAS_UI_SAVE);
    assert(!memcmp(before, view.math_nodes, sizeof(before)));
    if (kinds[i] == AXM_INTEGRAL || kinds[i] == AXM_SUM) {
      const unsigned char lower[7] = {30, 1, 1, 14, 1, 1, 30};
      const unsigned char upper[7] = {2, 6, 10, 18, 31, 2, 2};
      assert(complete_bound_glyph(lower) && complete_bound_glyph(upper));
    }
    capture(names[i]);
    struct cas_view relocated = view;
    /* Exact local object bounds deliberately exercise copies and poisoned input. */
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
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
  /* Exact local object bounds deliberately exercise copies and poisoned input. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(&view, 0xa5, sizeof(view));
  const ax_u32 more[] = {18, 36, 42, AX_KEY_F5};
  assert(run(&keyboard, more, 4) == CAS_UI_SAVE && !strcmp(keyboard.expression, "12.+aBC1") &&
         keyboard.input_flags == 4);
  /* Real key sequences, including the operator events that formerly did
   * nothing. Function names stay lowercase; ALPHA wins over operator keys. */
  view = fresh();
  const ax_u32 operators[] = {AX_KEY_ON_C, 28, 42, 45, 43, 29, 35, 44, 30, 37, 31,
                              38,          27, 39, 49, 32, 40, 33, 48, 34, 26, AX_KEY_F5};
  assert(run(&view, operators, sizeof(operators) / sizeof(operators[0])) == CAS_UI_SAVE &&
         !strcmp(view.expression, "(1+2)*3/4,5^6-7-8.9^2") && !view.input_flags);
  const ax_u32 factor[] = {AX_KEY_ON_C, 36, 36, 22, 16, 18, 37, 31, 34, 36,
                           28,          36, 42, 27, 37, 40, 42, 29, 50};
  assert(run(&view, factor, sizeof(factor) / sizeof(factor[0])) == CAS_UI_EVALUATE &&
         !strcmp(view.expression, "factor(x^4-1)") && !view.input_flags);
  capture("typed-factor");
  const ax_u32 derivative[] = {AX_KEY_ON_C, 36, 19, 28, 36, 42, 27, 44, 31, 36, 42, 29, 50};
  assert(run(&view, derivative, sizeof(derivative) / sizeof(derivative[0])) == CAS_UI_EVALUATE &&
         !strcmp(view.expression, "d(x^3,x)") && !view.input_flags);
  const ax_u32 precedence[] = {AX_KEY_ON_C, 36, 27, 27, 36, 36, 35, 30,
                               28,          29, 31, 27, 26, 36, 42, AX_KEY_F5};
  assert(run(&view, precedence, sizeof(precedence) / sizeof(precedence[0])) == CAS_UI_SAVE &&
         !strcmp(view.expression, "k^snlmokj1") && !view.input_flags);

  /* The visible menu selects a tool without evaluating or destroying input;
   * F6 backs out of the menu instead of accidentally exiting the app. */
  view = fresh();
  strcpy(view.answer, "1/2");
  assert(run(&view, save, 1) == CAS_UI_SAVE);
  unsigned char saved_raster[sizeof(raster)];
  /* Exact local object bounds deliberately exercise copies and poisoned input. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(saved_raster, raster, sizeof(raster));
  const ax_u32 menu_cancel[] = {AX_KEY_F4, AX_KEY_F6, AX_KEY_F5};
  waiting_capture = "tools-menu";
  capture_key = 1;
  assert(run(&view, menu_cancel, 3) == CAS_UI_SAVE && !view.function_mode &&
         !strcmp(view.expression, "1/3+1/6"));
  assert(!memcmp(saved_raster, raster, sizeof(raster))); /* no stale selection gray */
  const ax_u32 function_menu[] = {AX_KEY_ON_C, AX_KEY_F4, AX_KEY_DOWN, 50, AX_KEY_F2, AX_KEY_F5};
  assert(run(&view, function_menu, 6) == CAS_UI_SAVE && view.function_mode == 1 &&
         !strcmp(view.expression, "factor("));
  capture("functions");
  const ax_u32 calculate_from_picker[] = {AX_KEY_F1};
  assert(run(&view, calculate_from_picker, 1) == CAS_UI_EVALUATE && !view.function_mode);
  const ax_u32 template_menu[] = {AX_KEY_ON_C, AX_KEY_F4, AX_KEY_DOWN, AX_KEY_DOWN,
                                  AX_KEY_DOWN, AX_KEY_F1, AX_KEY_F2,   AX_KEY_F5};
  assert(run(&view, template_menu, 8) == CAS_UI_SAVE && view.function_mode == 3 && view.natural);
  capture("templates");
  view = fresh();
  history_push(&view.command_history, "factor(x^4-1)");
  history_push(&view.command_history, "d(x^3,x)");
  history_push(&view.command_history, "integral(sin(x),x)");
  view.function_mode = 4;
  view.selected = 1;
  assert(run(&view, save, 1) == CAS_UI_SAVE);
  capture("history");
  view.function_mode = 6;
  view.selected = 0;
  view.matrix_rows = 3;
  view.matrix_columns = 4;
  assert(run(&view, save, 1) == CAS_UI_SAVE);
  capture("matrix-size");
  const ax_u32 matrix_limits[] = {AX_KEY_UP,    AX_KEY_UP,    AX_KEY_UP, AX_KEY_UP, AX_KEY_RIGHT,
                                  AX_KEY_RIGHT, AX_KEY_RIGHT, AX_KEY_F2, AX_KEY_F5};
  assert(run(&view, matrix_limits, 9) == CAS_UI_SAVE && view.matrix_rows == 6 &&
         view.matrix_columns == 6 && view.function_mode == 5);
  capture("matrix-six");
  view = fresh();
  /* Exact local object bounds deliberately exercise copies and poisoned input. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(view.expression, 'x', sizeof(view.expression) - 1);
  view.expression[sizeof(view.expression) - 1] = 0;
  view.cursor = sizeof(view.expression) - 1;
  history_push(&view.command_history, view.expression);
  view.function_mode = 4;
  assert(run(&view, save, 1) == CAS_UI_SAVE && strlen(view.command_history.entry[0]) == 256);
  natural_view(&view, AXM_INTEGRAL);
  view.function_mode = 2;
  view.result_text = 1;
  view.selected = 0;
  strcpy(view.answer, "a\nb\nc\nd\ne\nf\ng\nh\ni\nj\n");
  const ax_u32 text_pages[] = {AX_KEY_DOWN, AX_KEY_DOWN, AX_KEY_DOWN, AX_KEY_DOWN, AX_KEY_F5};
  assert(run(&view, text_pages, 5) == CAS_UI_SAVE && view.answer_page == 3);
  capture("natural-result-text-page");

  /* Both optional native-font languages cover every tool at the maximum
   * accepted line height. Drawing and service failures cannot escape to a
   * key wait or a phase return with an unpresented completed frame. */
  for (native_fonts = 1; native_fonts <= 2; ++native_fonts) {
    unsigned calls_before = native_calls, chinese_before = chinese_calls;
    for (unsigned mode = 0; mode < 7; ++mode) {
      view = fresh();
      strcpy(view.answer, "1/2");
      history_push(&view.command_history, "factor(x^4-1)");
      view.function_mode = mode;
      assert(run(&view, save, 1) == CAS_UI_SAVE);
    }
    assert(run(&view, menu_cancel, 3) == CAS_UI_SAVE);
    assert(native_calls > calls_before);
    assert(native_fonts == 2 ? chinese_calls > chinese_before : chinese_calls == chinese_before);
  }
  /* The storage-only v1 prefix preserves original-language fallback; a valid
   * optional tail overrides it in both directions through the real CAS UI. */
  for (native_fonts = 1; native_fonts <= 2; ++native_fonts) {
    information_shape = 1;
    unsigned chinese_before = chinese_calls, reads_before = preference_reads;
    assert(run(&view, save, 1) == CAS_UI_SAVE && preference_reads == reads_before);
    assert(native_fonts == 2 ? chinese_calls > chinese_before : chinese_calls == chinese_before);
    information_shape = 2;
    preferred_language = native_fonts == 1 ? AX_UI_LANGUAGE_CHINESE : AX_UI_LANGUAGE_ENGLISH;
    chinese_before = chinese_calls;
    assert(run(&view, save, 1) == CAS_UI_SAVE && preference_reads == reads_before + 1);
    assert(preferred_language == AX_UI_LANGUAGE_CHINESE ? chinese_calls > chinese_before
                                                        : chinese_calls == chinese_before);
  }
  information_shape = 0;
  native_fonts = 2;
  native_height = 16;
  unsigned calls_before = native_calls;
  assert(run(&view, save, 1) == CAS_UI_SAVE && native_calls == calls_before);
  native_height = 12;
  text_error = 1;
  unsigned presents_before = presents;
  assert(cas_ui_entry(&api, &view) == AX_E_IO && presents == presents_before && !restored);
  text_error = native_fonts = 0;
  view = keyboard;
  unsigned before_calls = surface_calls;
  struct cas_view bad = view;
  bad.cursor = 999;
  assert(cas_ui_entry(&api, &bad) == AX_E_TYPE && surface_calls == before_calls);
  bad = view;
  bad.command_history.count = HISTORY_COUNT + 1;
  assert(cas_ui_entry(&api, &bad) == AX_E_TYPE);
  bad = view;
  /* Exact local object bounds deliberately exercise copies and poisoned input. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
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
  printf("CAS UI phases, menus, physical operators, exact reuse, and EN/zh font contracts passed; "
         "pointer-free view=%zu bytes; restores=%u\n",
         sizeof(view), restored);
}
