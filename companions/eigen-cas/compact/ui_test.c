/* SPDX-License-Identifier: GPL-2.0-or-later. Phase API fixture, not an OS run. */
#include "phase.h"
#include "home.h"
#include "aspex_display.h"
#include "aspex_services.h"
#include "aspex_text_service.h"
#include "aspex_system_information_service.h"
#include "ax_mathdoc.h"
#include "ax_mathedit.h"
#include "objects.h"
#include "ax_softgfx.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static unsigned char raster[127][256];
static ax_u32 keys[96];
static unsigned key_count, key_at, draws, presents, presented_draws, restored, surface_calls;
static unsigned canvas_blank_rows;
static int display_error, surface_error, token;
static unsigned native_fonts, native_calls, chinese_calls, text_error, native_height = 12;
static unsigned information_shape, preference_reads;
static unsigned page_hints, page_markers;
static const struct cas_view* locale_unchanged;
static const char* locale_result_label;
static const char* locale_status_label;
static unsigned locale_raw_checks, locale_result_calls, locale_status_calls;
static unsigned locale_result_top;
static ax_u32 preferred_language;
static unsigned objects_enabled, original_reads, original_lazy;
static unsigned home_enabled;
static unsigned home_ascii_hints;
static unsigned unavailable_object_messages, lazy_object_messages;
static unsigned variables_repaint_probe;
static unsigned char variables_first_frame[127][256];
int cas_objects_test(void);
static const char* waiting_capture;
static unsigned capture_key;
static struct cas_view* running_view;
static char* test_session;
static const char* test_binding;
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
  /* Row 101 is blank canvas below either result pane and above status chrome. */
  if (top == 101 && left == 0 && right == 255 && shade == 0)
    ++canvas_blank_rows;
  ++draws;
}
static void pixel(void* target, ax_i32 x, ax_i32 y, ax_u32 shade) {
  line(target, x, y, x, y, shade);
}
static ax_u32 wait_key(ax_u32 timeout) {
  if (key_at >= key_count)
    /* Fixed format and bounded fixture strings; snprintf results are checked before use. */
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    fprintf(stderr, "Unexpected wait: natural=%u mode=%u input=%s message=%s keys=%u last=%u\n",
            running_view->natural, running_view->function_mode, running_view->expression,
            running_view->message, key_count, key_count ? keys[key_count - 1] : AX_KEY_NONE);
  assert(timeout == 100 && key_at < key_count);
  assert(presents && presented_draws == draws);
  if (locale_unchanged && !key_at) {
    assert(!memcmp(running_view->answer, locale_unchanged->answer, sizeof(running_view->answer)));
    assert(
        !memcmp(running_view->message, locale_unchanged->message, sizeof(running_view->message)));
    ++locale_raw_checks;
  }
  if (locale_result_label) {
    /* A native-font test marker must survive the mono flush and present. */
    assert(raster[locale_result_top][8] == 85);
    assert(!memcmp(running_view->answer, locale_unchanged->answer, sizeof(running_view->answer)));
    assert(
        !memcmp(running_view->message, locale_unchanged->message, sizeof(running_view->message)));
  }
  if (variables_repaint_probe && key_at == 1) {
    for (unsigned y = 0; y < 127; ++y)
      for (unsigned x = 0; x < 256; ++x)
        variables_first_frame[y][x] = raster[y][x];
    capture("variables-first-frame");
  } else if (variables_repaint_probe && key_at == 2) {
    /* Right has no action in Variables. Its repaint must not repair stale
     * chrome left by the first frame after leaving a linear calculation. */
    assert(!memcmp(variables_first_frame, raster, sizeof(raster)));
    variables_repaint_probe = 0;
  }
  if (waiting_capture && key_at == capture_key) {
    if (!strcmp(waiting_capture, "tools-menu"))
      for (unsigned y = 110; y < 114; ++y)
        for (unsigned x = 0; x < 256; ++x)
          assert(raster[y][x] == 255); /* menu covers the preceding status strip */
    if (!strcmp(waiting_capture, "home-confirmation-30")) {
      unsigned ink = 0;
      for (unsigned y = 34; y < 41; ++y)
        for (unsigned x = 24 + 29 * 6; x < 24 + 30 * 6; ++x)
          ink += raster[y][x] == 0;
      assert(ink); /* The final complete character is visible inside the preview. */
    }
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
  if (rect->x == 16 && rect->width == 224 && (rect->y == 64 || rect->y == 82) &&
      (unsigned char)value[0] < 0x80u) {
    /* English confirmation uses only verified bitmap letters and spaces;
     * punctuation cannot silently become the fallback question mark. */
    assert(!strcmp(value, "Save and exit to Home") ||
           !strcmp(value, "Press Enter in Home to calculate"));
    for (ax_u32 i = 0; i < bytes; ++i)
      assert(value[i] == ' ' || (value[i] >= 'A' && value[i] <= 'Z') ||
             (value[i] >= 'a' && value[i] <= 'z'));
    ++home_ascii_hints;
  }
  if (!strcmp(value, "算式") || !strcmp(value, "结果") || !strcmp(value, "工具") ||
      !strcmp(value, "计算"))
    ++chinese_calls;
  if (strstr(value, "objects service unavailable"))
    ++unavailable_object_messages;
  if (strstr(value, "Load this value in the original OS"))
    ++lazy_object_messages;
  if (!strcmp(value, "Up/Down: pages") || !strcmp(value, "上下翻页"))
    ++page_hints;
  if (!strcmp(value, "1 / 2") || !strcmp(value, "2 / 2"))
    ++page_markers;
  if (locale_result_label && !strcmp(value, locale_result_label)) {
    struct ax_text_metrics metrics = {.size = sizeof(metrics)};
    assert(rect->x == 8 && (rect->y == 37 || rect->y == 51) && rect->width == 240);
    assert(!measure(context, value, bytes, style, rect->width, &metrics));
    assert(metrics.advance <= rect->width); /* Complete translation, without ellipsis. */
    /* This is an ordering marker, not a fabricated native glyph. The next
     * mono frame must erase it before the native overlay is drawn again. */
    locale_result_top = (unsigned)rect->y;
    assert(raster[locale_result_top][8] == 255);
    raster[locale_result_top][8] = 85;
    ++locale_result_calls;
  }
  if (locale_status_label && !strcmp(value, locale_status_label))
    ++locale_status_calls;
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
static ax_status object_root(void* context, ax_u32 ordinal, struct ax_object_root* out) {
  assert(context == &token && ordinal < AX_OBJECT_ROOT_COUNT && out->size == sizeof(*out));
  *out = (struct ax_object_root){sizeof(*out), ordinal, {0, 0, 0, 0}};
  if (ordinal < 26)
    out->name[0] = (ax_u16)('A' + ordinal);
  else if (ordinal == 26)
    out->name[0] = 0x3b8;
  else if (ordinal == AX_OBJECT_ROOT_ANS) {
    out->name[0] = 'A';
    out->name[1] = 'n';
    out->name[2] = 's';
  } else {
    out->name[0] = ordinal < AX_OBJECT_ROOT_MATRIX ? 'Z'
                   : ordinal < AX_OBJECT_ROOT_LIST ? 'M'
                                                   : 'L';
    out->name[1] = (ax_u16)('0' + (ordinal - AX_OBJECT_ROOT_COMPLEX) % 10u);
  }
  return AX_OK;
}
static ax_status object_inspect(void* context, const struct ax_object_path* path,
                                struct ax_object_info* out) {
  assert(context == &token && path && !path->depth && !path->indices && out->size == sizeof(*out));
  *out = (struct ax_object_info){.size = sizeof(*out), .kind = AX_VALUE_INTEGER};
  if (path->root >= AX_OBJECT_ROOT_LIST && path->root < AX_OBJECT_ROOT_ANS) {
    out->kind = AX_OBJECT_LIST;
    out->count = 3;
    if (original_lazy) {
      out->state = AX_OBJECT_LAZY;
      return AX_E_UNAVAILABLE;
    }
  }
  return AX_OK;
}
static ax_status object_number(void* context, const struct ax_object_path* path,
                               struct ax_object_number* out) {
  assert(context == &token && out->size == sizeof(*out));
  ++original_reads;
  *out = (struct ax_object_number){.size = sizeof(*out), .kind = AX_VALUE_INTEGER};
  out->real.sign = 1;
  if (path->depth) {
    assert(path->depth == 1 && path->indices && path->indices[0] < 3);
    out->real.digits[0] = (ax_u8)(2u << path->indices[0]);
  } else {
    static const ax_u8 digits[] = {3, 1, 4, 1, 5, 9};
    out->real.exponent = 5;
    for (unsigned i = 0; i < sizeof(digits); ++i)
      out->real.digits[i] = digits[i];
  }
  return AX_OK;
}
static ax_status object_matrix(void* context, const struct ax_object_path* path, ax_u32 row,
                               ax_u32 column, struct ax_object_number* out) {
  (void)context;
  (void)path;
  (void)row;
  (void)column;
  (void)out;
  return AX_E_TYPE;
}
static const struct ax_objects_api object_table = {
    sizeof(object_table), object_root, object_inspect, object_number, object_matrix, NULL};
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
  if (id == AX_SERVICE_ORIGINAL_OBJECTS) {
    if (!objects_enabled)
      return AX_E_UNAVAILABLE;
    *out = (struct ax_service){
        sizeof(*out),  id,     version, AX_SERVICE_UI_THREAD, sizeof(object_table),
        &object_table, context};
    return AX_OK;
  }
  assert(id == AX_SERVICE_DISPLAY);
  *out = (struct ax_service){sizeof(*out),    id,       version, AX_SERVICE_UI_THREAD,
                             sizeof(display), &display, context};
  return AX_OK;
}
static unsigned editor_live, editor_peak;
static void* allocate(void* context, ax_u32 bytes) {
  assert(context == &token);
  size_t* memory = malloc((size_t)bytes + sizeof(size_t));
  if (!memory)
    return NULL;
  *memory = bytes;
  editor_live += bytes;
  if (editor_live > editor_peak)
    editor_peak = editor_live;
  return memory + 1;
}
static ax_status release(void* context, void* pointer) {
  assert(context == &token && pointer);
  size_t* memory = (size_t*)pointer - 1;
  assert(editor_live >= *memory);
  editor_live -= (unsigned)*memory;
  free(memory);
  return AX_OK;
}
static void* editor_alloc_fixture(void* context, size_t bytes) {
  return allocate(context, (ax_u32)bytes);
}
static void editor_free_fixture(void* context, void* value) {
  assert(!release(context, value));
}
static const struct ax_api api = {.magic = AX_API_MAGIC,
                                  .major = 1,
                                  .minor = 8,
                                  .size = sizeof(api),
                                  .capabilities = AX_CAP_SYSTEM_SERVICES,
                                  .context = &token,
                                  .mem_alloc = allocate,
                                  .mem_free = release,
                                  .key_wait = wait_key,
                                  .line = line,
                                  .pixel = pixel,
                                  .managed_surface = surface,
                                  .managed_redraw = redraw,
                                  .query_service = query};
static int32_t run(struct cas_view* view, const ax_u32* input, unsigned count) {
  running_view = view;
  assert(count <= sizeof(keys) / sizeof(keys[0]));
  /* The destination key capacity is asserted immediately above. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(keys, input, count * sizeof(*keys));
  key_count = count;
  key_at = 0;
  struct ax_api selected_api = api;
  if (home_enabled)
    selected_api.capabilities |= AX_CAP_HOME_INPUT;
  int32_t result = cas_ui_entry_preview(&selected_api, view, test_session, test_binding);
  assert(key_at == count && !restored && !waiting_capture && !editor_live);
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
static char checkpoint_fixture[512][CAS_MATH_CHECKPOINT_BYTES];
static unsigned checkpoint_count;
static char expression_fixture[512][CAS_EXPRESSION_BYTES];
static struct cas_view fresh(void) {
  assert(checkpoint_count < 512);
  unsigned index = checkpoint_count++;
  struct cas_view view = {.magic = CAS_PHASE_MAGIC,
                          .version = CAS_PHASE_VERSION,
                          .bytes = sizeof(view),
                          .expression = expression_fixture[index],
                          .expression_capacity = CAS_EXPRESSION_BYTES,
                          .math_checkpoint = checkpoint_fixture[index]};
  const ax_u32 save[] = {AX_KEY_F5};
  assert(run(&view, save, 1) == CAS_UI_SAVE);
  assert(view.natural && view.math_checkpoint_bytes); /* New default is structured. */
  /* Existing source-span tests explicitly exercise the retained linear mode. */
  view.natural = view.math_checkpoint_bytes = 0;
  return view;
}
static void set_expression(struct cas_view* view, const char* source) {
  size_t bytes = strlen(source) + 1u;
  assert(bytes <= view->expression_capacity);
  for (size_t i = 0; i < bytes; ++i)
    view->expression[i] = source[i];
}
static void natural_store(struct cas_view* view, struct axme_editor* editor) {
  size_t bytes;
  assert(!axme_checkpoint_export(editor, view->math_checkpoint, CAS_MATH_CHECKPOINT_BYTES, &bytes));
  view->math_checkpoint_bytes = (unsigned)(bytes - 1);
  view->natural = 1;
}
static void natural_view(struct cas_view* view, enum axm_kind kind) {
  struct axme_editor editor;
  const struct axme_allocator allocator = {&token, editor_alloc_fixture, editor_free_fixture};
  assert(!axme_init(&editor, &allocator, 32, CAS_MATH_NODES));
  assert(!axme_insert(&editor, "1", 1) && !axme_wrap(&editor, kind));
  struct axm_tree* tree = &editor.tree;
  for (unsigned i = 0; i < 4; ++i) {
    uint16_t child = tree->nodes[tree->root].child[i];
    if (child != AXM_NONE && !tree->nodes[child].text[0]) {
      assert(!axm_select(tree, child, 0));
      char value = i == 3 ? 'x' : (char)('2' + i);
      assert(!axme_insert(&editor, &value, 1));
    }
  }
  natural_store(view, &editor);
  axme_destroy(&editor);
  assert(!editor_live);
  strcpy(view->answer, "1/3+sqrt(2)");
}
static void natural_empty_selected(struct cas_view* view) {
  struct axme_editor editor;
  const struct axme_allocator allocator = {&token, editor_alloc_fixture, editor_free_fixture};
  assert(!axme_init(&editor, &allocator, 32, CAS_MATH_NODES));
  assert(!axme_checkpoint_import(&editor, view->math_checkpoint, view->math_checkpoint_bytes));
  assert(!axme_select_node(&editor, editor.tree.selected));
  assert(!axme_delete(&editor));
  natural_store(view, &editor);
  axme_destroy(&editor);
  assert(!editor_live);
}
static int complete_bound_glyph(const unsigned char rows[5]) {
  /* A complete upper/lower bound must fit inside the natural input pane.
   * Searching the rendered pixels catches clipping missed by serialization. */
  for (unsigned y = 12; y + 5 <= 50; ++y)
    for (unsigned x = 8; x + 3 <= 30; ++x) {
      unsigned matches = 1;
      for (unsigned row = 0; row < 5; ++row)
        for (unsigned col = 0; col < 3; ++col)
          if (raster[y + row][x + col] != ((rows[row] & (4u >> col)) ? 0 : 255))
            matches = 0;
      if (matches)
        return 1;
    }
  return 0;
}
static void exact_result_rows(const char* source, size_t offset, unsigned top, unsigned rows) {
  /* Inspect every mathematical cell, including all glyph edges and spaces.
   * Fixed expected page offsets exercise complete source coverage; matching
   * only the first visible prefix would miss the former clipping defect. */
  for (unsigned row = 0; row < rows; ++row) {
    for (unsigned column = 0; column < 40; ++column) {
      unsigned char bits[7] = {0};
      struct axg_image glyph = {bits, sizeof(bits), 1, 8, 7, AXG_MONO1};
      char value = source[offset];
      if (value && value != '\n') {
        assert(!axg_text(&glyph, 0, 0, &value, 1, 255));
        ++offset;
      }
      for (unsigned y = 0; y < 7; ++y)
        for (unsigned x = 0; x < 6; ++x)
          if (raster[top + row * 9 + y][8 + column * 6 + x] !=
              ((bits[y] & (0x80u >> x)) ? 0 : 255)) {
            /* Fixed format and bounded fixture strings; snprintf results are checked before use. */
            // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
            fprintf(stderr,
                    "Result cell mismatch: top=%u row=%u col=%u source=%zu mode=%u natural=%u "
                    "message=%s\n",
                    top, row, column, offset, running_view->function_mode, running_view->natural,
                    running_view->message);
            capture("unexpected-result-cell");
            assert(0);
          }
    }
    if (source[offset] == '\n')
      ++offset;
  }
}
static const char factorial[] =
    "933262154439441526816992388562667004907159682643816214685929638952175999932299156089414639"
    "76156518286253697920827223758251185210916864000000000000000000000000\n";
static void same_as_fresh_panes(struct cas_view* value, const char* label) {
  unsigned char before[sizeof(raster)];
  /* Both arrays have exactly sizeof(raster) bytes. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(before, raster, sizeof(before));
  if (!native_fonts)
    capture(label);
  const ax_u32 save[] = {AX_KEY_F5};
  assert(run(value, save, 1) == CAS_UI_SAVE);
  /* F5 clears the transient status message before returning. Compare every
   * input/result/title/footer pixel, excluding only that 12-pixel status row. */
  if (memcmp(before + 12u * 256u, raster[12], 90u * 256u) ||
      memcmp(before + 115u * 256u, raster[115], 12u * 256u)) {
    /* A fixed format prints only the short literal label supplied by this test. */
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    fprintf(stderr, "Panes differ from fresh repaint: %s\n", label);
    capture("unexpected-fresh-frame");
    assert(0);
  }
}
static void pane_transitions(void) {
  const ax_u32 reuse[] = {AX_KEY_F2, AX_KEY_F5};
  const ax_u32 reuse_then_linear[] = {AX_KEY_F2, AX_KEY_F4, AX_KEY_UP, AX_KEY_F1, AX_KEY_F5};
  const ax_u32 clear[] = {AX_KEY_ON_C, AX_KEY_F5};
  const ax_u32 menu_cancel[] = {AX_KEY_F4, AX_KEY_UP, AX_KEY_F6, AX_KEY_F5};
  const ax_u32 edit_input[] = {AX_KEY_F4,   AX_KEY_DOWN, AX_KEY_DOWN, AX_KEY_DOWN,
                               AX_KEY_DOWN, AX_KEY_DOWN, AX_KEY_F1,   AX_KEY_F5};
  for (unsigned mode = 0; mode <= 2; ++mode) {
    native_fonts = mode;
    native_height = 12;
    struct cas_view value = fresh();
    natural_view(&value, AXM_FRACTION);
    for (size_t i = 0; i < sizeof(factorial); ++i)
      value.answer[i] = factorial[i];
    value.function_mode = 2;
    value.answer_page = 1;
    /* Reuse retains natural editing. The explicit style command changes the
     * pane from 38 to 24 after its previous Result band at y=62..73. */
    assert(run(&value, reuse_then_linear, 5) == CAS_UI_SAVE && !value.natural &&
           !value.function_mode && value.cursor == 158 && !value.answer_page);
    exact_result_rows(factorial, 0, 37, 7);
    if (!mode)
      capture("result-reuse-repaints-old-band");
    same_as_fresh_panes(&value, "pane-reuse");
    unsigned full_rows = canvas_blank_rows;
    const ax_u32 cursor[] = {AX_KEY_LEFT, AX_KEY_F5};
    assert(run(&value, cursor, 2) == CAS_UI_SAVE && value.cursor == 157);
    /* The unchanged-height cursor frame still uses the differential path. */
    assert(canvas_blank_rows == full_rows + 1);
    same_as_fresh_panes(&value, "pane-cursor");

    assert(run(&value, menu_cancel, 4) == CAS_UI_SAVE);
    same_as_fresh_panes(&value, "pane-menu-short");
    assert(run(&value, edit_input, 8) == CAS_UI_SAVE && value.function_mode == 5);
    same_as_fresh_panes(&value, "pane-edit-input"); /* 24 -> 38 through the native-font menu */

    value = fresh();
    set_expression(&value, "1");
    value.cursor = 1;
    value.function_mode = 3;
    assert(run(&value, reuse, 2) == CAS_UI_SAVE && value.natural);
    same_as_fresh_panes(&value, "pane-template"); /* 24 -> 38 directly on template insertion */
    value.function_mode = 0;
    for (size_t i = 0; i < sizeof(factorial); ++i)
      value.answer[i] = factorial[i];
    assert(run(&value, menu_cancel, 4) == CAS_UI_SAVE && value.natural);
    same_as_fresh_panes(&value, "pane-menu-natural"); /* native menu over taller input */
    assert(run(&value, clear, 2) == CAS_UI_SAVE && value.natural && !value.expression[0]);
    exact_result_rows(factorial, 0, 51, 7);
    same_as_fresh_panes(&value, "pane-clear-natural"); /* ON keeps the chosen input style. */
  }
  native_fonts = 0;
}
static void long_results(void) {
  assert(strlen(factorial) == 159);
  const ax_u32 save[] = {AX_KEY_F5}, down[] = {AX_KEY_DOWN, AX_KEY_F5};
  const ax_u32 up[] = {AX_KEY_UP, AX_KEY_F5};
  /* Both input styles now show the entire 100! result on one page. Check
   * every digit cell under each supported chrome font and after full reuse. */
  for (unsigned fonts_mode = 0; fonts_mode <= 2; ++fonts_mode) {
    native_fonts = fonts_mode;
    native_height = 12;
    struct cas_view value = fresh();
    set_expression(&value, "100!");
    value.cursor = 4;
    assert(sizeof(factorial) <= sizeof(value.answer));
    /* The constant complete result and its terminator fit in the checked destination. */
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    memcpy(value.answer, factorial, sizeof(factorial));
    assert(run(&value, save, 1) == CAS_UI_SAVE && !value.result_text && !value.answer_page);
    exact_result_rows(factorial, 0, 37, 7);
    value.function_mode = 2;
    const ax_u32 reuse[] = {AX_KEY_F2, AX_KEY_F5};
    assert(run(&value, reuse, 2) == CAS_UI_SAVE && value.cursor == 158 &&
           !strncmp(value.expression, factorial, 158) && !value.expression[158] &&
           !strcmp(value.answer, factorial));
    natural_view(&value, AXM_FRACTION);
    assert(sizeof(factorial) <= sizeof(value.answer));
    /* The constant complete result and its terminator fit in the checked destination. */
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    memcpy(value.answer, factorial, sizeof(factorial));
    assert(run(&value, save, 1) == CAS_UI_SAVE && !value.answer_page);
    exact_result_rows(factorial, 0, 51, 7);
    if (!fonts_mode)
      capture("result-100-factorial-all-digits");
    value.function_mode = 2;
    assert(run(&value, down, 2) == CAS_UI_SAVE && !value.answer_page);
  }
  native_fonts = 0;
  struct cas_view maximum = fresh();
  natural_view(&maximum, AXM_FRACTION);
  maximum.function_mode = 2;
  for (unsigned i = 0; i < sizeof(maximum.answer) - 1; ++i)
    maximum.answer[i] = (char)('0' + i % 10);
  maximum.answer[sizeof(maximum.answer) - 1] = 0;
  unsigned seen = 0;
  for (unsigned page = 0; page < 15; ++page) {
    assert(run(&maximum, page ? down : save, page ? 2 : 1) == CAS_UI_SAVE &&
           maximum.answer_page == page && !maximum.result_text);
    exact_result_rows(maximum.answer, page * 280u, 51, 7);
    seen += page < 14 ? 280 : 175;
  }
  assert(seen == 4095 && run(&maximum, down, 2) == CAS_UI_SAVE && maximum.answer_page == 14);
  struct cas_view restored = maximum;
  assert(run(&restored, up, 2) == CAS_UI_SAVE && restored.answer_page == 13 &&
         !strcmp(restored.answer, maximum.answer));
  restored.answer_page = 0;
  restored.result_text = 1;
  assert(run(&restored, down, 2) == CAS_UI_SAVE && restored.answer_page == 1 &&
         restored.result_text);
  assert(!strcmp(restored.answer, maximum.answer));
  struct cas_view compound = fresh();
  compound.function_mode = 2;
  strcpy(compound.answer, "12345678901234567890123456789012345678901234567890+(1/2)");
  const ax_u32 selected_fraction[] = {AX_KEY_DOWN, AX_KEY_RIGHT, AX_KEY_F5};
  assert(run(&compound, selected_fraction, 3) == CAS_UI_SAVE && !compound.result_text &&
         !compound.answer_page);
  capture("result-wide-compound-selection");
  const ax_u32 reuse_fraction[] = {AX_KEY_F2, AX_KEY_F5};
  assert(run(&compound, reuse_fraction, 2) == CAS_UI_SAVE && !strcmp(compound.expression, "(1/2)"));
}
static void home_handoff(void) {
  assert(!cas_home_length(NULL));
  const char* rejected[] = {"",
                            "+",
                            "-",
                            "*",
                            "/",
                            "^",
                            "^2",
                            "a\nb",
                            "a\n\n",
                            "a\tb",
                            "\x7f",
                            "\xc2\xa3",
                            "1234567890123456789012345678901"};
  for (unsigned i = 0; i < sizeof(rejected) / sizeof(*rejected); ++i)
    assert(!cas_home_length(rejected[i]));
  assert(cas_home_length("1/2") == 3 && cas_home_length("1/2\n") == 3);
  assert(cas_home_length("123456789012345678901234567890") == 30);
  assert(cas_home_length("123456789012345678901234567890\n") == 30);
  const ax_u32 absent[] = {AX_KEY_F4, AX_KEY_F2, AX_KEY_F6, AX_KEY_F5};
  struct cas_view value = fresh();
  strcpy(value.answer, "1/2\n");
  value.result_valid = 1;
  assert(run(&value, absent, 4) == CAS_UI_SAVE);
  home_enabled = 1;
  const ax_u32 cancel[] = {AX_KEY_F4, AX_KEY_F2, AX_KEY_F6, AX_KEY_F6, AX_KEY_F5};
  const ax_u32 send[] = {AX_KEY_F4, AX_KEY_F2, AX_KEY_F1};
  const ax_u32 enter[] = {AX_KEY_F4, AX_KEY_F2, 50};
  const ax_u32 invalid[] = {AX_KEY_F4, AX_KEY_F2, AX_KEY_F5};
  for (native_fonts = 0; native_fonts <= 2; ++native_fonts) {
    unsigned hints_before = home_ascii_hints;
    value = fresh();
    strcpy(value.answer, "1/2\n");
    value.result_valid = 1;
    waiting_capture = native_fonts ? NULL : "home-confirmation";
    capture_key = 2;
    assert(run(&value, cancel, 5) == CAS_UI_SAVE && !strcmp(value.answer, "1/2\n") &&
           !strcmp(value.expression, "1/3+1/6") && value.result_valid);
    assert(run(&value, send, 3) == CAS_UI_SEND_HOME && !strcmp(value.answer, "1/2\n"));
    assert(run(&value, enter, 3) == CAS_UI_SEND_HOME);
    assert(native_fonts != 1 || home_ascii_hints > hints_before);
    strcpy(value.answer, "123456789012345678901234567890\n");
    waiting_capture = "home-confirmation-30";
    capture_key = 2;
    assert(run(&value, send, 3) == CAS_UI_SEND_HOME &&
           !strcmp(value.answer, "123456789012345678901234567890\n"));
    value.result_valid = 0; /* An error message is never a result, even when short. */
    strcpy(value.answer, "allocator exhausted");
    assert(run(&value, invalid, 3) == CAS_UI_SAVE);
    value.result_valid = 1;
    for (unsigned i = 0; i < sizeof(rejected) / sizeof(*rejected); ++i) {
      size_t length = strlen(rejected[i]);
      assert(length < sizeof(value.answer));
      for (size_t n = 0; n <= length; ++n)
        value.answer[n] = rejected[i][n];
      assert(run(&value, invalid, 3) == CAS_UI_SAVE);
    }
  }
  home_enabled = native_fonts = 0;
}
static void natural_keyboard(void) {
  /* Ordinary physical input codes exercise the complete UI loop. These are
   * synthetic ABI tests; original-OS key/LCD acceptance is tracked separately. */
  struct cas_view value = fresh();
  value.natural = 1;
  const ax_u32 fractions[] = {AX_KEY_ON_C, 42, 30, 44, AX_KEY_RIGHT, 45, 42, 30, 39, AX_KEY_F1};
  assert(run(&value, fractions, sizeof(fractions) / sizeof(*fractions)) == CAS_UI_EVALUATE);
  assert(!strcmp(value.expression, "((1)/(3))+((1)/(6))"));
  const ax_u32 square_undo[] = {AX_KEY_ON_C, 43, 26, 41, AX_KEY_F3, AX_KEY_F1};
  assert(run(&value, square_undo, sizeof(square_undo) / sizeof(*square_undo)) == CAS_UI_EVALUATE);
  assert(!strcmp(value.expression, "2"));
  const ax_u32 ans[] = {AX_KEY_ON_C, 42, 45, 41, 49, AX_KEY_F1};
  assert(run(&value, ans, sizeof(ans) / sizeof(*ans)) == CAS_UI_EVALUATE);
  assert(!strcmp(value.expression, "1+last"));
  const ax_u32 nested[] = {AX_KEY_ON_C, 42, 30, 43, 30, 44, AX_KEY_F1};
  assert(run(&value, nested, sizeof(nested) / sizeof(*nested)) == CAS_UI_EVALUATE);
  assert(!strcmp(value.expression, "((1)/(((2)/(3))))"));
  const ax_u32 power[] = {AX_KEY_ON_C, 43, 27, 42, 30, 43, AX_KEY_F1};
  assert(run(&value, power, sizeof(power) / sizeof(*power)) == CAS_UI_EVALUATE);
  assert(!strcmp(value.expression, "((2)^(((1)/(2))))"));
  const ax_u32 decimal[] = {41, 50};
  assert(run(&value, decimal, 2) == CAS_UI_EVALUATE &&
         value.evaluation_mode == CAS_EVAL_APPROXIMATE);
  const ax_u32 exact[] = {50};
  assert(run(&value, exact, 1) == CAS_UI_EVALUATE && value.evaluation_mode == CAS_EVAL_EXACT);
  char session[CAS_SESSION_BYTES] = "last=quote(1/2)\n";
  test_session = session;
  value.function_mode = 2;
  value.result_valid = value.answer_is_ans = 1;
  value.answer_approximate = 0;
  strcpy(value.answer, "1/2\n");
  unsigned history_count = value.command_history.count;
  assert(run(&value, exact, 1) == CAS_UI_DISPLAY &&
         value.evaluation_mode == CAS_DISPLAY_APPROXIMATE);
  assert(!strcmp(session, "last=quote(1/2)\n") && !strcmp(value.answer, "1/2\n") &&
         value.command_history.count == history_count);
  value.answer_approximate = 1;
  assert(run(&value, exact, 1) == CAS_UI_DISPLAY && value.evaluation_mode == CAS_DISPLAY_EXACT);
  value.answer_is_ans = 0;
  const ax_u32 unrelated[] = {50, AX_KEY_F5};
  assert(run(&value, unrelated, 2) == CAS_UI_SAVE);
  test_session = NULL;
}
static void product_keys(void) {
  struct cas_view equation = fresh();
  equation.natural = 1;
  set_expression(&equation, "eq(x,2)");
  const ax_u32 solve_scalar[] = {AX_KEY_F1, 36, 42, AX_KEY_F1};
  assert(run(&equation, solve_scalar, 4) == CAS_UI_EVALUATE &&
         !strcmp(equation.expression, "solve(((x)-(2)),x)"));
  equation = fresh();
  equation.natural = 1;
  set_expression(&equation, "system(eq(x+y,3),eq(x-y,1))");
  const ax_u32 solve_system[] = {AX_KEY_F1, 36, 42, AX_KEY_RIGHT, 36, 43, AX_KEY_F1};
  assert(run(&equation, solve_system, 7) == CAS_UI_EVALUATE &&
         !strcmp(equation.expression, "solve(vector(((x+y)-(3)),((x-y)-(1))),vector(x,y))"));
  equation = fresh();
  equation.function_mode = 6;
  const ax_u32 singleton_matrix[] = {AX_KEY_DOWN, AX_KEY_LEFT, AX_KEY_F2, AX_KEY_F1};
  assert(run(&equation, singleton_matrix, 4) == CAS_UI_EVALUATE && equation.matrix_rows == 1 &&
         equation.matrix_columns == 1 && !strcmp(equation.expression, "matrix(vector(0))"));
  struct cas_view error = fresh();
  set_expression(&error, "1+)");
  strcpy(error.answer, "syntax error");
  error.natural = error.error_active = 1;
  error.error_offset = 2;
  error.cursor = 0;
  const ax_u32 repair[] = {43, AX_KEY_F1};
  assert(run(&error, repair, 2) == CAS_UI_EVALUATE && !error.natural &&
         !strcmp(error.expression, "1+2") && error.cursor == 3 && error.error_offset == UINT32_MAX);
  struct cas_view value = fresh();
  value.natural = 1;
  const ax_u32 sine[] = {AX_KEY_ON_C, 21, 42, AX_KEY_F1};
  assert(run(&value, sine, 4) == CAS_UI_EVALUATE && !strcmp(value.expression, "sin(1)"));
  const ax_u32 logarithm[] = {AX_KEY_ON_C, 25, 42, 47, 47, AX_KEY_F1};
  assert(run(&value, logarithm, 6) == CAS_UI_EVALUATE &&
         !strcmp(value.expression, "(log(100)/log(10))"));
  const ax_u32 tangent[] = {AX_KEY_ON_C, 41, 23, 42, AX_KEY_F1};
  assert(run(&value, tangent, 5) == CAS_UI_EVALUATE && !strcmp(value.expression, "arctan(1)"));
  const ax_u32 category[] = {17, AX_KEY_RIGHT, AX_KEY_RIGHT, AX_KEY_F5};
  assert(run(&value, category, 4) == CAS_UI_SAVE && value.function_mode == 1 &&
         value.selected == 12);
  capture("function-trigonometry-category");
  struct cas_view lists = fresh();
  lists.expression[0] = 0;
  lists.cursor = 0;
  lists.function_mode = 1;
  const ax_u32 list_category[] = {AX_KEY_LEFT, AX_KEY_F2, AX_KEY_F5};
  assert(run(&lists, list_category, 3) == CAS_UI_SAVE && !strcmp(lists.expression, "length("));
  const char* list_calls[] = {"item(", "append(", "concat("};
  for (unsigned i = 0; i < 3; ++i) {
    lists = fresh();
    lists.expression[0] = 0;
    lists.cursor = 0;
    lists.function_mode = 1;
    lists.selected = 34 + i;
    const ax_u32 choose[] = {AX_KEY_F2, AX_KEY_F5};
    assert(run(&lists, choose, 2) == CAS_UI_SAVE && !strcmp(lists.expression, list_calls[i]));
  }
  /* Public function IDs stay stable. New operations are reachable through
   * the actual category/navigation loop, including the last scroll row. */
  const ax_u32 ode_menu[] = {AX_KEY_RIGHT, AX_KEY_DOWN, AX_KEY_DOWN, AX_KEY_DOWN,
                             AX_KEY_DOWN,  AX_KEY_DOWN, AX_KEY_DOWN, AX_KEY_F5};
  value = fresh();
  value.expression[0] = 0;
  value.cursor = 0;
  value.function_mode = 1;
  assert(run(&value, ode_menu, 8) == CAS_UI_SAVE && value.selected == 37);
  capture("function-linear-ode");
  const ax_u32 insert_new[] = {AX_KEY_F2, AX_KEY_F5};
  assert(run(&value, insert_new, 2) == CAS_UI_SAVE && !strcmp(value.expression, "dsolve("));
  value = fresh();
  value.natural = 1;
  set_expression(&value, "1");
  value.cursor = 1;
  value.function_mode = 1;
  value.selected = 37;
  /* Fill all four natural fields with UI-only placeholders. The engine's
   * dependent-function/domain contracts are covered by the ODE phase tests. */
  const ax_u32 ode_fields[] = {AX_KEY_F2, 43, AX_KEY_RIGHT, 44, AX_KEY_RIGHT, 37, AX_KEY_F1};
  assert(run(&value, ode_fields, 7) == CAS_UI_EVALUATE && value.natural &&
         !strcmp(value.expression, "dsolve(1,2,3,4)"));
  const char* matrix_new[] = {"invg(", "eigenval(", "eigenvec("};
  const char* matrix_capture[] = {"function-gaussian-inverse", "function-symmetric-values",
                                  "function-symmetric-vectors"};
  for (unsigned i = 0; i < 3; ++i) {
    value = fresh();
    value.expression[0] = 0;
    value.cursor = 0;
    value.function_mode = 1;
    ax_u32 keys[13] = {AX_KEY_RIGHT, AX_KEY_RIGHT, AX_KEY_RIGHT, AX_KEY_RIGHT};
    unsigned used = 4;
    for (unsigned down = 0; down < 4 + i; ++down)
      keys[used++] = AX_KEY_DOWN;
    keys[used++] = AX_KEY_F5;
    assert(run(&value, keys, used) == CAS_UI_SAVE && value.selected == 38 + i);
    capture(matrix_capture[i]);
    assert(run(&value, insert_new, 2) == CAS_UI_SAVE && !strcmp(value.expression, matrix_new[i]));
  }
  char session[CAS_SESSION_BYTES] = "a=quote(1/3)\nf(t)=t+1\nlast=quote(7)\n";
  test_session = session;
  const ax_u32 edit[] = {16, AX_KEY_F2, 43, AX_KEY_F1};
  assert(run(&value, edit, 4) == CAS_UI_EVALUATE && !strcmp(value.expression, "a=2") &&
         !value.natural);
  assert(!strcmp(session, "a=quote(1/3)\nf(t)=t+1\nlast=quote(7)\n"));
  value.natural = 1;
  const ax_u32 use_function[] = {AX_KEY_ON_C, 16, AX_KEY_DOWN, AX_KEY_F1, 43, AX_KEY_F1};
  assert(run(&value, use_function, 6) == CAS_UI_EVALUATE && !strcmp(value.expression, "f(2)"));
  const ax_u32 remove_function[] = {16, AX_KEY_DOWN, AX_KEY_F3, AX_KEY_F1, AX_KEY_F6, AX_KEY_F5};
  assert(run(&value, remove_function, 6) == CAS_UI_SAVE);
  assert(!strcmp(session, "a=quote(1/3)\nlast=quote(7)\n"));
  const ax_u32 remove_scalar[] = {16, AX_KEY_F3, AX_KEY_F1, AX_KEY_F6, AX_KEY_F5};
  assert(run(&value, remove_scalar, 5) == CAS_UI_SAVE && !strcmp(session, "last=quote(7)\n"));
  const ax_u32 create[] = {16, AX_KEY_F4, 39, AX_KEY_F1};
  assert(run(&value, create, 4) == CAS_UI_EVALUATE && !strcmp(value.expression, "a=6"));
  assert(!strcmp(session, "last=quote(7)\n"));
  test_session = NULL;
}
static void binding_keys(void) {
  /* The phase fixture supplies formatter output, not an engine or OS result.
   * Its purpose is to prove physical-key consumption and complete source use. */
  struct cas_view value = fresh();
  value.natural = 1;
  strcpy(value.answer, "7/3\n");
  value.result_valid = value.answer_is_ans = 1;
  char session[CAS_SESSION_BYTES] =
      "a=quote(axvalue(\"typed-a\"))\nb=quote(axvalue(\"typed-b\"))\nlast=quote(7/3)\n";
  char unchanged[sizeof(session)];
  /* Both fixed object extents are identical; the fill excludes the separately written terminator.
   */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(unchanged, session, sizeof(session));
  test_session = session;
  const ax_u32 open[] = {16};
  assert(run(&value, open, 1) == CAS_UI_BINDING);
  assert(value.binding_action == CAS_BINDING_PREVIEW && value.binding_choice == 0 &&
         value.binding_begin == 0 && value.binding_length == 1 &&
         value.evaluation_mode == CAS_BINDING_SOURCE);
  assert(!strcmp(value.expression, "1/3+1/6") && !strcmp(value.answer, "7/3\n") &&
         !value.command_history.count && !value.notebook_pending &&
         !memcmp(session, unchanged, sizeof(session)));
  value.binding_status = 0;
  test_binding = "list(0.70710678118654746,matrix(vector(1)),\"ok\")\n";
  const ax_u32 edit[] = {AX_KEY_F2, AX_KEY_F5};
  assert(run(&value, edit, 2) == CAS_UI_SAVE && !value.natural &&
         !strcmp(value.expression, "a=list(0.70710678118654746,matrix(vector(1)),\"ok\")") &&
         value.cursor == 2 && value.replace_end == strlen(value.expression));
  assert(!value.binding_action && !value.command_history.count && !value.notebook_pending &&
         !strcmp(value.answer, "7/3\n") && !memcmp(session, unchanged, sizeof(session)));
  test_binding = NULL;
  assert(run(&value, open, 1) == CAS_UI_BINDING);
  value.binding_status = AX_E_RESOURCE;
  const ax_u32 failed_edit[] = {AX_KEY_F2, AX_KEY_F6, AX_KEY_F5};
  char input[CAS_EXPRESSION_BYTES];
  /* Both fixed object extents are identical; the fill excludes the separately written terminator.
   */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(input, value.expression, sizeof(input));
  assert(run(&value, failed_edit, 3) == CAS_UI_SAVE &&
         !memcmp(input, value.expression, sizeof(input)) &&
         !memcmp(session, unchanged, sizeof(session)) && !value.binding_action);
  assert(run(&value, open, 1) == CAS_UI_BINDING);
  value.binding_status = 0;
  test_binding = "list(1)\n";
  const ax_u32 next[] = {AX_KEY_DOWN};
  assert(run(&value, next, 1) == CAS_UI_BINDING && value.binding_choice == 1 &&
         value.binding_begin == strlen("a=quote(axvalue(\"typed-a\"))\n"));
  test_binding = "matrix(vector(2,3))\n";
  assert(run(&value, edit, 2) == CAS_UI_SAVE && !strcmp(value.expression, "b=matrix(vector(2,3))"));
  test_binding = NULL;
  /* A complete returned value which cannot fit with its assignment prefix
   * leaves the user's input intact; no clipped assignment reaches Calc. */
  assert(run(&value, open, 1) == CAS_UI_BINDING);
  char oversized[CAS_ANSWER_BYTES];
  /* Both fixed object extents are identical; the fill excludes the separately written terminator.
   */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(oversized, '7', sizeof(oversized) - 1);
  oversized[sizeof(oversized) - 1] = 0;
  test_binding = oversized;
  /* Both fixed object extents are identical; the fill excludes the separately written terminator.
   */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(input, value.expression, sizeof(input));
  assert(run(&value, failed_edit, 3) == CAS_UI_SAVE &&
         !memcmp(input, value.expression, sizeof(input)));
  test_binding = value.answer;
  assert(run(&value, open, 0) == AX_E_ARGUMENT);
  test_binding = session;
  assert(run(&value, open, 0) == AX_E_ARGUMENT);
  test_binding = test_session = NULL;
}
static void variables_repaint(void) {
  struct cas_view value = fresh();
  value.natural = 0;
  set_expression(&value, "a");
  value.cursor = 1;
  strcpy(value.answer, "6\n");
  strcpy(value.message, "Input and complete result recalled");
  char session[CAS_SESSION_BYTES] = "a=quote(9)\ni=quote(sqrt(-1))\ne=quote(exp(1))\n";
  test_session = session;
  variables_repaint_probe = 1;
  const ax_u32 sequence[] = {16, AX_KEY_RIGHT, AX_KEY_F6, AX_KEY_F5};
  assert(run(&value, sequence, 4) == CAS_UI_SAVE && !variables_repaint_probe);
  test_session = NULL;
}
static void acceptance_case(FILE* output, const char* name, const ax_u32* sequence, unsigned count,
                            const char* answer) {
  struct cas_view value = fresh();
  value.natural = 1;
  assert(run(&value, sequence, count) == CAS_UI_EVALUATE);
  struct axme_editor model;
  const struct axme_allocator allocator = {&token, editor_alloc_fixture, editor_free_fixture};
  assert(!axme_init(&model, &allocator, 32, CAS_MATH_NODES));
  if (value.math_checkpoint_bytes)
    assert(!axme_checkpoint_import(&model, value.math_checkpoint, value.math_checkpoint_bytes));
  else
    assert(axme_load(&model, value.expression, strlen(value.expression), 0) >= 0);
  if (output) {
    /* Fixed format and bounded fixture strings; snprintf results are checked before use. */
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    fprintf(output, "{\"name\":\"%s\",\"keys\":[", name);
    for (unsigned i = 0; i < count; ++i)
      /* Fixed format and bounded fixture strings; snprintf results are checked before use. */
      // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
      fprintf(output, "%s%u", i ? "," : "", sequence[i]);
    /* Fixed format and bounded fixture strings are written to a stream, not a memory buffer. */
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    fprintf(output,
            "],\"cas_source\":\"%s\",\"expected_answer\":\"%s\",\"cursor_field\":\"%s\",\"cursor_"
            "offset\":%u,\"outside_structure\":%s}\n",
            value.expression, answer, model.tree.nodes[model.tree.selected].text, model.tree.cursor,
            model.boundary_node != AXM_NONE ? "true" : "false");
  }
  axme_destroy(&model);
  assert(!editor_live);
}
static void acceptance_keys(void) {
  FILE* output = NULL;
  const char* folder = getenv("CAS_UI_CAPTURE_DIR");
  if (folder) {
    char path[512];
    /* Fixed format and bounded fixture strings; snprintf results are checked before use. */
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    int bytes = snprintf(path, sizeof(path), "%s/product-keys.jsonl", folder);
    assert(bytes > 0 && (size_t)bytes < sizeof(path));
    output = fopen(path, "wb");
    assert(output);
  }
#define ACCEPT(name, expected, ...)                                                                \
  do {                                                                                             \
    const ax_u32 sequence[] = {__VA_ARGS__};                                                       \
    acceptance_case(output, name, sequence, sizeof(sequence) / sizeof(*sequence), expected);       \
  } while (0)
  ACCEPT("fraction", "1/2", 46, 42, 30, 44, 10, 45, 42, 30, 39, 0);
  ACCEPT("fraction-exponent", "2^(1/2)", 46, 43, 27, 42, 30, 43, 0);
  ACCEPT("cube-root", "2", 46, 33, 41, 27, 44, 0);
  ACCEPT("bounded-integral", "1/2", 46, 36, 42, 1, 15, 15, 15, 15, 0, 47, 10, 42, 10, 36, 42, 0);
  ACCEPT("composite-second-derivative", "2 cos(x^2) - 4 x^2 sin(x^2)", 46, 36, 42, 26, 21, 41, 9,
         41, 9, 41, 9, 41, 9, 1, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 0, 36, 42, 10, 10,
         2, 43, 0);
  ACCEPT("rational-limit", "2", 46, 36, 42, 26, 40, 42, 41, 9, 41, 9, 41, 9, 30, 36, 42, 40, 42, 10,
         1, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 0, 36, 42, 10, 42, 0);
  ACCEPT("factorial-200", "375 decimal digits", 46, 3, 9, 0, 46, 43, 47, 47, 15, 15, 15, 15, 15, 15,
         15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 1, 0);
  ACCEPT("sum", "6", 46, 36, 42, 1, 15, 15, 15, 15, 15, 0, 42, 10, 44, 10, 36, 42, 0);
  ACCEPT("product", "24", 46, 36, 42, 1, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 0, 42,
         10, 37, 10, 36, 42, 0);
  ACCEPT("matrix-cell-edit", "((1,9),(3,4))", 46, 42, 1, 15, 15, 15, 0, 43, 10, 44, 10, 37, 9, 2,
         34, 0);
  ACCEPT("solve-equation", "(-1,1)", 46, 36, 42, 26, 40, 42, 41, 9, 41, 9, 41, 9, 1, 15, 15, 15, 15,
         15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 0, 47, 10, 17, 15, 15, 15, 0, 36, 42,
         0);
#undef ACCEPT
  if (output)
    assert(!fclose(output));
}
static void aggregate_dialects(void) {
  const char* sources[] = {"sum(x,1,3,x)", "product(x,1,4,x)"};
  for (unsigned i = 0; i < 2; ++i) {
    struct cas_view value = fresh();
    /* Fixed format and bounded fixture strings; snprintf results are checked before use. */
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    assert(snprintf(value.expression, CAS_EXPRESSION_BYTES, "%s", sources[i]) > 0);
    value.cursor = (uint32_t)strlen(value.expression);
    const ax_u32 style_and_evaluate[] = {AX_KEY_F4, AX_KEY_UP, AX_KEY_F1, AX_KEY_F1};
    assert(run(&value, style_and_evaluate, 4) == CAS_UI_EVALUATE && value.natural &&
           !strcmp(value.expression, sources[i]));
    /* Reenter without a checkpoint, as a recalled linear source would. */
    value.math_checkpoint_bytes = 0;
    const ax_u32 evaluate[] = {AX_KEY_F1};
    assert(run(&value, evaluate, 1) == CAS_UI_EVALUATE && !strcmp(value.expression, sources[i]));
    assert(run(&value, style_and_evaluate, 4) == CAS_UI_EVALUATE && !value.natural &&
           !strcmp(value.expression, sources[i]));
    value = fresh();
    value.natural = 1;
    /* Fixed format and bounded fixture strings; snprintf results are checked before use. */
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    assert(snprintf(value.expression, CAS_EXPRESSION_BYTES, "x") == 1);
    value.cursor = 1;
    value.function_mode = 1;
    value.selected = i ? 24 : 15;
    const ax_u32 fill[] = {AX_KEY_F2,    42, AX_KEY_RIGHT, i ? 37u : 44u,
                           AX_KEY_RIGHT, 36, 42,           AX_KEY_F1};
    assert(run(&value, fill, 8) == CAS_UI_EVALUATE && !strcmp(value.expression, sources[i]));
  }
}
static void locale_text(char* destination, size_t capacity, const char* source) {
  size_t bytes = strlen(source) + 1u;
  assert(bytes <= capacity);
  /* Tail canaries check that rendering preserves the entire wire fields. */
  for (size_t i = 0; i < capacity; ++i)
    destination[i] = i < bytes ? source[i] : 'Z';
}
static void localized_engine_messages(void) {
  static const struct {
    const char* original;
    const char* chinese;
  } errors[] =
      {
          {"numeric resource unavailable", "数值运算资源不可用"},
          {"integral resource unavailable", "积分运算资源不可用"},
          {"memory exhausted", "内存不足"},
          {"memory budget exhausted", "已达内存额度"},
          {"allocator exhausted", "可用内存不足"},
          {"nroots: numeric resource unavailable", "数值求根资源不可用"},
          {"nroots: convergence error", "数值求根未收敛"},
          {"nsolve: endpoint values must have opposite signs", "区间端点函数值须异号"},
          {"eigen: numeric resource unavailable", "特征分解资源不可用"},
          {"eigen: matrix is not symmetric", "需要对称矩阵"},
          {"eigen: accuracy could not be certified", "特征分解未通过精度检查"},
      },
    statuses[] = {
        {"Previous variables kept", "已保留原变量"},
        {"Display unavailable; result kept", "暂时无法显示；已保留结果"},
        {"Decimal unavailable; exact shown", "小数不可用；显示精确结果"},
        {"Value preview unavailable; value kept", "暂时无法预览；保留变量值"},
        {"Future engine status", "Future engine status"},
    };
  const ax_u32 save[] = {AX_KEY_F5};
  /* Include both explicit language overrides and Chinese requested without
   * native fonts: that last case must retain the complete English fallback. */
  for (unsigned mode = 0; mode < 5; ++mode) {
    native_fonts = mode == 3 ? 1 : mode == 4 ? 2 : mode;
    information_shape = mode == 0 || mode >= 3 ? 2 : 0;
    preferred_language = mode == 4 ? AX_UI_LANGUAGE_ENGLISH : AX_UI_LANGUAGE_CHINESE;
    unsigned chinese = mode == 2 || mode == 3;
    struct cas_view value = fresh();
    value.result_text = 1;
    value.error_active = 1;
    for (size_t i = 0; i < sizeof(errors) / sizeof(errors[0]); ++i) {
      locale_text(value.answer, sizeof(value.answer), errors[i].original);
      locale_text(value.message, sizeof(value.message), "");
      struct cas_view unchanged = value;
      locale_unchanged = &unchanged;
      locale_result_label = chinese ? errors[i].chinese : NULL;
      unsigned calls = locale_result_calls, raw = locale_raw_checks, native = native_calls;
      assert(run(&value, save, 1) == CAS_UI_SAVE);
      assert(locale_raw_checks == raw + 1);
      assert(!memcmp(value.answer, unchanged.answer, sizeof(value.answer)));
      assert(locale_result_calls == calls + chinese);
      if (!chinese)
        exact_result_rows(errors[i].original, 0, 37, 7);
      if (!native_fonts)
        assert(native_calls == native);
      locale_unchanged = NULL;
      locale_result_label = NULL;
    }
    /* Unknown/suffixed errors are literal; an ordinary result that happens
     * to contain a known error string must not be translated either. */
    const char* literal[] = {"numeric resource unavailable (vendor detail)",
                             "numeric resource unavailable", "1/3+sqrt(2)\n"};
    for (unsigned i = 0; i < sizeof(literal) / sizeof(literal[0]); ++i) {
      value.error_active = i == 0;
      value.result_valid = i != 0;
      locale_text(value.answer, sizeof(value.answer), literal[i]);
      locale_text(value.message, sizeof(value.message), "");
      struct cas_view unchanged = value;
      locale_unchanged = &unchanged;
      unsigned raw = locale_raw_checks, calls = locale_result_calls;
      assert(run(&value, save, 1) == CAS_UI_SAVE);
      assert(locale_raw_checks == raw + 1 && locale_result_calls == calls);
      exact_result_rows(literal[i], 0, 37, 7);
      locale_unchanged = NULL;
    }
    for (size_t i = 0; i < sizeof(statuses) / sizeof(statuses[0]); ++i) {
      /* Reuse both natural and linear status locations. */
      value.natural = (unsigned)(i & 1u);
      locale_text(value.answer, sizeof(value.answer), "1/3");
      locale_text(value.message, sizeof(value.message), statuses[i].original);
      struct cas_view unchanged = value;
      locale_unchanged = &unchanged;
      locale_status_label = chinese ? statuses[i].chinese : statuses[i].original;
      unsigned calls = locale_status_calls, raw = locale_raw_checks, native = native_calls;
      assert(run(&value, save, 1) == CAS_UI_SAVE);
      assert(locale_raw_checks == raw + 1);
      assert(locale_status_calls == calls + (native_fonts != 0));
      assert(!memcmp(value.answer, unchanged.answer, sizeof(value.answer)));
      if (!native_fonts)
        assert(native_calls == native);
      locale_unchanged = NULL;
      locale_status_label = NULL;
    }
  }
  /* A second frame in the same overlay must clear native pixels absent from
   * the mono diff. Exercise both result bands without modifying wire data. */
  native_fonts = 2;
  information_shape = 0;
  for (unsigned natural = 0; natural < 2; ++natural) {
    struct cas_view value = fresh();
    value.natural = natural;
    value.result_text = value.error_active = 1;
    locale_text(value.answer, sizeof(value.answer), "numeric resource unavailable");
    /* Right clears the status by contract. Start it empty so all raw bytes,
     * including the canary tail, must remain unchanged across that key. */
    locale_text(value.message, sizeof(value.message), "");
    struct cas_view unchanged = value;
    locale_unchanged = &unchanged;
    locale_result_label = "数值运算资源不可用";
    const ax_u32 repaint[] = {AX_KEY_RIGHT, AX_KEY_F5};
    unsigned calls = locale_result_calls;
    assert(run(&value, repaint, 2) == CAS_UI_SAVE);
    assert(locale_result_calls == calls + 2);
    assert(!memcmp(value.answer, unchanged.answer, sizeof(value.answer)));
    assert(!memcmp(value.message, unchanged.message, sizeof(value.message)));
    locale_unchanged = NULL;
    locale_result_label = NULL;
  }
  native_fonts = information_shape = preferred_language = 0;
}
int main(void) {
  int object_contract = cas_objects_test();
  /* The fixture prints only a fixed format and its bounded source line. */
  if (object_contract)
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    fprintf(stderr, "Original-object contract failed at line %d\n", object_contract);
  assert(!object_contract);
  localized_engine_messages();
  natural_keyboard();
  product_keys();
  binding_keys();
  variables_repaint();
  acceptance_keys();
  aggregate_dialects();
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
  for (unsigned y = 37; y < 102; ++y)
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
    char before[CAS_MATH_CHECKPOINT_BYTES];
    /* Exact local object bounds deliberately exercise copies and poisoned input. */
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    memcpy(before, view.math_checkpoint, sizeof(before));
    assert(run(&view, save, 1) == CAS_UI_SAVE);
    assert(!memcmp(before, view.math_checkpoint, view.math_checkpoint_bytes + 1));
    if (kinds[i] == AXM_INTEGRAL || kinds[i] == AXM_SUM) {
      const unsigned char lower[5] = {7, 1, 7, 1, 7};
      const unsigned char upper[5] = {5, 5, 7, 1, 1};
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
  natural_empty_selected(&view);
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
  assert(view.heap_budget == CAS_ENGINE_HEAP_BUDGET);
  const ax_u32 workspace_large[] = {AX_KEY_F4, AX_KEY_F5, AX_KEY_DOWN, AX_KEY_F1, AX_KEY_F5};
  waiting_capture = "workspace-48";
  capture_key = 3;
  assert(run(&view, workspace_large, 5) == CAS_UI_SAVE &&
         view.heap_budget == CAS_ENGINE_HEAP_LARGE && !strcmp(view.expression, "1/3+1/6") &&
         !strcmp(view.answer, "1/2"));
  /* Applying changes the status message; every pane and footer must repaint. */
  assert(!memcmp(saved_raster, raster, 103u * 256u) &&
         !memcmp(saved_raster + 115u * 256u, raster[115], 12u * 256u));
  /* A new UI phase rebuilds the selector from the durable POD choice. Cancel
   * must keep the old limit; applying 32 KiB is an explicit reversible action. */
  const ax_u32 workspace_cancel[] = {AX_KEY_F4, AX_KEY_F5, AX_KEY_UP, AX_KEY_F6, AX_KEY_F5};
  assert(run(&view, workspace_cancel, 5) == CAS_UI_SAVE &&
         view.heap_budget == CAS_ENGINE_HEAP_LARGE);
  const ax_u32 workspace_default[] = {AX_KEY_F4, AX_KEY_F5, AX_KEY_UP, AX_KEY_F1, AX_KEY_F5};
  assert(run(&view, workspace_default, 5) == CAS_UI_SAVE &&
         view.heap_budget == CAS_ENGINE_HEAP_BUDGET);
  assert(!memcmp(saved_raster, raster, 103u * 256u) &&
         !memcmp(saved_raster + 115u * 256u, raster[115], 12u * 256u));
  const ax_u32 function_menu[] = {AX_KEY_ON_C, AX_KEY_F4, AX_KEY_DOWN, 50, AX_KEY_F2, AX_KEY_F5};
  waiting_capture = "functions";
  capture_key = 4;
  assert(run(&view, function_menu, 6) == CAS_UI_SAVE && view.function_mode == 0 &&
         !strcmp(view.expression, "factor("));
  const ax_u32 calculate_from_picker[] = {AX_KEY_F1};
  assert(run(&view, calculate_from_picker, 1) == CAS_UI_EVALUATE && !view.function_mode);
  const ax_u32 template_menu[] = {AX_KEY_ON_C, AX_KEY_F4, AX_KEY_DOWN, AX_KEY_DOWN,
                                  AX_KEY_DOWN, AX_KEY_F1, AX_KEY_F2,   AX_KEY_F5};
  waiting_capture = "templates";
  capture_key = 6;
  assert(run(&view, template_menu, 8) == CAS_UI_SAVE && view.function_mode == 0 && view.natural);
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
  memset(view.expression, 'x', CAS_EXPRESSION_BYTES - 1);
  view.expression[CAS_EXPRESSION_BYTES - 1] = 0;
  view.cursor = CAS_EXPRESSION_BYTES - 1;
  history_push(&view.command_history, view.expression);
  view.function_mode = 4;
  assert(run(&view, save, 1) == CAS_UI_SAVE && !view.command_history.count);
  /* Full results remain editable across a complete UI module reentry. */
  const unsigned reused_lengths[] = {375, CAS_EXPRESSION_BYTES - 1u};
  for (unsigned test = 0; test < 2; ++test) {
    unsigned length = reused_lengths[test];
    struct cas_view reused = fresh();
    /* Both fixed object extents are identical; the fill excludes the separately written terminator.
     */
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    memset(reused.answer, '7', length);
    reused.answer[length] = 0;
    reused.function_mode = 2;
    const ax_u32 copy[] = {AX_KEY_F2, AX_KEY_F5};
    assert(run(&reused, copy, 2) == CAS_UI_SAVE && strlen(reused.expression) == length &&
           !strcmp(reused.expression, reused.answer));
    if (length == CAS_EXPRESSION_BYTES - 1u) {
      const ax_u32 full[] = {42, AX_KEY_F5};
      assert(run(&reused, full, 2) == CAS_UI_SAVE && strlen(reused.expression) == length &&
             !strcmp(reused.expression, reused.answer));
    }
    const ax_u32 revise[] = {20, 42, AX_KEY_F1};
    assert(run(&reused, revise, 3) == CAS_UI_EVALUATE && strlen(reused.expression) == length &&
           reused.expression[length - 1u] == '1');
  }
  struct cas_view unsupported = fresh();
  strcpy(unsupported.answer, "unknown{a;b}\n");
  unsupported.function_mode = 2;
  const ax_u32 copy_linear[] = {AX_KEY_F2, AX_KEY_F5};
  assert(run(&unsupported, copy_linear, 2) == CAS_UI_SAVE &&
         !strcmp(unsupported.expression, "unknown{a;b}"));
  natural_view(&view, AXM_INTEGRAL);
  view.function_mode = 2;
  view.result_text = 1;
  view.selected = 0;
  strcpy(view.answer, "a\nb\nc\nd\ne\nf\ng\nh\ni\nj\n");
  const ax_u32 text_pages[] = {AX_KEY_DOWN, AX_KEY_DOWN, AX_KEY_DOWN, AX_KEY_DOWN, AX_KEY_F5};
  assert(run(&view, text_pages, 5) == CAS_UI_SAVE && view.answer_page == 1);
  capture("natural-result-text-page");
  long_results();
  pane_transitions();
  home_handoff();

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
    view = fresh();
    assert(run(&view, workspace_large, 5) == CAS_UI_SAVE &&
           view.heap_budget == CAS_ENGINE_HEAP_LARGE);
    assert(run(&view, workspace_cancel, 5) == CAS_UI_SAVE &&
           view.heap_budget == CAS_ENGINE_HEAP_LARGE);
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
  native_fonts = 1;
  view = fresh();
  const ax_u32 open_objects[] = {AX_KEY_F4, AX_KEY_UP, AX_KEY_UP, AX_KEY_F1, AX_KEY_F5};
  assert(run(&view, open_objects, 5) == CAS_UI_SAVE && !strcmp(view.expression, "1/3+1/6"));
  assert(unavailable_object_messages == 1 && !original_reads);
  objects_enabled = 1;
  view = fresh();
  const ax_u32 import_scalar[] = {AX_KEY_F4, AX_KEY_UP, AX_KEY_UP, AX_KEY_F1, AX_KEY_F1, AX_KEY_F5};
  assert(run(&view, import_scalar, 6) == CAS_UI_SAVE && !strcmp(view.expression, "314159"));
  assert(original_reads == 1 && !view.natural && !view.function_mode && view.cursor == 6);
  view = fresh();
  const ax_u32 import_list[] = {AX_KEY_F4,    AX_KEY_UP,    AX_KEY_UP,   AX_KEY_F1, AX_KEY_RIGHT,
                                AX_KEY_RIGHT, AX_KEY_RIGHT, AX_KEY_DOWN, AX_KEY_F1, AX_KEY_F5};
  assert(run(&view, import_list, 10) == CAS_UI_SAVE && !strcmp(view.expression, "list(2,4,8)"));
  assert(original_reads == 4);
  original_lazy = 1;
  view = fresh();
  natural_view(&view, AXM_FRACTION);
  const ax_u32 lazy_list[] = {AX_KEY_F4,    AX_KEY_UP,    AX_KEY_UP, AX_KEY_F1, AX_KEY_RIGHT,
                              AX_KEY_RIGHT, AX_KEY_RIGHT, AX_KEY_F1, AX_KEY_F6, AX_KEY_F5};
  unsigned reads_before = original_reads;
  assert(run(&view, lazy_list, 10) == CAS_UI_SAVE && !strcmp(view.expression, "1/3+1/6"));
  assert(view.natural && original_reads == reads_before && lazy_object_messages >= 1);
  original_lazy = 0;
  /* Reentry reconstructs the optional provider; no borrowed table or object
   * pointer is stored in the phase's pointer-free view. */
  objects_enabled = 0;
  view = fresh();
  assert(run(&view, open_objects, 5) == CAS_UI_SAVE && unavailable_object_messages == 2);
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
  bad.expression = NULL;
  assert(cas_ui_entry(&api, &bad) == AX_E_ARGUMENT && surface_calls == before_calls);
  bad = view;
  bad.expression_capacity = CAS_EXPRESSION_BYTES - 1u;
  assert(cas_ui_entry(&api, &bad) == AX_E_ARGUMENT && surface_calls == before_calls);
  bad = view;
  bad.expression = bad.answer;
  assert(cas_ui_entry(&api, &bad) == AX_E_ARGUMENT && surface_calls == before_calls);
  bad = view;
  bad.expression = bad.math_checkpoint;
  assert(cas_ui_entry(&api, &bad) == AX_E_ARGUMENT && surface_calls == before_calls);
  bad = view;
  bad.math_checkpoint = NULL;
  assert(cas_ui_entry(&api, &bad) == AX_E_ARGUMENT && surface_calls == before_calls);
  bad = view;
  bad.math_checkpoint = bad.answer;
  assert(cas_ui_entry(&api, &bad) == AX_E_ARGUMENT && surface_calls == before_calls);
  bad = view;
  bad.cursor = 999;
  assert(cas_ui_entry(&api, &bad) == AX_E_TYPE && surface_calls == before_calls);
  bad = view;
  bad.heap_budget = 65536;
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
  char rejected_checkpoint[CAS_MATH_CHECKPOINT_BYTES];
  assert(bad.math_checkpoint_bytes < sizeof(rejected_checkpoint));
  for (size_t i = 0; i <= bad.math_checkpoint_bytes; ++i)
    rejected_checkpoint[i] = bad.math_checkpoint[i];
  bad.math_checkpoint = rejected_checkpoint;
  bad.math_checkpoint[0] = '?';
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
         "supervisor-borrowed checkpoint; view=%zu bytes; restores=%u\n",
         sizeof(view), restored);
  return 0;
}
