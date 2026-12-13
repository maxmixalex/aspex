/* SPDX-License-Identifier: GPL-2.0-or-later
 * Eigenmath-derived companion, not the Prizm port by gbl08ma.
 * Uses only public Aspex API; software1-bit buffer is owned by this app. */
#include "aspex_sdk.h"
#ifdef AX_API_V1_8_BYTES
#include "aspex_display.h"
#endif
#include "ax_mathui.h"
#include "ax_mathdoc.h"
#include "history.h"
#include "ax_softgfx.h"
#include "eigen_cas.h"
#include "session.h"
#include <stdio.h>
#include <string.h>

static unsigned char pixels[32u * 127u];
static unsigned char previous_pixels[32u * 127u];
static int previous_valid;
static struct axg_image canvas = {pixels, sizeof(pixels), 32, 256, 127, AXG_MONO1};
static char expression[257] = "1/3+1/6", answer[4096], checkpoint[4096], message[64];
static const char characters[] = "0123456789+-*/^(),.=<>![] "
                                 "xyzabcdefghijklmnopqrstuvwABCDEFGHIJKLMNOPQRSTUVWXYZ";
static const char* functions[] = {"factor(", "expand(", "simplify(", "d(",   "integral(", "defint(",
                                  "roots(",  "nroots(", "inv(",      "det(", "inner(",    "float(",
                                  "sin(",    "cos(",    "sqrt(",     "sum(", "clear"};
static const struct ax_api* api;
static void* surface;
static size_t cursor = 7, selected, answer_page;
static int function_mode, exit_requested, save_failed, display_failed;
static int result_text;
static size_t replace_end;
static unsigned matrix_rows = 2, matrix_columns = 2;
static struct history command_history;
static struct axd_document document;
static struct axd_node document_nodes[AXD_MAX_NODES];
static struct axd_box document_boxes[AXD_MAX_NODES];
static uint8_t document_workspace[AXD_MAX_NODES];
static uint16_t result_selection = AXD_NONE, input_selection = AXD_NONE;
static uint32_t generation;
static struct axm_node math_nodes[64];
static struct axm_box math_boxes[64];
static uint8_t math_workspace[64];
static struct axm_tree math_tree;
static int natural;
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
    if (math_nodes[id].child[i] != AXM_NONE &&
        field_position(math_nodes[id].child[i], x + math_boxes[id].x[i], y + math_boxes[id].y[i],
                       outx, outy))
      return 1;
  return 0;
}
static void move_natural(enum axm_direction direction) {
  if (axm_layout(&math_tree, math_boxes, 64, math_workspace, sizeof(math_workspace), NULL, NULL) ||
      axm_move(&math_tree, math_boxes, direction))
    strcpy(message, "Cannot navigate this math input");
}
static size_t page_offset(size_t page) {
  size_t at = 0;
  for (size_t row = 0; row < page * 4u && answer[at]; ++row) {
    unsigned n = 0;
    while (answer[at] && answer[at] != '\n' && n < 40) {
      ++at;
      ++n;
    }
    if (answer[at] == '\n')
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
  if (axd_parse(&document, source, length, document_nodes, AXD_MAX_NODES) ||
      axd_layout(&document, document_boxes, AXD_MAX_NODES, document_workspace,
                 sizeof(document_workspace)))
    return 0;
  if (*selection >= document.used)
    *selection = document.root;
  return 1;
}
static int draw_document(const char* source, uint16_t* selection, int top, int height,
                         int highlight) {
  if (!load_document(source, selection))
    return 0;
  struct axg_image view = {
      pixels + (unsigned)top * 32u, (size_t)height * 32u, 32, 256, (uint16_t)height, AXG_MONO1};
  const struct axd_box* box = &document_boxes[document.root];
  const struct axd_box* focus = &document_boxes[*selection];
  int32_t fx = 0, fy = 0;
  if (axd_position(&document, document_boxes, *selection, &fx, &fy))
    return 0;
  int32_t x = box->width <= 252 ? 2 : 2 - fx;
  int32_t y = box->ascent + box->descent <= height - 2
                  ? 1 + box->ascent
                  : height / 2 - fy + (focus->ascent - focus->descent) / 2;
  struct axd_painter painter = {&view, math_text, math_line};
  if (axd_render(&document, document_boxes, x, y, &painter))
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
    strcpy(message, "Text only; unsupported math syntax");
    return;
  }
  enum axd_move move = key == AX_KEY_UP     ? AXD_PARENT
                       : key == AX_KEY_DOWN ? AXD_FIRST_CHILD
                       : key == AX_KEY_LEFT ? AXD_PREVIOUS
                                            : AXD_NEXT;
  *selection = axd_navigate(&document, *selection, move);
}
static void select_matrix(void) {
  char matrix[257];
  size_t at = 0;
  matrix[at++] = '(';
  for (unsigned row = 0; row < matrix_rows; ++row) {
    if (row)
      matrix[at++] = ',';
    matrix[at++] = '(';
    for (unsigned col = 0; col < matrix_columns; ++col) {
      if (col)
        matrix[at++] = ',';
      matrix[at++] = '0';
    }
    matrix[at++] = ')';
  }
  matrix[at++] = ')';
  matrix[at] = 0;
  strcpy(expression, matrix);
  cursor = at;
  replace_end = 0;
  natural = 0;
  input_selection = AXD_NONE;
  function_mode = 5;
  strcpy(message, "Down enters row/cell; F2 replaces");
}
static void draw(void) {
  axg_fill(&canvas, (struct axg_rect){0, 0, 256, 127}, 0);
  text(2, 2, "Eigen CAS preview");
  text(2, 12, "Exact algebra | roots: polynomial");
  if (function_mode == 5 && !natural && draw_document(expression, &input_selection, 20, 38, 1)) {
    /* Selected source span is used for replacement, never display text. */
  } else if (natural && axm_layout(&math_tree, math_boxes, 64, math_workspace,
                                   sizeof(math_workspace), NULL, NULL) == 0) {
    struct axg_image view = {pixels + 20u * 32u, 38u * 32u, 32, 256, 38, AXG_MONO1};
    int32_t fx = 0, fy = 0;
    field_position(math_tree.root, 0, 0, &fx, &fy);
    const struct axm_box* b = &math_boxes[math_tree.root];
    int32_t x = b->width <= 252 ? 2 : 2 - fx,
            y = b->ascent + b->descent <= 36 ? 1 + b->ascent : 18 - fy;
    struct axm_painter painter = {&view, math_text, math_line};
    axm_render(&math_tree, math_boxes, x, y, &painter);
    axg_fill(&view, (struct axg_rect){x + fx + math_tree.cursor * 6, y + fy + 1, 5, 1}, 255);
  } else {
    size_t offset = cursor > 70 ? cursor - 70 : 0;
    int cursor_drawn = 0;
    for (unsigned row = 0; row < 2; ++row) {
      char line[41];
      size_t n = strlen(expression + offset);
      if (n > 40)
        n = 40;
      memcpy(line, expression + offset, n);
      line[n] = 0;
      text(2, 24 + (int)row * 9, line);
      if (!cursor_drawn && cursor >= offset && cursor <= offset + n) {
        axg_fill(&canvas,
                 (struct axg_rect){2 + (int32_t)(cursor - offset) * 6, 31 + (int32_t)row * 9, 5, 1},
                 255);
        cursor_drawn = 1;
      }
      offset += n;
    }
  }
  char selected_text[41];
  if (function_mode == 6)
    snprintf(selected_text, sizeof(selected_text), "Matrix %ux%u: arrows size F2 create",
             matrix_rows, matrix_columns);
  else if (function_mode == 5)
    snprintf(selected_text, sizeof(selected_text), "Edit: Up parent Down child F2 replace");
  else if (function_mode == 4)
    snprintf(selected_text, sizeof(selected_text), "History %lu/%u: F2 recalls input",
             (unsigned long)selected + (command_history.count != 0), command_history.count);
  else if (function_mode == 3)
    snprintf(selected_text, sizeof(selected_text), "Math: %s", math_names[selected]);
  else if (function_mode == 2)
    snprintf(selected_text, sizeof(selected_text),
             result_text ? "Result text page %lu: F3 math" : "Result math: arrows select F2 reuse",
             (unsigned long)answer_page + 1u);
  else if (function_mode)
    snprintf(selected_text, sizeof(selected_text), "Template %s", functions[selected]);
  else
    snprintf(selected_text, sizeof(selected_text), "Character [%c]", characters[selected]);
  text(2, 59, selected_text);
  if (function_mode == 4 && command_history.count) {
    const char* item = command_history.entry[selected];
    for (unsigned row = 0; row < 3; ++row) {
      size_t at = row * 40u, n = strlen(item);
      char line[41];
      if (at > n)
        break;
      n -= at;
      if (n > 40)
        n = 40;
      memcpy(line, item + at, n);
      line[n] = 0;
      text(2, 67 + (int)row * 9, line);
    }
  } else if (!result_text && draw_document(answer, &result_selection, 67, 36, function_mode == 2)) {
    /* Exact engine output remains in answer for text fallback and reuse. */
  } else {
    size_t at = page_offset(answer_page), limit = strlen(answer);
    if (at > limit)
      at = 0;
    for (unsigned row = 0; row < 4; ++row) {
      char line[41];
      size_t n = 0;
      while (at < limit && n < 40 && answer[at] != '\n')
        line[n++] = answer[at++];
      if (at < limit && answer[at] == '\n')
        ++at;
      line[n] = 0;
      text(2, 67 + (int)row * 9, line);
    }
  }
  text(2, 105, message);
  text(2, 115,
       function_mode == 2 ? "F1= F2reuse F3view F4mode F5save F6exit"
                          : "F1= F2+ F3del F4mode F5save F6exit");
  flush_canvas();
}
static void insert(const char* s) {
  if (natural) {
    size_t n = strlen(math_nodes[math_tree.selected].text), extra = strlen(s);
    if (extra > 31u - n) {
      strcpy(message, "Field full; use Math Join fields");
      return;
    }
    while (*s)
      if (axm_insert(&math_tree, *s++)) {
        strcpy(message, "Cannot insert in this field");
        return;
      }
    return;
  }
  size_t n = strlen(expression), extra = strlen(s);
  size_t end = replace_end > cursor ? replace_end : cursor;
  if (extra > 256u - n + end - cursor) {
    strcpy(message, "Input full (256 characters)");
    return;
  }
  memmove(expression + cursor + extra, expression + end, n - end + 1u);
  memcpy(expression + cursor, s, extra);
  cursor += extra;
  replace_end = 0;
  input_selection = AXD_NONE;
}
static int interrupted(void* context) {
  (void)context;
  ax_u32 key = api->key_wait(0);
  if (key == AX_KEY_F6)
    exit_requested = 1;
  return key == AX_KEY_ON_C || exit_requested;
}
static int save(void) {
  eigen_set_interrupt(NULL, NULL);
  int status = eigen_export_session(checkpoint, sizeof(checkpoint));
  if (status != EIGEN_OK) {
    snprintf(message, sizeof(message),
             status == EIGEN_OOM ? "Save OOM; session cleared" : "Not saved: %.48s", eigen_error());
    return -1;
  }
  int history_omitted = history_append(&command_history, checkpoint, sizeof(checkpoint));
  if (session_save(checkpoint, &generation)) {
    strcpy(message, "Save failed; F6 again exits unsaved");
    return -1;
  }
  strcpy(message,
         history_omitted ? "Session saved; history did not fit" : "Session and history saved");
  return 0;
}
int main(void) {
  api = aspex_api();
  if (!api || !api->managed_surface || !api->managed_redraw || !api->line || !api->key_wait)
    return 1;
  surface = api->managed_surface(api->context);
  if (!surface)
    return 2;
  eigen_configure(256u * 1024u, 1000000u);
  int loaded = session_load(checkpoint, sizeof(checkpoint), &generation);
  if (loaded > 0) {
    history_restore(&command_history, checkpoint);
    if (eigen_eval(checkpoint, answer, sizeof(answer)) == EIGEN_OK)
      strcpy(message, "Session restored");
    else
      strcpy(message, "Saved session invalid; cleared");
  } else
    strcpy(message, loaded < 0 ? "Session read failed" : "ON clears input; F4 cycles modes");
  strcpy(answer, "Try 1/3+1/6, factor(x^4-1), d(x^3,x)");
  int redraw = 1;
  for (;;) {
    if (redraw) {
      draw();
      redraw = 0;
      if (display_failed) {
        eigen_reset();
        return 4;
      }
    }
    ax_u32 key = api->key_wait(100);
    if (key == AX_KEY_NONE || key == AX_KEY_INTERNAL)
      continue;
    redraw = 1;
    if (key == AX_KEY_F6) {
      if (save_failed || save() == 0)
        break;
      save_failed = 1;
      continue;
    }
    save_failed = 0;
    if (key == AX_KEY_ON_C) {
      expression[0] = 0;
      cursor = 0;
      natural = 0;
      replace_end = 0;
      input_selection = AXD_NONE;
      strcpy(message, "Input cleared");
    } else if ((key == AX_KEY_LEFT || key == AX_KEY_RIGHT || key == AX_KEY_UP ||
                key == AX_KEY_DOWN) &&
               (function_mode == 5 || (function_mode == 2 && !result_text))) {
      if (function_mode == 5 && natural) {
        move_natural(key == AX_KEY_LEFT    ? AXM_LEFT
                     : key == AX_KEY_RIGHT ? AXM_RIGHT
                     : key == AX_KEY_UP    ? AXM_UP
                                           : AXM_DOWN);
        continue;
      }
      navigate_document(function_mode == 5 ? expression : answer,
                        function_mode == 5 ? &input_selection : &result_selection, key);
    } else if ((key == AX_KEY_LEFT || key == AX_KEY_RIGHT || key == AX_KEY_UP ||
                key == AX_KEY_DOWN) &&
               function_mode == 6) {
      if (key == AX_KEY_UP && matrix_rows < AXD_MAX_MATRIX)
        ++matrix_rows;
      if (key == AX_KEY_DOWN && matrix_rows > 2)
        --matrix_rows;
      if (key == AX_KEY_RIGHT && matrix_columns < AXD_MAX_MATRIX)
        ++matrix_columns;
      if (key == AX_KEY_LEFT && matrix_columns > 2)
        --matrix_columns;
    } else if (key == AX_KEY_LEFT || key == AX_KEY_RIGHT) {
      replace_end = 0;
      if (natural)
        move_natural(key == AX_KEY_LEFT ? AXM_LEFT : AXM_RIGHT);
      else if (key == AX_KEY_LEFT && cursor)
        --cursor;
      else if (key == AX_KEY_RIGHT && cursor < strlen(expression))
        ++cursor;
    } else if (key == AX_KEY_UP || key == AX_KEY_DOWN) {
      if (function_mode == 2) {
        if (key == AX_KEY_UP && answer_page)
          --answer_page;
        if (key == AX_KEY_DOWN && answer[page_offset(answer_page + 1)])
          ++answer_page;
      } else {
        size_t count = function_mode == 4   ? command_history.count
                       : function_mode == 3 ? sizeof(math_kinds) / sizeof(math_kinds[0])
                       : function_mode      ? sizeof(functions) / sizeof(functions[0])
                                            : strlen(characters);
        if (count)
          selected = key == AX_KEY_DOWN ? (selected + 1u) % count : (selected + count - 1u) % count;
      }
    } else if (key == AX_KEY_F2) {
      if (function_mode == 6) {
        select_matrix();
        continue;
      }
      if (function_mode == 5) {
        if (natural) {
          math_nodes[math_tree.selected].text[0] = 0;
          math_tree.cursor = 0;
          function_mode = 0;
          selected = 0;
          strcpy(message, "Selected field cleared for input");
          continue;
        }
        if (!load_document(expression, &input_selection)) {
          strcpy(message, "Edit needs complete supported input");
          continue;
        }
        cursor = document_nodes[input_selection].begin;
        replace_end = document_nodes[input_selection].end;
        natural = 0;
        function_mode = 0;
        selected = 0;
        strcpy(message, "Selected span: next insert replaces");
        continue;
      }
      if (function_mode == 4) {
        if (!command_history.count) {
          strcpy(message, "History is empty");
          continue;
        }
        strcpy(expression, command_history.entry[selected]);
        cursor = strlen(expression);
        natural = 0;
        replace_end = 0;
        input_selection = AXD_NONE;
        function_mode = 0;
        selected = 0;
        strcpy(message, "History copied to input");
        continue;
      }
      if (function_mode == 2) {
        if (!load_document(answer, &result_selection) ||
            axd_extract(&document, result_selection, expression, sizeof(expression))) {
          strcpy(message, "Cannot reuse: text or input too long");
          continue;
        }
        natural = 0;
        replace_end = 0;
        cursor = strlen(expression);
        input_selection = AXD_NONE;
        function_mode = 0;
        selected = 0;
        strcpy(message, "Result selection copied to input");
        continue;
      }
      if (function_mode == 3) {
        if (!natural) {
          if (strlen(expression) > 31) {
            strcpy(message, "Use ON to start natural input");
            continue;
          }
          axm_init(&math_tree, math_nodes, 64);
          for (size_t i = 0; expression[i]; ++i)
            axm_insert(&math_tree, expression[i]);
          natural = 1;
        }
        if (axm_wrap(&math_tree, math_kinds[selected]))
          strcpy(message, "Math tree full; ON starts new input");
        else
          strcpy(message, "Left/Right moves between math fields");
      } else if (function_mode)
        insert(functions[selected]);
      else {
        char s[2] = {characters[selected], 0};
        insert(s);
      }
    } else if (key == AX_KEY_F3) {
      if (function_mode == 2) {
        result_text = !result_text;
        continue;
      }
      if (replace_end > cursor) {
        memmove(expression + cursor, expression + replace_end,
                strlen(expression + replace_end) + 1);
        replace_end = 0;
      } else if (natural)
        axm_backspace(&math_tree);
      else if (cursor) {
        memmove(expression + cursor - 1, expression + cursor, strlen(expression + cursor) + 1);
        --cursor;
      }
    } else if (key == AX_KEY_F4) {
      function_mode = (function_mode + 1) % 7;
      selected = function_mode == 4 && command_history.count ? command_history.count - 1 : 0;
      replace_end = 0;
    } else if (key == AX_KEY_F5) {
      save_failed = save() != 0;
    } else if (key == AX_KEY_F1) {
      if (natural && axm_serialize(&math_tree, expression, sizeof(expression))) {
        strcpy(message, "Fill every field; max256 input bytes");
        continue;
      }
      history_push(&command_history, expression);
      int snapshot_status = eigen_export_session(checkpoint, sizeof(checkpoint));
      int backed_up = snapshot_status == EIGEN_OK;
      if (!backed_up && strcmp(expression, "clear")) {
        snprintf(message, sizeof(message),
                 snapshot_status == EIGEN_OOM ? "Snapshot OOM; session cleared"
                                              : "Cannot snapshot: %.46s",
                 eigen_error());
        continue;
      }
      axg_fill(&canvas, (struct axg_rect){0, 104, 256, 10}, 0);
      text(2, 105, "Calculating - ON cancels");
      flush_canvas();
      eigen_set_interrupt(interrupted, NULL);
      int status = eigen_eval(expression, answer, sizeof(answer));
      eigen_set_interrupt(NULL, NULL);
      if (status != EIGEN_OK) {
        char reason[128];
        snprintf(reason, sizeof(reason), "%s", eigen_error());
        int restored = backed_up && eigen_eval(checkpoint, answer, sizeof(answer)) == EIGEN_OK;
        snprintf(answer, sizeof(answer), "%s\n%s", reason,
                 restored ? "Previous variables restored" : "Session cleared after error");
        strcpy(message, restored ? "Calculation stopped; variables restored"
                                 : "Calculation stopped; session cleared");
      } else {
        struct eigen_stats s = eigen_statistics();
        snprintf(message, sizeof(message), "Done. Heap peak %lu bytes",
                 (unsigned long)s.peak_bytes);
      }
      answer_page = 0;
      result_selection = AXD_NONE;
      result_text = 0;
      if (exit_requested) {
        if (save() == 0)
          break;
        exit_requested = 0;
        save_failed = 1;
      }
    }
  }
  eigen_reset();
  return api->managed_redraw(api->context) == AX_OK ? 0 : 3;
}
