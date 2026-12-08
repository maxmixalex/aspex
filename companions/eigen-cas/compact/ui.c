/* SPDX-License-Identifier: GPL-2.0-or-later
 * Eigenmath-derived companion, not the Prizm port by gbl08ma.
 * Uses only public Aspex API; software1-bit buffer is owned by this app. */
#include "phase.h"
#include "format.h"
#ifdef AX_API_V1_8_BYTES
#include "aspex_display.h"
#endif
#include "ax_mathui.h"
#include "ax_mathdoc.h"
#include "history.h"
#include "ax_softgfx.h"
#include <string.h>

/* Rev19148 physical codes already used by the maintained Shell editor.
 * Operators without a verified physical mapping remain in the visible picker. */
#define KEY_DELETE 20u
#define KEY_ALPHA 36u
#define KEY_SHIFT 41u
#define KEY_ENTER 50u
#define INPUT_ALPHA 1u
#define INPUT_LOCK 2u
#define INPUT_UPPER 4u

static unsigned char pixels[32u * 127u];
static unsigned char previous_pixels[32u * 127u];
static int previous_valid;
static struct axg_image canvas = {pixels, sizeof(pixels), 32, 256, 127, AXG_MONO1};
static const char characters[] = "0123456789+-*/^(),.=<>![] "
                                 "xyzabcdefghijklmnopqrstuvwABCDEFGHIJKLMNOPQRSTUVWXYZ";
static const char* functions[] = {"factor(", "expand(", "simplify(", "d(",   "integral(", "defint(",
                                  "roots(",  "nroots(", "inv(",      "det(", "inner(",    "float(",
                                  "sin(",    "cos(",    "sqrt(",     "sum(", "clear"};
static const struct ax_api* api;
static void* surface;
static struct cas_view* view;
static int display_failed;
/* Natural input and source documents are laid out at separate times. The
 * selected editable nodes live in cas_view; these rebuilt layouts never do. */
static union {
  struct {
    struct axd_document doc;
    struct axd_node nodes[AXD_MAX_NODES];
    struct axd_box boxes[AXD_MAX_NODES];
    uint8_t workspace[AXD_MAX_NODES];
  } source;
  struct {
    struct axm_box boxes[CAS_MATH_NODES];
    uint8_t workspace[CAS_MATH_NODES];
  } natural;
} scratch;
static struct axm_tree math_tree;
static const enum axm_kind math_kinds[] = {AXM_FRACTION, AXM_POWER, AXM_ROOT, AXM_MATRIX2,
                                           AXM_INTEGRAL, AXM_SUM,   AXM_ROW};
static const char* math_names[] = {"Fraction",          "Power", "Square root", "2x2 matrix",
                                   "Definite integral", "Sum",   "Join fields"};
static void math_text(void* ctx, int32_t x, int32_t y, const char* s, size_t n) {
  axg_text(ctx, x, y - 7, s, n, 255);
}
static void math_line(void* ctx, int32_t x, int32_t y, int32_t x2, int32_t y2) {
  int32_t dx = x2 > x ? x2 - x : x - x2, sx = x < x2 ? 1 : -1, dy = y2 > y ? y - y2 : y2 - y,
          sy = y < y2 ? 1 : -1, error = dx + dy;
  for (;;) {
    axg_pixel(ctx, x, y, 255);
    if (x == x2 && y == y2)
      break;
    int32_t e = 2 * error;
    if (e >= dy) {
      error += dy;
      x += sx;
    }
    if (e <= dx) {
      error += dx;
      y += sy;
    }
  }
}
static int field_position(uint16_t id, int32_t x, int32_t y, int32_t* outx, int32_t* outy) {
  if (id == math_tree.selected) {
    *outx = x;
    *outy = y;
    return 1;
  }
  for (unsigned i = 0; i < 4; ++i)
    if (view->math_nodes[id].child[i] != AXM_NONE &&
        field_position(view->math_nodes[id].child[i], x + scratch.natural.boxes[id].x[i],
                       y + scratch.natural.boxes[id].y[i], outx, outy))
      return 1;
  return 0;
}
static void move_natural(enum axm_direction direction) {
  if (axm_layout(&math_tree, scratch.natural.boxes, 64, scratch.natural.workspace,
                 sizeof(scratch.natural.workspace), NULL, NULL) ||
      axm_move(&math_tree, scratch.natural.boxes, direction))
    strcpy(view->message, "Cannot navigate this math input");
}
static size_t page_offset(size_t page) {
  size_t at = 0;
  for (size_t row = 0; row < page * 4u && view->answer[at]; ++row) {
    unsigned n = 0;
    while (view->answer[at] && view->answer[at] != '\n' && n < 40) {
      ++at;
      ++n;
    }
    if (view->answer[at] == '\n')
      ++at;
  }
  return at;
}
static void text(int x, int y, const char* s) {
  axg_text(&canvas, x, y, s, strlen(s), 255);
}
static void flush_canvas(void) {
  void* current = api->managed_surface(api->context);
  if (!current) {
    display_failed = 1;
    return;
  }
  if (current != surface)
    previous_valid = 0;
  surface = current;
  for (unsigned y = 0; y < 127; ++y) {
    unsigned lo = 0, hi = 256;
    if (previous_valid) {
      while (lo < 256 && ((pixels[y * 32u + lo / 8u] ^ previous_pixels[y * 32u + lo / 8u]) &
                          (0x80u >> (lo & 7u))) == 0)
        ++lo;
      while (hi > lo &&
             ((pixels[y * 32u + (hi - 1) / 8u] ^ previous_pixels[y * 32u + (hi - 1) / 8u]) &
              (0x80u >> ((hi - 1) & 7u))) == 0)
        --hi;
    }
    unsigned x = lo;
    while (x < hi) {
      unsigned first = x;
      int bit = !!(pixels[y * 32u + x / 8u] & (0x80u >> (x & 7u)));
      do {
        ++x;
      } while (x < hi && !!(pixels[y * 32u + x / 8u] & (0x80u >> (x & 7u))) == bit);
      api->line(surface, (ax_i32)first, (ax_i32)y, (ax_i32)x - 1, (ax_i32)y, bit ? 7 : 0);
    }
  }
  /* Extents are bounded by the validated state and local capacity checks. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(previous_pixels, pixels, sizeof(pixels));
  previous_valid = 1;
  /* Present retains this lease; legacy redraw restores the original UI. */
#ifdef AX_API_V1_8_BYTES
  ax_status shown = aspex_display_present(api);
  if (shown != AX_OK && shown != AX_E_UNAVAILABLE)
    display_failed = 1;
#endif
}
static int load_document(const char* source, uint16_t* selection) {
  size_t length = strlen(source);
  while (length && source[length - 1] == '\n')
    --length;
  if (axd_parse(&scratch.source.doc, source, length, scratch.source.nodes, AXD_MAX_NODES) ||
      axd_layout(&scratch.source.doc, scratch.source.boxes, AXD_MAX_NODES, scratch.source.workspace,
                 sizeof(scratch.source.workspace)))
    return 0;
  if (*selection >= scratch.source.doc.used)
    *selection = scratch.source.doc.root;
  return 1;
}
static int draw_document(const char* source, uint16_t* selection, int top, int height,
                         int highlight) {
  if (!load_document(source, selection))
    return 0;
  struct axg_image view = {
      pixels + (unsigned)top * 32u, (size_t)height * 32u, 32, 256, (uint16_t)height, AXG_MONO1};
  const struct axd_box* box = &scratch.source.boxes[scratch.source.doc.root];
  const struct axd_box* focus = &scratch.source.boxes[*selection];
  int32_t fx = 0, fy = 0;
  if (axd_position(&scratch.source.doc, scratch.source.boxes, *selection, &fx, &fy))
    return 0;
  int32_t x = box->width <= 252 ? 2 : 2 - fx;
  int32_t y = box->ascent + box->descent <= height - 2
                  ? 1 + box->ascent
                  : height / 2 - fy + (focus->ascent - focus->descent) / 2;
  struct axd_painter painter = {&view, math_text, math_line};
  if (axd_render(&scratch.source.doc, scratch.source.boxes, x, y, &painter))
    return 0;
  if (highlight) {
    int32_t left = x + fx, bottom = y + fy + focus->descent + 1;
    axg_fill(&view, (struct axg_rect){left, bottom, focus->width, 1}, 255);
    axg_fill(&view,
             (struct axg_rect){left, y + fy - focus->ascent, 1, focus->ascent + focus->descent + 1},
             255);
  }
  return 1;
}
static void navigate_document(const char* source, uint16_t* selection, ax_u32 key) {
  if (!load_document(source, selection)) {
    strcpy(view->message, "Text only; unsupported math syntax");
    return;
  }
  enum axd_move move = key == AX_KEY_UP     ? AXD_PARENT
                       : key == AX_KEY_DOWN ? AXD_FIRST_CHILD
                       : key == AX_KEY_LEFT ? AXD_PREVIOUS
                                            : AXD_NEXT;
  *selection = axd_navigate(&scratch.source.doc, *selection, move);
}
static void select_matrix(void) {
  char matrix[257];
  size_t at = 0;
  matrix[at++] = '(';
  for (unsigned row = 0; row < view->matrix_rows; ++row) {
    if (row)
      matrix[at++] = ',';
    matrix[at++] = '(';
    for (unsigned col = 0; col < view->matrix_columns; ++col) {
      if (col)
        matrix[at++] = ',';
      matrix[at++] = '0';
    }
    matrix[at++] = ')';
  }
  matrix[at++] = ')';
  matrix[at] = 0;
  eigen_snprintf(view->expression, sizeof(view->expression), "%s", matrix);
  view->cursor = at;
  view->replace_end = 0;
  view->natural = 0;
  view->input_selection = AXD_NONE;
  view->function_mode = 5;
  strcpy(view->message, "Down enters row/cell; F2 replaces");
}
static void draw(void) {
  axg_fill(&canvas, (struct axg_rect){0, 0, 256, 127}, 0);
  axg_fill(&canvas, (struct axg_rect){0, 0, 256, 11}, 255);
  axg_text(&canvas, 4, 2, "Eigen CAS", 9, 0);
  text(2, 12, "Input");
  if (view->input_flags & INPUT_ALPHA)
    text(218, 12,
         view->input_flags & INPUT_UPPER ? (view->input_flags & INPUT_LOCK ? "ABC*" : "ABC")
                                         : (view->input_flags & INPUT_LOCK ? "abc*" : "abc"));
  if (view->function_mode == 5 && !view->natural &&
      draw_document(view->expression, &view->input_selection, 20, 38, 1)) {
    /* Selected source span is used for replacement, never display text. */
  } else if (view->natural &&
             axm_layout(&math_tree, scratch.natural.boxes, 64, scratch.natural.workspace,
                        sizeof(scratch.natural.workspace), NULL, NULL) == 0) {
    struct axg_image view = {pixels + 20u * 32u, 38u * 32u, 32, 256, 38, AXG_MONO1};
    int32_t fx = 0, fy = 0;
    field_position(math_tree.root, 0, 0, &fx, &fy);
    const struct axm_box* b = &scratch.natural.boxes[math_tree.root];
    int32_t x = b->width <= 252 ? 2 : 2 - fx,
            y = b->ascent + b->descent <= 36 ? 1 + b->ascent : 18 - fy;
    struct axm_painter painter = {&view, math_text, math_line};
    axm_render(&math_tree, scratch.natural.boxes, x, y, &painter);
    axg_fill(&view, (struct axg_rect){x + fx + math_tree.cursor * 6, y + fy + 1, 5, 1}, 255);
  } else {
    size_t offset = view->cursor > 70 ? view->cursor - 70 : 0;
    int cursor_drawn = 0;
    for (unsigned row = 0; row < 2; ++row) {
      char line[41];
      size_t n = strlen(view->expression + offset);
      if (n > 40)
        n = 40;
      /* Extents are bounded by the validated state and local capacity checks. */
      // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
      memcpy(line, view->expression + offset, n);
      line[n] = 0;
      text(2, 24 + (int)row * 9, line);
      if (!cursor_drawn && view->cursor >= offset && view->cursor <= offset + n) {
        axg_fill(&canvas,
                 (struct axg_rect){2 + (int32_t)(view->cursor - offset) * 6, 31 + (int32_t)row * 9,
                                   5, 1},
                 255);
        cursor_drawn = 1;
      }
      offset += n;
    }
  }
  char selected_text[41];
  if (view->function_mode == 6)
    eigen_snprintf(selected_text, sizeof(selected_text), "Matrix %u x %u", view->matrix_rows,
                   view->matrix_columns);
  else if (view->function_mode == 5)
    eigen_snprintf(selected_text, sizeof(selected_text), "Edit selection");
  else if (view->function_mode == 4)
    eigen_snprintf(selected_text, sizeof(selected_text), "History %lu / %u",
                   (unsigned long)view->selected + (view->command_history.count != 0),
                   view->command_history.count);
  else if (view->function_mode == 3)
    eigen_snprintf(selected_text, sizeof(selected_text), "Math: %s", math_names[view->selected]);
  else if (view->function_mode == 2)
    eigen_snprintf(selected_text, sizeof(selected_text),
                   view->result_text ? "Result text: page %lu" : "Result selection",
                   (unsigned long)view->answer_page + 1u);
  else if (view->function_mode)
    eigen_snprintf(selected_text, sizeof(selected_text), "Template %s", functions[view->selected]);
  else
    eigen_snprintf(selected_text, sizeof(selected_text), "Character [%c]",
                   characters[view->selected]);
  text(2, 59, selected_text);
  if (view->function_mode == 4 && view->command_history.count) {
    const char* item = view->command_history.entry[view->selected];
    for (unsigned row = 0; row < 3; ++row) {
      size_t at = row * 40u, n = strlen(item);
      char line[41];
      if (at > n)
        break;
      n -= at;
      if (n > 40)
        n = 40;
      /* Extents are bounded by the validated state and local capacity checks. */
      // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
      memcpy(line, item + at, n);
      line[n] = 0;
      text(2, 67 + (int)row * 9, line);
    }
  } else if (!view->result_text && draw_document(view->answer, &view->result_selection, 67, 36,
                                                 view->function_mode == 2)) {
    /* Exact engine output remains in answer for text fallback and reuse. */
  } else {
    size_t at = page_offset(view->answer_page), limit = strlen(view->answer);
    if (at > limit)
      at = 0;
    for (unsigned row = 0; row < 4; ++row) {
      char line[41];
      size_t n = 0;
      while (at < limit && n < 40 && view->answer[at] != '\n')
        line[n++] = view->answer[at++];
      if (at < limit && view->answer[at] == '\n')
        ++at;
      line[n] = 0;
      text(2, 67 + (int)row * 9, line);
    }
  }
  text(2, 105, view->message);
  const char* keys[6] = {"=",
                         view->function_mode == 2   ? "Reuse"
                         : view->function_mode == 4 ? "Recall"
                         : view->function_mode == 5 ? "Edit"
                         : view->function_mode == 6 ? "Build"
                                                    : "Insert",
                         view->function_mode == 2 ? (view->result_text ? "Math" : "Text") : "Del",
                         "Mode",
                         "Save",
                         "Exit"};
  axg_fill(&canvas, (struct axg_rect){0, 114, 256, 1}, 255);
  for (unsigned i = 0; i < 6; ++i) {
    int32_t left = (int32_t)(i * 256u / 6u), right = (int32_t)((i + 1u) * 256u / 6u);
    size_t length = strlen(keys[i]);
    axg_fill(&canvas, (struct axg_rect){left + 1, 116, (uint32_t)(right - left - 2), 11}, 255);
    axg_text(&canvas, left + (right - left - (int32_t)length * 6 + 1) / 2, 118, keys[i], length, 0);
  }
  flush_canvas();
}
static void insert(const char* s) {
  if (view->natural) {
    size_t n = strlen(view->math_nodes[math_tree.selected].text), extra = strlen(s);
    if (extra > 31u - n) {
      strcpy(view->message, "Field full; use Math Join fields");
      return;
    }
    while (*s)
      if (axm_insert(&math_tree, *s++)) {
        strcpy(view->message, "Cannot insert in this field");
        return;
      }
    return;
  }
  size_t n = strlen(view->expression), extra = strlen(s);
  size_t end = view->replace_end > view->cursor ? view->replace_end : view->cursor;
  if (extra > 256u - n + end - view->cursor) {
    strcpy(view->message, "Input full (256 characters)");
    return;
  }
  /* Extents are bounded by the validated state and local capacity checks. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memmove(view->expression + view->cursor + extra, view->expression + end, n - end + 1u);
  /* Extents are bounded by the validated state and local capacity checks. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(view->expression + view->cursor, s, extra);
  view->cursor += extra;
  view->replace_end = 0;
  view->input_selection = AXD_NONE;
}
static char physical_character(ax_u32 key) {
  if (view->input_flags & INPUT_ALPHA) {
    static const ax_u8 letters[26] = {16, 17, 18, 19, 21, 22, 23, 24, 25, 26, 27, 28, 29,
                                      30, 31, 32, 33, 34, 35, 37, 38, 39, 40, 42, 43, 44};
    for (unsigned i = 0; i < 26; ++i)
      if (key == letters[i]) {
        char result = (char)((view->input_flags & INPUT_UPPER ? 'A' : 'a') + i);
        if (!(view->input_flags & INPUT_LOCK))
          view->input_flags &= (uint8_t)~INPUT_ALPHA;
        return result;
      }
    return 0;
  }
  static const ax_u8 digits[10] = {47, 42, 43, 44, 37, 38, 39, 32, 33, 34};
  for (unsigned i = 0; i < 10; ++i)
    if (key == digits[i])
      return (char)('0' + i);
  return key == 48u ? '.' : key == 40u ? '-' : key == 45u ? '+' : 0;
}
static int bounded(const char* value, size_t capacity) {
  for (size_t i = 0; i < capacity; ++i)
    if (!value[i])
      return 1;
  return 0;
}
static int32_t leave(int32_t request) {
  view->math_used = math_tree.used;
  view->math_root = math_tree.root;
  view->math_selected = math_tree.selected;
  view->math_cursor = math_tree.cursor;
  math_tree = (struct axm_tree){0};
  view = NULL;
  api = NULL;
  surface = NULL;
  return request;
}
static int valid_view(void) {
  if (view->initialized > 1 || !bounded(view->expression, sizeof(view->expression)) ||
      !bounded(view->answer, sizeof(view->answer)) ||
      !bounded(view->message, sizeof(view->message)) || view->function_mode > 6 ||
      view->natural > 1 || view->result_text > 1 || view->save_failed > 1 ||
      view->command_history.count > HISTORY_COUNT || view->matrix_rows < 2 ||
      view->matrix_rows > AXD_MAX_MATRIX || view->matrix_columns < 2 ||
      view->matrix_columns > AXD_MAX_MATRIX || view->answer_page > CAS_ANSWER_BYTES / 4u)
    return 0;
  if ((view->input_flags & ~(INPUT_ALPHA | INPUT_LOCK | INPUT_UPPER)) ||
      ((view->input_flags & INPUT_LOCK) && !(view->input_flags & INPUT_ALPHA)))
    return 0;
  size_t length = strlen(view->expression);
  if (view->cursor > length ||
      (view->replace_end && (view->replace_end < view->cursor || view->replace_end > length)))
    return 0;
  for (unsigned i = 0; i < view->command_history.count; ++i)
    if (!bounded(view->command_history.entry[i], sizeof(view->command_history.entry[i])))
      return 0;
  size_t count = view->function_mode == 4   ? view->command_history.count
                 : view->function_mode == 3 ? sizeof(math_kinds) / sizeof(math_kinds[0])
                 : view->function_mode == 1 ? sizeof(functions) / sizeof(functions[0])
                 : view->function_mode == 0 ? sizeof(characters) - 1u
                                            : 1u;
  if (view->selected >= (count ? count : 1u))
    return 0;
  if (view->natural &&
      (axm_select(&math_tree, view->math_selected, view->math_cursor) ||
       axm_layout(&math_tree, scratch.natural.boxes, CAS_MATH_NODES, scratch.natural.workspace,
                  sizeof(scratch.natural.workspace), NULL, NULL) ||
       scratch.natural.workspace[math_tree.selected] != 2))
    return 0;
  return 1;
}
int32_t cas_ui_entry(const struct ax_api* input_api, struct cas_view* state) {
  if (!input_api || input_api->magic != AX_API_MAGIC || input_api->major != 1 ||
      input_api->size <
          offsetof(struct ax_api, managed_redraw) + sizeof(input_api->managed_redraw) ||
      !input_api->managed_surface || !input_api->line || !input_api->key_wait || !state ||
      state->magic != CAS_PHASE_MAGIC || state->version != CAS_PHASE_VERSION ||
      state->bytes != sizeof(*state))
    return AX_E_ARGUMENT;
  api = input_api;
  view = state;
  if (!view->initialized) {
    *view = (struct cas_view){.magic = CAS_PHASE_MAGIC,
                              .version = CAS_PHASE_VERSION,
                              .bytes = sizeof(*view),
                              .initialized = 1,
                              .expression = "1/3+1/6",
                              .cursor = 7,
                              .matrix_rows = 2,
                              .matrix_columns = 2,
                              .result_selection = AXD_NONE,
                              .input_selection = AXD_NONE};
    axm_init(&math_tree, view->math_nodes, CAS_MATH_NODES);
  } else {
    math_tree = (struct axm_tree){view->math_nodes, CAS_MATH_NODES,      view->math_used,
                                  view->math_root,  view->math_selected, view->math_cursor};
  }
  if (!valid_view()) {
    view = NULL;
    api = NULL;
    math_tree = (struct axm_tree){0};
    return AX_E_TYPE;
  }
  surface = api->managed_surface(api->context);
  if (!surface)
    return leave(AX_E_UNAVAILABLE);
  previous_valid = display_failed = 0;
  int redraw = 1;
  for (;;) {
    if (redraw) {
      draw();
      redraw = 0;
      if (display_failed)
        return leave(AX_E_IO);
    }
    ax_u32 key = api->key_wait(100);
    if (key == AX_KEY_NONE || key == AX_KEY_INTERNAL)
      continue;
    redraw = 1;
    if (key == AX_KEY_F6)
      return leave(view->save_failed ? CAS_UI_EXIT_UNSAVED : CAS_UI_SAVE_EXIT);
    view->save_failed = 0;
    if (key == KEY_ALPHA) {
      if (!(view->input_flags & INPUT_ALPHA))
        view->input_flags |= INPUT_ALPHA;
      else if (!(view->input_flags & INPUT_LOCK))
        view->input_flags |= INPUT_LOCK;
      else
        view->input_flags &= (uint8_t)~(INPUT_ALPHA | INPUT_LOCK);
      continue;
    }
    if (key == KEY_SHIFT) {
      view->input_flags ^= INPUT_UPPER;
      continue;
    }
    char typed = physical_character(key);
    if (typed) {
      char value[2] = {typed, 0};
      if (view->function_mode == 2 || view->function_mode == 4 || view->function_mode == 6)
        view->function_mode = view->selected = 0;
      insert(value);
      continue;
    }
    if (key == KEY_DELETE) {
      if (view->function_mode == 2)
        view->function_mode = view->selected = 0;
      key = AX_KEY_F3;
    }
    if (key == KEY_ENTER)
      key = AX_KEY_F1;
    if (key == AX_KEY_ON_C) {
      view->expression[0] = 0;
      view->cursor = 0;
      view->natural = 0;
      view->replace_end = 0;
      view->input_selection = AXD_NONE;
      strcpy(view->message, "Input cleared");
    } else if ((key == AX_KEY_LEFT || key == AX_KEY_RIGHT || key == AX_KEY_UP ||
                key == AX_KEY_DOWN) &&
               (view->function_mode == 5 || (view->function_mode == 2 && !view->result_text))) {
      if (view->function_mode == 5 && view->natural) {
        move_natural(key == AX_KEY_LEFT    ? AXM_LEFT
                     : key == AX_KEY_RIGHT ? AXM_RIGHT
                     : key == AX_KEY_UP    ? AXM_UP
                                           : AXM_DOWN);
        continue;
      }
      navigate_document(view->function_mode == 5 ? view->expression : view->answer,
                        view->function_mode == 5 ? &view->input_selection : &view->result_selection,
                        key);
    } else if ((key == AX_KEY_LEFT || key == AX_KEY_RIGHT || key == AX_KEY_UP ||
                key == AX_KEY_DOWN) &&
               view->function_mode == 6) {
      if (key == AX_KEY_UP && view->matrix_rows < AXD_MAX_MATRIX)
        ++view->matrix_rows;
      if (key == AX_KEY_DOWN && view->matrix_rows > 2)
        --view->matrix_rows;
      if (key == AX_KEY_RIGHT && view->matrix_columns < AXD_MAX_MATRIX)
        ++view->matrix_columns;
      if (key == AX_KEY_LEFT && view->matrix_columns > 2)
        --view->matrix_columns;
    } else if (key == AX_KEY_LEFT || key == AX_KEY_RIGHT) {
      view->replace_end = 0;
      if (view->natural)
        move_natural(key == AX_KEY_LEFT ? AXM_LEFT : AXM_RIGHT);
      else if (key == AX_KEY_LEFT && view->cursor)
        --view->cursor;
      else if (key == AX_KEY_RIGHT && view->cursor < strlen(view->expression))
        ++view->cursor;
    } else if (key == AX_KEY_UP || key == AX_KEY_DOWN) {
      if (view->function_mode == 2) {
        if (key == AX_KEY_UP && view->answer_page)
          --view->answer_page;
        if (key == AX_KEY_DOWN && view->answer[page_offset(view->answer_page + 1)])
          ++view->answer_page;
      } else {
        size_t count = view->function_mode == 4   ? view->command_history.count
                       : view->function_mode == 3 ? sizeof(math_kinds) / sizeof(math_kinds[0])
                       : view->function_mode      ? sizeof(functions) / sizeof(functions[0])
                                                  : strlen(characters);
        if (count)
          view->selected = key == AX_KEY_DOWN ? (view->selected + 1u) % count
                                              : (view->selected + count - 1u) % count;
      }
    } else if (key == AX_KEY_F2) {
      if (view->function_mode == 6) {
        select_matrix();
        continue;
      }
      if (view->function_mode == 5) {
        if (view->natural) {
          view->math_nodes[math_tree.selected].text[0] = 0;
          math_tree.cursor = 0;
          view->function_mode = 0;
          view->selected = 0;
          strcpy(view->message, "Selected field cleared for input");
          continue;
        }
        if (!load_document(view->expression, &view->input_selection)) {
          strcpy(view->message, "Edit needs complete supported input");
          continue;
        }
        view->cursor = scratch.source.nodes[view->input_selection].begin;
        view->replace_end = scratch.source.nodes[view->input_selection].end;
        view->natural = 0;
        view->function_mode = 0;
        view->selected = 0;
        strcpy(view->message, "Selected span: next insert replaces");
        continue;
      }
      if (view->function_mode == 4) {
        if (!view->command_history.count) {
          strcpy(view->message, "History is empty");
          continue;
        }
        eigen_snprintf(view->expression, sizeof(view->expression), "%s",
                       view->command_history.entry[view->selected]);
        view->cursor = strlen(view->expression);
        view->natural = 0;
        view->replace_end = 0;
        view->input_selection = AXD_NONE;
        view->function_mode = 0;
        view->selected = 0;
        strcpy(view->message, "History copied to input");
        continue;
      }
      if (view->function_mode == 2) {
        if (!load_document(view->answer, &view->result_selection) ||
            axd_extract(&scratch.source.doc, view->result_selection, view->expression,
                        sizeof(view->expression))) {
          strcpy(view->message, "Cannot reuse: text or input too long");
          continue;
        }
        view->natural = 0;
        view->replace_end = 0;
        view->cursor = strlen(view->expression);
        view->input_selection = AXD_NONE;
        view->function_mode = 0;
        view->selected = 0;
        strcpy(view->message, "Result selection copied to input");
        continue;
      }
      if (view->function_mode == 3) {
        if (!view->natural) {
          if (strlen(view->expression) > 31) {
            strcpy(view->message, "Use ON to start natural input");
            continue;
          }
          axm_init(&math_tree, view->math_nodes, 64);
          for (size_t i = 0; view->expression[i]; ++i)
            axm_insert(&math_tree, view->expression[i]);
          view->natural = 1;
        }
        if (axm_wrap(&math_tree, math_kinds[view->selected]))
          strcpy(view->message, "Math tree full; ON starts new input");
        else
          strcpy(view->message, "Left/Right moves between math fields");
      } else if (view->function_mode)
        insert(functions[view->selected]);
      else {
        char s[2] = {characters[view->selected], 0};
        insert(s);
      }
    } else if (key == AX_KEY_F3) {
      if (view->function_mode == 2) {
        view->result_text = !view->result_text;
        continue;
      }
      if (view->replace_end > view->cursor) {
        /* Extents are bounded by the validated state and local capacity checks. */
        // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
        memmove(view->expression + view->cursor, view->expression + view->replace_end,
                strlen(view->expression + view->replace_end) + 1);
        view->replace_end = 0;
      } else if (view->natural)
        axm_backspace(&math_tree);
      else if (view->cursor) {
        /* Extents are bounded by the validated state and local capacity checks. */
        // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
        memmove(view->expression + view->cursor - 1, view->expression + view->cursor,
                strlen(view->expression + view->cursor) + 1);
        --view->cursor;
      }
    } else if (key == AX_KEY_F4) {
      view->function_mode = (view->function_mode + 1) % 7;
      view->selected = view->function_mode == 4 && view->command_history.count
                           ? view->command_history.count - 1
                           : 0;
      view->replace_end = 0;
    } else if (key == AX_KEY_F5) {
      return leave(CAS_UI_SAVE);
    } else if (key == AX_KEY_F1) {
      if (view->natural) {
        char serialized[CAS_EXPRESSION_BYTES];
        if (axm_serialize(&math_tree, serialized, sizeof(serialized))) {
          strcpy(view->message, "Fill every field; max256 input bytes");
          continue;
        }
        eigen_snprintf(view->expression, sizeof(view->expression), "%s", serialized);
        view->cursor = (uint32_t)strlen(view->expression);
        view->replace_end = 0;
        view->input_selection = AXD_NONE;
      }
      history_push(&view->command_history, view->expression);
      axg_fill(&canvas, (struct axg_rect){0, 104, 256, 10}, 0);
      text(2, 105, "Calculating - ON cancels");
      flush_canvas();
      return leave(display_failed ? AX_E_IO : CAS_UI_EVALUATE);
    }
  }
}
