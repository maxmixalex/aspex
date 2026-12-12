/* SPDX-License-Identifier: MIT */
#include "ax_mathui.h"
#include <string.h>
struct math_glyph {
  const char* name;
  uint8_t row[7];
};
static const struct math_glyph math_glyphs[] = {
    {"alpha", {0, 0, 13, 18, 18, 19, 13}},   {"beta", {12, 18, 18, 28, 18, 18, 28}},
    {"gamma", {0, 0, 17, 10, 4, 4, 4}},      {"delta", {6, 8, 4, 14, 17, 17, 14}},
    {"epsilon", {0, 0, 14, 16, 28, 16, 14}}, {"zeta", {31, 2, 4, 8, 16, 17, 14}},
    {"eta", {0, 0, 22, 25, 17, 1, 1}},       {"theta", {14, 17, 17, 31, 17, 17, 14}},
    {"iota", {0, 0, 4, 4, 4, 4, 2}},         {"kappa", {0, 0, 18, 20, 24, 20, 18}},
    {"lambda", {8, 4, 4, 10, 10, 17, 17}},   {"mu", {0, 0, 17, 17, 17, 30, 16}},
    {"nu", {0, 0, 17, 17, 10, 10, 4}},       {"xi", {31, 8, 14, 4, 14, 1, 14}},
    {"omicron", {0, 0, 14, 17, 17, 17, 14}}, {"pi", {0, 31, 10, 10, 10, 10, 9}},
    {"rho", {0, 14, 17, 17, 30, 16, 16}},    {"sigma", {0, 0, 31, 18, 17, 17, 14}},
    {"tau", {0, 0, 31, 4, 4, 4, 2}},         {"upsilon", {0, 0, 17, 17, 17, 17, 14}},
    {"phi", {4, 14, 21, 21, 21, 14, 4}},     {"chi", {0, 17, 10, 4, 10, 17, 0}},
    {"psi", {4, 21, 21, 21, 14, 4, 4}},      {"omega", {0, 0, 10, 17, 21, 21, 10}},
    {"infinity", {0, 0, 10, 21, 21, 10, 0}}};
int axm_symbol_bitmap(const char* name, uint8_t rows[7]) {
  if (!name || !rows)
    return AXM_INVALID;
  for (unsigned i = 0; i < sizeof(math_glyphs) / sizeof(math_glyphs[0]); ++i)
    if (!strcmp(name, math_glyphs[i].name)) {
      for (unsigned row = 0; row < 7; ++row)
        rows[row] = math_glyphs[i].row[row];
      return AXM_OK;
    }
  return AXM_UNSUPPORTED;
}
static size_t cursor_length(const struct axm_node* n) {
  return n->kind == AXM_CONSTANT || n->kind == AXM_SYMBOL ? 1 : strlen(n->text);
}
unsigned axm_child_count(enum axm_kind k) {
  switch (k) {
  case AXM_TEXT:
  case AXM_CONSTANT:
  case AXM_SYMBOL:
    return 0;
  case AXM_ROOT:
  case AXM_GROUP:
  case AXM_ABS:
  case AXM_VECTOR:
  case AXM_LIST:
  case AXM_MATRIX:
  case AXM_SYSTEM:
  case AXM_FUNCTION:
  case AXM_MATRIX_ROW:
    return 1;
  case AXM_ROW:
  case AXM_FRACTION:
  case AXM_POWER:
  case AXM_SUBSCRIPT:
  case AXM_NTH_ROOT:
  case AXM_COMMA:
  case AXM_CELLS:
  case AXM_STACK:
  case AXM_EQUATION:
  case AXM_COMPLEX:
  case AXM_INDEFINITE_INTEGRAL:
    return 2;
  case AXM_DERIVATIVE:
    return 3;
  case AXM_MATRIX2:
  case AXM_INTEGRAL:
  case AXM_SUM:
  case AXM_PRODUCT:
  case AXM_LIMIT:
    return 4;
  default:
    return 5;
  }
}
static int tree_ok(const struct axm_tree* t) {
  return t && t->nodes && t->capacity > 0 && t->capacity < AXM_NONE && t->used > 0 &&
         t->used <= t->capacity && t->root < t->used;
}
static size_t text_len(const char* s) {
  size_t n = 0;
  while (n < 32 && s[n])
    ++n;
  return n;
}
static int32_t maximum(int32_t a, int32_t b) {
  return a > b ? a : b;
}
static struct axm_node blank(void) {
  struct axm_node n = {AXM_TEXT, {AXM_NONE, AXM_NONE, AXM_NONE, AXM_NONE}, {0}};
  return n;
}
int axm_init(struct axm_tree* t, struct axm_node* nodes, uint16_t capacity) {
  if (!t || !nodes || !capacity || capacity == AXM_NONE)
    return AXM_INVALID;
  *t = (struct axm_tree){nodes, capacity, 1, 0, 0, 0};
  nodes[0] = blank();
  return 0;
}
int axm_select(struct axm_tree* t, uint16_t id, size_t cursor) {
  if (!tree_ok(t) || id >= t->used ||
      (t->nodes[id].kind != AXM_TEXT && t->nodes[id].kind != AXM_CONSTANT &&
       t->nodes[id].kind != AXM_SYMBOL) ||
      cursor > cursor_length(&t->nodes[id]) || cursor > 31)
    return AXM_INVALID;
  t->selected = id;
  t->cursor = (uint8_t)cursor;
  return 0;
}
int axm_insert(struct axm_tree* t, char c) {
  if (!tree_ok(t) || t->selected >= t->used || t->nodes[t->selected].kind != AXM_TEXT || c < 32 ||
      c > 126)
    return AXM_INVALID;
  char* s = t->nodes[t->selected].text;
  size_t n = text_len(s);
  if (n >= 31)
    return AXM_FULL;
  if (t->cursor > n)
    return AXM_INVALID;
  /* n <= 30 and cursor <= n: include the terminator within the 32-byte leaf. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memmove(s + t->cursor + 1, s + t->cursor, n - t->cursor + 1);
  s[t->cursor++] = c;
  return 0;
}
int axm_backspace(struct axm_tree* t) {
  if (!tree_ok(t) || t->selected >= t->used || t->nodes[t->selected].kind != AXM_TEXT)
    return AXM_INVALID;
  char* s = t->nodes[t->selected].text;
  size_t n = text_len(s);
  if (n > 31 || t->cursor > n)
    return AXM_INVALID;
  if (t->cursor) {
    /* cursor is in 1..n <= 31; the move stays within this same leaf. */
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    memmove(s + t->cursor - 1, s + t->cursor, n - t->cursor + 1);
    --t->cursor;
  }
  return 0;
}
int axm_wrap(struct axm_tree* t, enum axm_kind k) {
  unsigned n = axm_child_count(k);
  if (!tree_ok(t) || !n || n > 4 || t->selected >= t->used ||
      t->nodes[t->selected].kind != AXM_TEXT)
    return AXM_INVALID;
  if (n > (unsigned)(t->capacity - t->used))
    return AXM_FULL;
  uint16_t original = t->selected, first = t->used;
  t->nodes[first] = t->nodes[original];
  for (unsigned i = 1; i < n; ++i)
    t->nodes[first + i] = blank();
  t->nodes[original] = blank();
  t->nodes[original].kind = k;
  for (unsigned i = 0; i < n; ++i)
    t->nodes[original].child[i] = (uint16_t)(first + i);
  t->used += (uint16_t)n;
  t->selected = (uint16_t)(first + (n > 1));
  t->cursor = (uint8_t)text_len(t->nodes[t->selected].text);
  return 0;
}

struct layout {
  const struct axm_tree* tree;
  struct axm_box* box;
  uint8_t* state;
  axm_measure_text measure;
  void* context;
};
static int collect(const struct axm_tree* t, uint16_t id, enum axm_kind join, uint16_t* out,
                   unsigned* count, unsigned depth) {
  if (id >= t->used || depth > 64)
    return AXM_INVALID;
  if (t->nodes[id].kind == join || (join == AXM_CELLS && t->nodes[id].kind == AXM_COMMA)) {
    int rc = collect(t, t->nodes[id].child[0], join, out, count, depth + 1);
    return rc ? rc : collect(t, t->nodes[id].child[1], join, out, count, depth + 1);
  }
  if (*count >= 64)
    return AXM_RANGE;
  out[(*count)++] = id;
  return AXM_OK;
}
static int32_t align_cells(struct layout* l, uint16_t id, const int32_t* widths, unsigned* col) {
  const struct axm_node* n = &l->tree->nodes[id];
  if (n->kind != AXM_CELLS && n->kind != AXM_COMMA)
    return widths[(*col)++];
  int32_t left = align_cells(l, n->child[0], widths, col),
          right = align_cells(l, n->child[1], widths, col);
  struct axm_box* b = &l->box[id];
  b->x[0] = (left - l->box[n->child[0]].width) / 2;
  b->x[1] = left + 6 + (right - l->box[n->child[1]].width) / 2;
  b->width = left + 6 + right;
  return b->width;
}
static void stack_width(struct layout* l, uint16_t id, int32_t width) {
  l->box[id].width = width;
  if (l->tree->nodes[id].kind == AXM_STACK) {
    l->box[id].x[0] = l->box[id].x[1] = 0;
    stack_width(l, l->tree->nodes[id].child[0], width);
    stack_width(l, l->tree->nodes[id].child[1], width);
  }
}
static int matrix_grid(struct layout* l, uint16_t id) {
  uint16_t rows[64], cells[64];
  int32_t widths[64] = {0};
  unsigned nr = 0, nc = 0;
  int rc = collect(l->tree, l->tree->nodes[id].child[0], AXM_STACK, rows, &nr, 0);
  if (rc)
    return rc;
  for (unsigned r = 0; r < nr; ++r) {
    const struct axm_node* row = &l->tree->nodes[rows[r]];
    if (row->kind != AXM_MATRIX_ROW && row->kind != AXM_VECTOR)
      return AXM_INVALID;
    unsigned count = 0;
    rc = collect(l->tree, row->child[0], AXM_CELLS, cells, &count, 0);
    if (rc)
      return rc;
    if (r && count != nc)
      return AXM_INVALID;
    nc = count;
    for (unsigned c = 0; c < nc; ++c)
      widths[c] = maximum(widths[c], l->box[cells[c]].width);
  }
  int32_t width = nc ? (int32_t)(nc - 1) * 6 : 0;
  for (unsigned c = 0; c < nc; ++c)
    width += widths[c];
  for (unsigned r = 0; r < nr; ++r) {
    uint16_t child = l->tree->nodes[rows[r]].child[0];
    unsigned col = 0;
    int32_t span = align_cells(l, child, widths, &col);
    l->box[rows[r]].x[0] = (span - l->box[child].width) / 2;
    l->box[rows[r]].width = width;
  }
  stack_width(l, l->tree->nodes[id].child[0], width);
  return AXM_OK;
}
static int measure(struct layout* l, uint16_t id, unsigned depth) {
  if (id >= l->tree->used || depth > 64 || l->state[id] == 1)
    return AXM_INVALID;
  if (l->state[id] == 2)
    return AXM_INVALID;
  const struct axm_node* n = &l->tree->nodes[id];
  unsigned count = axm_child_count(n->kind);
  if (count > 4)
    return AXM_INVALID;
  l->state[id] = 1;
  struct axm_box* b = &l->box[id];
  *b = (struct axm_box){0};
  struct axm_box* c[4] = {0};
  for (unsigned i = 0; i < count; ++i) {
    int rc = measure(l, n->child[i], depth + 1);
    if (rc)
      return rc;
    c[i] = &l->box[n->child[i]];
  }
  if (n->kind == AXM_SYMBOL || n->kind == AXM_CONSTANT) {
    if (text_len(n->text) > 31)
      return AXM_INVALID;
    uint8_t glyph[7];
    if (n->kind == AXM_SYMBOL && axm_symbol_bitmap(n->text, glyph))
      return AXM_INVALID;
    if (n->kind == AXM_CONSTANT && strcmp(n->text, "pi") && strcmp(n->text, "e") &&
        strcmp(n->text, "i") && strcmp(n->text, "infinity") && strcmp(n->text, "ans"))
      return AXM_INVALID;
    b->width = !strcmp(n->text, "ans") ? 18 : 6;
    b->ascent = 7;
  } else if (n->kind == AXM_TEXT) {
    size_t len = text_len(n->text);
    if (len > 31)
      return AXM_INVALID;
    if (l->measure) {
      if (l->measure(l->context, n->text, len, b))
        return AXM_INVALID;
    } else {
      b->width = (int32_t)(len ? len * 6 : 6);
      b->ascent = 7;
    }
  } else if (n->kind == AXM_ROW || n->kind == AXM_COMMA || n->kind == AXM_CELLS ||
             n->kind == AXM_EQUATION) {
    if (!c[0] || !c[1])
      return AXM_INVALID;
    int32_t gap = n->kind == AXM_ROW && !axm_row_product(l->tree, id) ? 0 : 6;
    b->width = c[0]->width + c[1]->width + gap;
    b->ascent = maximum(c[0]->ascent, c[1]->ascent);
    b->descent = maximum(c[0]->descent, c[1]->descent);
    b->x[1] = c[0]->width + gap;
  } else if (n->kind == AXM_FRACTION) {
    if (!c[0] || !c[1])
      return AXM_INVALID;
    b->width = maximum(c[0]->width, c[1]->width) + 4;
    b->y[0] = -4 - c[0]->descent;
    b->y[1] = 1 + c[1]->ascent;
    b->ascent = 4 + c[0]->ascent + c[0]->descent;
    b->descent = 1 + c[1]->ascent + c[1]->descent;
    b->x[0] = (b->width - c[0]->width) / 2;
    b->x[1] = (b->width - c[1]->width) / 2;
  } else if (n->kind == AXM_POWER || n->kind == AXM_SUBSCRIPT) {
    if (!c[0] || !c[1])
      return AXM_INVALID;
    int32_t lift = maximum(3, c[0]->ascent / 2 + c[1]->descent);
    b->width = c[0]->width + c[1]->width + 1;
    b->ascent = maximum(c[0]->ascent, lift + c[1]->ascent);
    b->descent = maximum(c[0]->descent, c[1]->descent - lift);
    b->x[1] = c[0]->width + 1;
    b->y[1] = n->kind == AXM_SUBSCRIPT ? maximum(4, c[0]->descent + c[1]->ascent / 2) : -lift;
    b->ascent = maximum(c[0]->ascent, c[1]->ascent - b->y[1]);
    b->descent = maximum(c[0]->descent, c[1]->descent + b->y[1]);
  } else if (n->kind == AXM_ROOT) {
    if (!c[0])
      return AXM_INVALID;
    b->width = c[0]->width + 10;
    b->ascent = c[0]->ascent + 3;
    b->descent = c[0]->descent;
    b->x[0] = 8;
  } else if (n->kind == AXM_MATRIX2) {
    if (!c[0] || !c[1] || !c[2] || !c[3])
      return AXM_INVALID;
    int32_t w0 = maximum(c[0]->width, c[2]->width), w1 = maximum(c[1]->width, c[3]->width),
            td = maximum(c[0]->descent, c[1]->descent), ba = maximum(c[2]->ascent, c[3]->ascent);
    b->width = w0 + w1 + 12;
    b->ascent = 4 + td + maximum(c[0]->ascent, c[1]->ascent);
    b->descent = 1 + ba + maximum(c[2]->descent, c[3]->descent);
    for (unsigned i = 0; i < 4; ++i) {
      b->x[i] = 4 + (i % 2 ? w0 + 4 : 0) + ((i % 2 ? w1 : w0) - c[i]->width) / 2;
      b->y[i] = i < 2 ? -4 - td : 1 + ba;
    }
  } else if (n->kind == AXM_MATRIX_ROW) {
    if (!c[0])
      return AXM_INVALID;
    b->width = c[0]->width;
    b->ascent = c[0]->ascent;
    b->descent = c[0]->descent;
  } else if (n->kind == AXM_GROUP || n->kind == AXM_ABS || n->kind == AXM_VECTOR ||
             n->kind == AXM_LIST || n->kind == AXM_MATRIX || n->kind == AXM_SYSTEM ||
             n->kind == AXM_FUNCTION) {
    if (!c[0])
      return AXM_INVALID;
    if (n->kind == AXM_MATRIX) {
      int rc = matrix_grid(l, id);
      if (rc)
        return rc;
    }
    int32_t label = n->kind == AXM_FUNCTION ? (int32_t)text_len(n->text) * 6 : 0;
    if (label > 31 * 6)
      return AXM_INVALID;
    b->width = c[0]->width + 12 + label;
    b->ascent = maximum(7, c[0]->ascent);
    b->descent = c[0]->descent;
    b->x[0] = 6 + label;
  } else if (n->kind == AXM_NTH_ROOT) {
    if (!c[0] || !c[1])
      return AXM_INVALID;
    b->x[0] = c[1]->width + 8;
    b->x[1] = 0;
    b->y[1] = -maximum(4, c[0]->ascent / 2 + c[1]->descent);
    b->width = b->x[0] + c[0]->width + 2;
    b->ascent = maximum(c[0]->ascent + 3, c[1]->ascent - b->y[1]);
    b->descent = c[0]->descent;
  } else if (n->kind == AXM_STACK) {
    if (!c[0] || !c[1])
      return AXM_INVALID;
    b->width = maximum(c[0]->width, c[1]->width);
    b->ascent = 3 + c[0]->ascent + c[0]->descent;
    b->descent = 2 + c[1]->ascent + c[1]->descent;
    b->y[0] = -3 - c[0]->descent;
    b->y[1] = 2 + c[1]->ascent;
  } else if (n->kind == AXM_DERIVATIVE) {
    if (!c[0] || !c[1] || !c[2])
      return AXM_INVALID;
    int32_t den = 6 + c[1]->width + c[2]->width;
    int32_t num = 6 + c[2]->width;
    int32_t left = maximum(den, num) + 4;
    b->x[0] = left + 3;
    b->x[1] = 8;
    b->y[1] = 2 + c[1]->ascent;
    b->x[2] = 8 + c[1]->width;
    b->y[2] = b->y[1] - 4 - c[2]->descent;
    b->width = left + 3 + c[0]->width;
    b->ascent = maximum(14, maximum(c[0]->ascent, 9 + c[2]->ascent + c[2]->descent));
    b->descent = maximum(c[0]->descent, 2 + c[1]->ascent + c[1]->descent);
    b->ascent = maximum(b->ascent, c[2]->ascent - b->y[2]);
  } else if (n->kind == AXM_LIMIT) {
    if (!c[0] || !c[1] || !c[2] || !c[3])
      return AXM_INVALID;
    int32_t lower = c[1]->width + c[2]->width + c[3]->width + 12;
    int32_t left = maximum(18, lower);
    b->x[0] = left + 4;
    b->x[1] = 0;
    b->x[2] = c[1]->width + 12;
    b->x[3] = b->x[2] + c[2]->width;
    int32_t lower_ascent = maximum(c[1]->ascent, maximum(c[2]->ascent, c[3]->ascent));
    b->y[1] = b->y[2] = b->y[3] = 3 + lower_ascent;
    b->width = left + 4 + c[0]->width;
    b->ascent = maximum(7, c[0]->ascent);
    b->descent =
        maximum(c[0]->descent,
                3 + lower_ascent + maximum(c[1]->descent, maximum(c[2]->descent, c[3]->descent)));
  } else if (n->kind == AXM_COMPLEX) {
    if (!c[0] || !c[1])
      return AXM_INVALID;
    b->x[1] = c[0]->width + 6;
    b->width = b->x[1] + c[1]->width + 6;
    b->ascent = maximum(c[0]->ascent, c[1]->ascent);
    b->descent = maximum(c[0]->descent, c[1]->descent);
  } else if (n->kind == AXM_INDEFINITE_INTEGRAL) {
    if (!c[0] || !c[1])
      return AXM_INVALID;
    b->x[0] = 12;
    b->x[1] = 20 + c[0]->width;
    b->width = b->x[1] + c[1]->width;
    b->ascent = maximum(9, maximum(c[0]->ascent, c[1]->ascent));
    b->descent = maximum(7, maximum(c[0]->descent, c[1]->descent));
  } else {
    if (!c[0] || !c[1] || !c[2] || !c[3])
      return AXM_INVALID;
    int32_t left = maximum(9, maximum(c[1]->width, c[2]->width));
    b->width = left + 4 + c[0]->width + 7 + c[3]->width;
    b->ascent = maximum(maximum(c[0]->ascent, c[3]->ascent), 10 + c[2]->ascent + c[2]->descent);
    b->descent = maximum(maximum(c[0]->descent, c[3]->descent), 9 + c[1]->ascent + c[1]->descent);
    b->x[0] = left + 4;
    b->x[1] = (left - c[1]->width) / 2;
    b->x[2] = (left - c[2]->width) / 2;
    b->x[3] = left + 4 + c[0]->width + 7;
    b->y[1] = 9 + c[1]->ascent;
    b->y[2] = -10 - c[2]->descent;
    if (n->kind == AXM_SUM || n->kind == AXM_PRODUCT) {
      left = maximum(9, maximum(c[2]->width, c[3]->width + 6 + c[1]->width));
      b->x[0] = left + 4;
      b->x[3] = 0;
      b->x[1] = c[3]->width + 6;
      b->x[2] = (left - c[2]->width) / 2;
      b->y[3] = b->y[1] = 9 + maximum(c[3]->ascent, c[1]->ascent);
      b->width = b->x[0] + c[0]->width;
      b->ascent = maximum(c[0]->ascent, 10 + c[2]->ascent + c[2]->descent);
      b->descent = maximum(c[0]->descent, b->y[1] + maximum(c[1]->descent, c[3]->descent));
    }
  }
  if (b->width < 0 || b->ascent < 0 || b->descent < 0 || b->width > 32767 || b->ascent > 32767 ||
      b->descent > 32767)
    return AXM_RANGE;
  l->state[id] = 2;
  return 0;
}
int axm_layout(const struct axm_tree* t, struct axm_box* boxes, size_t count, uint8_t* workspace,
               size_t bytes, axm_measure_text measure_text, void* context) {
  if (!tree_ok(t) || !boxes || count < t->used || !workspace || bytes < t->used)
    return AXM_INVALID;
  /* The caller extent above covers every traversal byte. Newlib has no Annex K. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(workspace, 0, t->used);
  struct layout l = {t, boxes, workspace, measure_text, context};
  return measure(&l, t->root, 0);
}
static int render(const struct axm_tree* t, const struct axm_box* boxes, uint16_t id, int32_t x,
                  int32_t y, const struct axm_painter* p, unsigned depth, unsigned* remaining) {
  if (id >= t->used || depth > 64 || !*remaining)
    return AXM_INVALID;
  --*remaining;
  const struct axm_node* n = &t->nodes[id];
  const struct axm_box* b = &boxes[id];
  unsigned count = axm_child_count(n->kind);
  if (count > 4)
    return AXM_INVALID;
  if (b->width < 0 || b->width > 32767 || b->ascent < 0 || b->ascent > 32767 || b->descent < 0 ||
      b->descent > 32767)
    return AXM_RANGE;
  for (unsigned i = 0; i < count; ++i)
    if (b->x[i] < -32767 || b->x[i] > 32767 || b->y[i] < -32767 || b->y[i] > 32767)
      return AXM_RANGE;
  if (n->kind == AXM_SYMBOL || n->kind == AXM_CONSTANT) {
    uint8_t glyph[7];
    if (text_len(n->text) > 31)
      return AXM_INVALID;
    if (!axm_symbol_bitmap(n->text, glyph)) {
      for (unsigned row = 0; row < 7; ++row)
        for (unsigned col = 0; col < 5; ++col)
          if (glyph[row] & (16u >> col))
            p->line(p->context, x + (int32_t)col, y - 7 + (int32_t)row, x + (int32_t)col,
                    y - 7 + (int32_t)row);
    } else if (n->kind == AXM_CONSTANT && !strcmp(n->text, "ans"))
      p->text(p->context, x, y, "Ans", 3);
    else if (n->kind == AXM_CONSTANT && (!strcmp(n->text, "e") || !strcmp(n->text, "i")))
      p->text(p->context, x, y, n->text, 1);
    else
      return AXM_INVALID;
  } else if (n->kind == AXM_TEXT) {
    size_t len = text_len(n->text);
    if (len > 31)
      return AXM_INVALID;
    p->text(p->context, x, y, len ? n->text : "_", len ? len : 1);
  } else if (n->kind == AXM_ROW && axm_row_product(t, id))
    p->line(p->context, x + b->x[1] - 3, y - 3, x + b->x[1] - 3, y - 3);
  else if (n->kind == AXM_FRACTION)
    p->line(p->context, x, y - 2, x + b->width - 1, y - 2);
  else if (n->kind == AXM_ROOT) {
    p->line(p->context, x, y - 2, x + 2, y);
    p->line(p->context, x + 2, y, x + 4, y + b->descent);
    p->line(p->context, x + 4, y + b->descent, x + 7, y - b->ascent + 1);
    p->line(p->context, x + 7, y - b->ascent + 1, x + b->width - 1, y - b->ascent + 1);
  } else if (n->kind == AXM_MATRIX2) {
    p->line(p->context, x + 2, y - b->ascent, x, y - b->ascent);
    p->line(p->context, x, y - b->ascent, x, y + b->descent);
    p->line(p->context, x, y + b->descent, x + 2, y + b->descent);
    p->line(p->context, x + b->width - 3, y - b->ascent, x + b->width - 1, y - b->ascent);
    p->line(p->context, x + b->width - 1, y - b->ascent, x + b->width - 1, y + b->descent);
    p->line(p->context, x + b->width - 1, y + b->descent, x + b->width - 3, y + b->descent);
  } else if (n->kind == AXM_GROUP || n->kind == AXM_ABS || n->kind == AXM_VECTOR ||
             n->kind == AXM_LIST || n->kind == AXM_MATRIX || n->kind == AXM_SYSTEM ||
             n->kind == AXM_FUNCTION) {
    int32_t xx = x + b->x[0] - 6, right = x + b->width - 1;
    if (n->kind == AXM_FUNCTION)
      p->text(p->context, x, y, n->text, text_len(n->text));
    if (n->kind == AXM_GROUP || n->kind == AXM_FUNCTION) {
      p->line(p->context, xx + 4, y - b->ascent, xx + 1, y - b->ascent + 3);
      p->line(p->context, xx + 1, y - b->ascent + 3, xx + 1, y + b->descent - 3);
      p->line(p->context, xx + 1, y + b->descent - 3, xx + 4, y + b->descent);
      p->line(p->context, right - 4, y - b->ascent, right - 1, y - b->ascent + 3);
      p->line(p->context, right - 1, y - b->ascent + 3, right - 1, y + b->descent - 3);
      p->line(p->context, right - 1, y + b->descent - 3, right - 4, y + b->descent);
    } else {
      p->line(p->context, xx + 1, y - b->ascent, xx + 1, y + b->descent);
      p->line(p->context, right - 1, y - b->ascent, right - 1, y + b->descent);
      if (n->kind != AXM_ABS) {
        p->line(p->context, xx + 1, y - b->ascent, xx + 4, y - b->ascent);
        p->line(p->context, xx + 1, y + b->descent, xx + 4, y + b->descent);
        p->line(p->context, right - 1, y - b->ascent, right - 4, y - b->ascent);
        p->line(p->context, right - 1, y + b->descent, right - 4, y + b->descent);
      }
    }
  } else if (n->kind == AXM_NTH_ROOT) {
    int32_t xx = x + b->x[0] - 8;
    p->line(p->context, xx, y - 2, xx + 2, y);
    p->line(p->context, xx + 2, y, xx + 4, y + b->descent);
    p->line(p->context, xx + 4, y + b->descent, xx + 7, y - boxes[n->child[0]].ascent - 2);
    p->line(p->context, xx + 7, y - boxes[n->child[0]].ascent - 2, x + b->width - 1,
            y - boxes[n->child[0]].ascent - 2);
  } else if (n->kind == AXM_COMMA || n->kind == AXM_EQUATION || n->kind == AXM_COMPLEX) {
    p->text(p->context, x + b->x[1] - 6, y,
            n->kind == AXM_COMMA      ? ","
            : n->kind == AXM_EQUATION ? "="
                                      : "+",
            1);
    if (n->kind == AXM_COMPLEX)
      p->text(p->context, x + b->width - 6, y, "i", 1);
  } else if (n->kind == AXM_DERIVATIVE) {
    p->text(p->context, x + 2, y - 5, "d", 1);
    unsigned order_remaining = t->used;
    int order_status = render(t, boxes, n->child[2], x + 8, y - 9 - boxes[n->child[2]].descent, p,
                              depth + 1, &order_remaining);
    if (order_status)
      return order_status;
    p->text(p->context, x + 2, y + b->y[1], "d", 1);
    p->line(p->context, x, y - 2, x + b->x[0] - 4, y - 2);
  } else if (n->kind == AXM_LIMIT) {
    p->text(p->context, x, y, "lim", 3);
    p->text(p->context, x + b->x[2] - 12, y + b->y[2], "->", 2);
  } else if (n->kind == AXM_INDEFINITE_INTEGRAL) {
    p->line(p->context, x + 7, y - 8, x + 5, y - 8);
    p->line(p->context, x + 5, y - 8, x + 5, y + 6);
    p->line(p->context, x + 5, y + 6, x + 3, y + 6);
    p->text(p->context, x + b->x[1] - 6, y, "d", 1);
  } else if (n->kind == AXM_INTEGRAL || n->kind == AXM_SUM || n->kind == AXM_PRODUCT) {
    int32_t center = x + (b->x[0] - 4) / 2;
    if (n->kind == AXM_SUM || n->kind == AXM_PRODUCT)
      p->text(p->context, x + b->x[1] - 6, y + b->y[1], "=", 1);
    if (n->kind == AXM_INTEGRAL) {
      p->line(p->context, center + 2, y - 8, center, y - 8);
      p->line(p->context, center, y - 8, center, y + 6);
      p->line(p->context, center, y + 6, center - 2, y + 6);
      p->text(p->context, x + b->x[3] - 6, y, "d", 1);
    } else if (n->kind == AXM_PRODUCT) {
      p->line(p->context, center - 4, y - 7, center + 4, y - 7);
      p->line(p->context, center - 3, y - 7, center - 3, y + 5);
      p->line(p->context, center + 3, y - 7, center + 3, y + 5);
    } else {
      p->line(p->context, center + 4, y - 7, center - 4, y - 7);
      p->line(p->context, center - 4, y - 7, center + 2, y - 1);
      p->line(p->context, center + 2, y - 1, center - 4, y + 5);
      p->line(p->context, center - 4, y + 5, center + 4, y + 5);
    }
  }
  for (unsigned i = 0; i < count; ++i) {
    if (n->kind == AXM_LIMIT && i == 3 && t->nodes[n->child[i]].kind == AXM_TEXT &&
        !strcmp(t->nodes[n->child[i]].text, "0"))
      continue;
    int64_t xx = (int64_t)x + b->x[i], yy = (int64_t)y + b->y[i];
    if (xx < -1048576 || xx > 1048576 || yy < -1048576 || yy > 1048576)
      return AXM_RANGE;
    int r = render(t, boxes, n->child[i], (int32_t)xx, (int32_t)yy, p, depth + 1, remaining);
    if (r)
      return r;
  }
  return 0;
}
int axm_render(const struct axm_tree* t, const struct axm_box* boxes, int32_t x, int32_t y,
               const struct axm_painter* p) {
  if (!tree_ok(t) || !boxes || !p || !p->text || !p->line || x < -1048576 || x > 1048576 ||
      y < -1048576 || y > 1048576)
    return AXM_INVALID;
  unsigned remaining = t->used;
  return render(t, boxes, t->root, x, y, p, 0, &remaining);
}
static int row_edge(const struct axm_tree* t, uint16_t id, unsigned right, unsigned depth) {
  if (id >= t->used || depth > 64)
    return 0;
  const struct axm_node* n = &t->nodes[id];
  if (n->kind == AXM_ROW)
    return row_edge(t, n->child[right], right, depth + 1);
  if (n->kind != AXM_TEXT)
    return axm_child_count(n->kind) <= 4 ? 2 : 0;
  size_t count = text_len(n->text), at = 0;
  if (!count || count > 31)
    return 0;
  if (right) {
    while (count && n->text[count - 1] == ' ')
      --count;
    at = count ? count - 1 : 0;
  } else
    while (at < count && n->text[at] == ' ')
      ++at;
  if (!count || at >= count)
    return 0;
  char c = n->text[at];
  return (c >= '0' && c <= '9') || (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || c == '_' ||
         c == '.' || (right ? c == ')' || c == ']' || c == '!' : c == '(');
}
int axm_row_product(const struct axm_tree* t, uint16_t id) {
  if (!t || !t->nodes || id >= t->used || t->nodes[id].kind != AXM_ROW)
    return 0;
  int a = row_edge(t, t->nodes[id].child[0], 1, 0), b = row_edge(t, t->nodes[id].child[1], 0, 0);
  return a && b && (a == 2 || b == 2);
}
struct writer {
  char* text;
  size_t used, capacity;
  enum axm_dialect dialect;
};
static int append(struct writer* w, const char* s) {
  size_t n = strlen(s);
  if (n > SIZE_MAX - w->used - 1)
    return AXM_RANGE;
  if (w->text) {
    if (w->used >= w->capacity || n >= w->capacity - w->used)
      return AXM_FULL;
    for (size_t i = 0; i <= n; ++i)
      w->text[w->used + i] = s[i];
  }
  w->used += n;
  return AXM_OK;
}
static int identifier(const char* s) {
  size_t n = text_len(s);
  if (!n || n > 31)
    return 0;
  for (size_t i = 0; i < n; ++i)
    if (!((s[i] >= 'a' && s[i] <= 'z') || (s[i] >= 'A' && s[i] <= 'Z') || s[i] == '_' ||
          (i && s[i] >= '0' && s[i] <= '9')))
      return 0;
  return 1;
}
static int serial(const struct axm_tree*, uint16_t, struct writer*, unsigned, unsigned*, int);
static int residual(const struct axm_tree* t, uint16_t id, struct writer* w, unsigned depth,
                    unsigned* left) {
  if (id >= t->used || depth > 64 || !*left)
    return AXM_INVALID;
  const struct axm_node* n = &t->nodes[id];
  if (n->kind == AXM_EQUATION) {
    --*left;
    int rc = append(w, "((");
    if (!rc)
      rc = serial(t, n->child[0], w, depth + 1, left, 0);
    if (!rc)
      rc = append(w, ")-(");
    if (!rc)
      rc = serial(t, n->child[1], w, depth + 1, left, 0);
    return rc ? rc : append(w, "))");
  }
  if (n->kind == AXM_SYSTEM) {
    --*left;
    int rc = append(w, w->dialect == AXM_ASPEX_EIGENMATH ? "vector(" : "(");
    if (!rc)
      rc = residual(t, n->child[0], w, depth + 1, left);
    return rc ? rc : append(w, ")");
  }
  if (n->kind == AXM_GROUP) {
    --*left;
    int rc = append(w, "(");
    if (!rc)
      rc = residual(t, n->child[0], w, depth + 1, left);
    return rc ? rc : append(w, ")");
  }
  if (n->kind == AXM_STACK) {
    --*left;
    int rc = residual(t, n->child[0], w, depth + 1, left);
    if (!rc)
      rc = append(w, ",");
    return rc ? rc : residual(t, n->child[1], w, depth + 1, left);
  }
  return serial(t, id, w, depth, left, 0);
}
static int solver_arguments(const struct axm_tree* t, uint16_t id, struct writer* w, unsigned depth,
                            unsigned* left, int* first) {
  if (id >= t->used || depth > 64 || !*left)
    return AXM_INVALID;
  if (t->nodes[id].kind == AXM_COMMA) {
    --*left;
    int rc = solver_arguments(t, t->nodes[id].child[0], w, depth + 1, left, first);
    if (!rc)
      rc = append(w, ",");
    return rc ? rc : solver_arguments(t, t->nodes[id].child[1], w, depth + 1, left, first);
  }
  if (*first) {
    *first = 0;
    return residual(t, id, w, depth, left);
  }
  return serial(t, id, w, depth, left, 0);
}
static int serial(const struct axm_tree* t, uint16_t id, struct writer* w, unsigned depth,
                  unsigned* remaining, int allow_empty) {
  if (id >= t->used || depth > 64 || !*remaining)
    return AXM_INVALID;
  --*remaining;
  const struct axm_node* n = &t->nodes[id];
  unsigned count = axm_child_count(n->kind);
  if (count > 4)
    return AXM_INVALID;
  if (n->kind == AXM_TEXT) {
    size_t len = text_len(n->text);
    if ((!len && !allow_empty) || len > 31)
      return AXM_INVALID;
    for (size_t i = 0; i < len; ++i)
      if ((unsigned char)n->text[i] < 32 || (unsigned char)n->text[i] > 126)
        return AXM_INVALID;
    return append(w, n->text);
  }
  if (n->kind == AXM_SYMBOL) {
    uint8_t glyph[7];
    if (text_len(n->text) > 31 || axm_symbol_bitmap(n->text, glyph))
      return AXM_INVALID;
    if (w->dialect == AXM_NEUTRAL) {
      int rc = append(w, "symbol(");
      if (!rc)
        rc = append(w, n->text);
      return rc ? rc : append(w, ")");
    }
    return append(w, n->text);
  }
  if (n->kind == AXM_CONSTANT) {
    if (!text_len(n->text) || text_len(n->text) > 31)
      return AXM_INVALID;
    if (w->dialect == AXM_NEUTRAL) {
      if (strcmp(n->text, "pi") && strcmp(n->text, "e") && strcmp(n->text, "i") &&
          strcmp(n->text, "infinity") && strcmp(n->text, "ans"))
        return AXM_INVALID;
      int rc = append(w, "constant(");
      if (!rc)
        rc = append(w, n->text);
      return rc ? rc : append(w, ")");
    }
    if (!strcmp(n->text, "ans"))
      return append(w, "last");
    if (!strcmp(n->text, "pi"))
      return append(w, "pi");
    if (!strcmp(n->text, "e"))
      return append(w, "exp(1)");
    if (!strcmp(n->text, "i"))
      return append(w, "sqrt(-1)");
    if (!strcmp(n->text, "infinity"))
      return append(w, "infty");
    return AXM_INVALID;
  }
  int rc = 0;
#define PUT(s)                                                                                     \
  do {                                                                                             \
    rc = append(w, s);                                                                             \
    if (rc)                                                                                        \
      return rc;                                                                                   \
  } while (0)
#define CHILD(i)                                                                                   \
  do {                                                                                             \
    rc = serial(t, n->child[i], w, depth + 1, remaining, n->kind == AXM_ROW);                      \
    if (rc)                                                                                        \
      return rc;                                                                                   \
  } while (0)
  if (n->kind == AXM_FUNCTION && w->dialect != AXM_NEUTRAL && identifier(n->text) &&
      (!strcmp(n->text, "solve") || !strcmp(n->text, "nsolve"))) {
    PUT(n->text);
    PUT("(");
    int first = 1;
    rc = solver_arguments(t, n->child[0], w, depth + 1, remaining, &first);
    if (rc)
      return rc;
    PUT(")");
  } else if (n->kind == AXM_FUNCTION && w->dialect != AXM_NEUTRAL && !strcmp(n->text, "log10")) {
    if (t->nodes[n->child[0]].kind == AXM_COMMA)
      return AXM_UNSUPPORTED;
    PUT("(log(");
    CHILD(0);
    PUT(")/log(10))");
  } else if (n->kind == AXM_ROW || n->kind == AXM_COMMA || n->kind == AXM_CELLS ||
             n->kind == AXM_STACK) {
    CHILD(0);
    if (n->kind != AXM_ROW)
      PUT(",");
    else if (axm_row_product(t, id))
      PUT("*");
    CHILD(1);
  } else if (n->kind == AXM_ROOT || n->kind == AXM_ABS || n->kind == AXM_GROUP ||
             n->kind == AXM_FUNCTION) {
    if (n->kind == AXM_FUNCTION) {
      if (!identifier(n->text))
        return AXM_INVALID;
      PUT(n->text);
    } else if (n->kind == AXM_ROOT)
      PUT("sqrt");
    else if (n->kind == AXM_ABS)
      PUT("abs");
    PUT("(");
    CHILD(0);
    PUT(")");
  } else if (n->kind == AXM_SUBSCRIPT) {
    PUT("(");
    CHILD(0);
    PUT(")[");
    CHILD(1);
    PUT("]");
  } else if (n->kind == AXM_NTH_ROOT && w->dialect == AXM_NEUTRAL) {
    PUT("root(");
    CHILD(0);
    PUT(",");
    CHILD(1);
    PUT(")");
  } else if (n->kind == AXM_FRACTION || n->kind == AXM_POWER || n->kind == AXM_NTH_ROOT) {
    PUT("((");
    CHILD(0);
    PUT(n->kind == AXM_FRACTION ? ")/(" : n->kind == AXM_POWER ? ")^(" : ")^(1/(");
    CHILD(1);
    PUT(n->kind == AXM_NTH_ROOT ? ")))" : "))");
  } else if (n->kind == AXM_MATRIX2) {
    PUT("((");
    CHILD(0);
    PUT(",");
    CHILD(1);
    PUT("),(");
    CHILD(2);
    PUT(",");
    CHILD(3);
    PUT("))");
  } else if (n->kind == AXM_VECTOR || n->kind == AXM_MATRIX_ROW || n->kind == AXM_LIST ||
             n->kind == AXM_MATRIX || n->kind == AXM_SYSTEM) {
    if (n->kind == AXM_SYSTEM && w->dialect != AXM_NEUTRAL)
      return AXM_UNSUPPORTED;
    if (w->dialect == AXM_EIGENMATH) {
      if (n->kind == AXM_LIST || n->kind == AXM_SYSTEM)
        return AXM_UNSUPPORTED;
      if (n->child[0] >= t->used)
        return AXM_INVALID;
      if (((n->kind == AXM_VECTOR || n->kind == AXM_MATRIX_ROW) &&
           t->nodes[n->child[0]].kind != AXM_COMMA && t->nodes[n->child[0]].kind != AXM_CELLS) ||
          (n->kind == AXM_MATRIX && t->nodes[n->child[0]].kind != AXM_STACK))
        return AXM_UNSUPPORTED;
    } else
      PUT((n->kind == AXM_VECTOR || n->kind == AXM_MATRIX_ROW) ? "vector"
          : n->kind == AXM_LIST                                ? "list"
          : n->kind == AXM_MATRIX                              ? "matrix"
                                                               : "system");
    PUT("(");
    CHILD(0);
    PUT(")");
  } else if (n->kind == AXM_EQUATION) {
    if (w->dialect != AXM_NEUTRAL)
      return AXM_UNSUPPORTED;
    PUT("eq(");
    CHILD(0);
    PUT(",");
    CHILD(1);
    PUT(")");
  } else if (n->kind == AXM_COMPLEX) {
    if (w->dialect == AXM_NEUTRAL) {
      PUT("complex(");
      CHILD(0);
      PUT(",");
      CHILD(1);
      PUT(")");
    } else {
      PUT("((");
      CHILD(0);
      PUT(")+((");
      CHILD(1);
      PUT(")*sqrt(-1)))");
    }
  } else if (n->kind == AXM_DERIVATIVE) {
    PUT("d(");
    CHILD(0);
    PUT(",");
    CHILD(1);
    PUT(",");
    CHILD(2);
    PUT(")");
  } else if (n->kind == AXM_LIMIT) {
    PUT("limit(");
    CHILD(0);
    PUT(",");
    CHILD(1);
    PUT(",");
    CHILD(2);
    PUT(",");
    CHILD(3);
    PUT(")");
  } else if (n->kind == AXM_INDEFINITE_INTEGRAL) {
    PUT("integral(");
    CHILD(0);
    PUT(",");
    CHILD(1);
    PUT(")");
  } else if (n->kind == AXM_INTEGRAL || n->kind == AXM_SUM || n->kind == AXM_PRODUCT) {
    PUT(n->kind == AXM_INTEGRAL ? "defint(" : n->kind == AXM_SUM ? "sum(" : "product(");
    if (w->dialect != AXM_NEUTRAL && n->kind != AXM_INTEGRAL) {
      CHILD(3);
      PUT(",");
      CHILD(1);
      PUT(",");
      CHILD(2);
      PUT(",");
      CHILD(0);
    } else {
      CHILD(0);
      PUT(",");
      CHILD(3);
      PUT(",");
      CHILD(1);
      PUT(",");
      CHILD(2);
    }
    PUT(")");
  } else
    return AXM_INVALID;
  return AXM_OK;
#undef PUT
#undef CHILD
}
int axm_serialize_ex(const struct axm_tree* t, enum axm_dialect dialect, char* output,
                     size_t capacity, size_t* needed) {
  if (needed)
    *needed = 0;
  if (output && capacity)
    output[0] = 0;
  if (!tree_ok(t) || (unsigned)dialect > AXM_ASPEX_EIGENMATH || (output && !capacity))
    return AXM_INVALID;
  struct writer w = {NULL, 0, 0, dialect};
  unsigned remaining = t->used;
  int rc = serial(t, t->root, &w, 0, &remaining, 0);
  if (rc)
    return rc;
  if (!w.used)
    return AXM_INVALID;
  if (needed)
    *needed = w.used + 1;
  if (!output)
    return AXM_OK;
  if (capacity <= w.used)
    return AXM_FULL;
  w = (struct writer){output, 0, capacity, dialect};
  remaining = t->used;
  rc = serial(t, t->root, &w, 0, &remaining, 0);
  if (rc)
    output[0] = 0;
  return rc;
}
int axm_serialize(const struct axm_tree* t, char* output, size_t capacity) {
  if (!output || !capacity)
    return AXM_INVALID;
  return axm_serialize_ex(t, AXM_EIGENMATH, output, capacity, NULL);
}

struct movement {
  const struct axm_tree* tree;
  const struct axm_box* boxes;
  uint16_t previous, before, after, target;
  int found, selecting;
  enum axm_direction direction;
  int32_t fx, fy, score;
  unsigned remaining;
};
static int find_field(struct movement* m, uint16_t id, int32_t x, int32_t y, unsigned depth) {
  if (id >= m->tree->used || depth > 64 || !m->remaining)
    return AXM_INVALID;
  --m->remaining;
  const struct axm_node* n = &m->tree->nodes[id];
  const struct axm_box* b = &m->boxes[id];
  unsigned count = axm_child_count(n->kind);
  if (count > 4 || b->width < 0 || b->width > 32767)
    return AXM_INVALID;
  if (!count) {
    if (text_len(n->text) > 31)
      return AXM_INVALID;
    if (!m->selecting) {
      if (id == m->tree->selected) {
        m->before = m->previous;
        m->found = 1;
        m->fx = x + b->width / 2;
        m->fy = y;
      } else if (m->found && m->after == AXM_NONE)
        m->after = id;
      m->previous = id;
    } else if (id != m->tree->selected &&
               ((m->direction == AXM_UP && y < m->fy) || (m->direction == AXM_DOWN && y > m->fy))) {
      int32_t dx = x + b->width / 2 - m->fx, dy = y - m->fy;
      int32_t score = (dy < 0 ? -dy : dy) * 4 + (dx < 0 ? -dx : dx);
      if (score < m->score) {
        m->score = score;
        m->target = id;
      }
    }
  }
  for (unsigned i = 0; i < count; ++i) {
    if (b->x[i] < -32767 || b->x[i] > 32767 || b->y[i] < -32767 || b->y[i] > 32767)
      return AXM_RANGE;
    int status = find_field(m, n->child[i], x + b->x[i], y + b->y[i], depth + 1);
    if (status)
      return status;
  }
  return AXM_OK;
}
int axm_move(struct axm_tree* t, const struct axm_box* boxes, enum axm_direction direction) {
  if (!tree_ok(t) || !boxes || (unsigned)direction > AXM_DOWN || t->selected >= t->used ||
      (t->nodes[t->selected].kind != AXM_TEXT && t->nodes[t->selected].kind != AXM_CONSTANT &&
       t->nodes[t->selected].kind != AXM_SYMBOL))
    return AXM_INVALID;
  size_t length = cursor_length(&t->nodes[t->selected]);
  if (length > 31 || t->cursor > length)
    return AXM_INVALID;
  struct movement m = {t, boxes,     AXM_NONE, AXM_NONE, AXM_NONE,   AXM_NONE, 0,
                       0, direction, 0,        0,        0x7fffffff, t->used};
  int status = find_field(&m, t->root, 0, 0, 0);
  if (status || !m.found)
    return status ? status : AXM_INVALID;
  if (direction == AXM_LEFT && t->cursor) {
    --t->cursor;
    return AXM_OK;
  }
  if (direction == AXM_RIGHT && t->cursor < length) {
    ++t->cursor;
    return AXM_OK;
  }
  uint16_t target = direction == AXM_LEFT ? m.before : m.after;
  if (direction == AXM_UP || direction == AXM_DOWN) {
    m.selecting = 1;
    m.remaining = t->used;
    status = find_field(&m, t->root, 0, 0, 0);
    if (status)
      return status;
    target = m.target;
  }
  if (target == AXM_NONE)
    return AXM_OK;
  length = cursor_length(&t->nodes[target]);
  size_t cursor = direction == AXM_LEFT ? length : direction == AXM_RIGHT ? 0 : t->cursor;
  if (cursor > length)
    cursor = length;
  return axm_select(t, target, cursor);
}

static int position_walk(const struct axm_tree* t, const struct axm_box* b, uint16_t at,
                         uint16_t target, int32_t x, int32_t y, int32_t* ox, int32_t* oy,
                         unsigned depth, unsigned* left) {
  if (at >= t->used || depth > 64 || !*left)
    return AXM_INVALID;
  --*left;
  if (at == target) {
    *ox = x;
    *oy = y;
    return 1;
  }
  unsigned count = axm_child_count(t->nodes[at].kind);
  if (count > 4)
    return AXM_INVALID;
  for (unsigned i = 0; i < count; ++i) {
    int64_t xx = (int64_t)x + b[at].x[i], yy = (int64_t)y + b[at].y[i];
    if (xx < -1048576 || xx > 1048576 || yy < -1048576 || yy > 1048576)
      return AXM_RANGE;
    int rc = position_walk(t, b, t->nodes[at].child[i], target, (int32_t)xx, (int32_t)yy, ox, oy,
                           depth + 1, left);
    if (rc)
      return rc;
  }
  return 0;
}
int axm_position(const struct axm_tree* t, const struct axm_box* b, uint16_t id, int32_t* x,
                 int32_t* y) {
  if (!tree_ok(t) || !b || id >= t->used || !x || !y)
    return AXM_INVALID;
  unsigned left = t->used;
  int rc = position_walk(t, b, t->root, id, 0, 0, x, y, 0, &left);
  return rc == 1 ? AXM_OK : rc ? rc : AXM_INVALID;
}
