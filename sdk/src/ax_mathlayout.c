/* SPDX-License-Identifier: MIT. Natural typography with a legible script floor. */
#include "ax_mathui.h"
#include <string.h>

static int32_t max32(int32_t a, int32_t b) {
  return a > b ? a : b;
}
static int32_t cell(unsigned script) {
  return script ? 4 : 6;
}
static int32_t height(unsigned script) {
  return script ? 5 : 7;
}
static int32_t hx(int32_t n, unsigned script) {
  return script ? (n * 4 + 5) / 6 : n;
}
static int32_t vy(int32_t n, unsigned script) {
  return script ? (n * 5 + 6) / 7 : n;
}
static size_t length32(const char* s) {
  size_t n = 0;
  while (n < 32 && s[n])
    ++n;
  return n;
}
static unsigned script_child(enum axm_kind kind, unsigned child, unsigned script) {
  if (script)
    return 1;
  return ((kind == AXM_POWER || kind == AXM_SUBSCRIPT || kind == AXM_NTH_ROOT) && child == 1) ||
         (kind == AXM_DERIVATIVE && child == 2) ||
         ((kind == AXM_INTEGRAL || kind == AXM_SUM || kind == AXM_PRODUCT) &&
          (child == 1 || child == 2)) ||
         ((kind == AXM_SUM || kind == AXM_PRODUCT) && child == 3) ||
         (kind == AXM_LIMIT && child != 0);
}
static int atomic(const struct axm_tree* t, uint16_t id, unsigned depth) {
  if (id >= t->used || depth > 64)
    return 0;
  const struct axm_node* n = &t->nodes[id];
  if (n->kind == AXM_ROW)
    return atomic(t, n->child[0], depth + 1) && atomic(t, n->child[1], depth + 1) &&
           !axm_row_product(t, id);
  if (n->kind == AXM_TEXT) {
    size_t count = length32(n->text);
    if (count > 31)
      return 0;
    for (size_t i = 0; i < count; ++i) {
      char c = n->text[i];
      if (!((c >= '0' && c <= '9') || (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') ||
            c == '.' || c == '_'))
        return 0;
    }
    return 1;
  }
  return n->kind == AXM_CONSTANT || n->kind == AXM_SYMBOL || n->kind == AXM_GROUP ||
         n->kind == AXM_ABS || n->kind == AXM_ROOT || n->kind == AXM_NTH_ROOT ||
         n->kind == AXM_POWER || n->kind == AXM_SUBSCRIPT || n->kind == AXM_FUNCTION ||
         n->kind == AXM_VECTOR || n->kind == AXM_MATRIX || n->kind == AXM_MATRIX2 ||
         n->kind == AXM_LIST;
}
static int grouped_child(const struct axm_tree* t, uint16_t id, unsigned slot) {
  const struct axm_node* n = &t->nodes[id];
  if (!((slot == 0 &&
         (n->kind == AXM_POWER || n->kind == AXM_SUBSCRIPT || n->kind == AXM_DERIVATIVE ||
          n->kind == AXM_SUM || n->kind == AXM_PRODUCT)) ||
        (slot == 1 && n->kind == AXM_COMPLEX)))
    return 0;
  uint16_t child = n->child[slot];
  if (child >= t->used)
    return 0;
  return !atomic(t, child, 0) || (n->kind == AXM_POWER && t->nodes[child].kind == AXM_POWER);
}
static int direction_value(const struct axm_tree* t, uint16_t id) {
  if (id >= t->used)
    return 2;
  const struct axm_node* n = &t->nodes[id];
  if (n->kind == AXM_TEXT) {
    if (!strcmp(n->text, "0"))
      return 0;
    if (!strcmp(n->text, "1") || !strcmp(n->text, "+1"))
      return 1;
    if (!strcmp(n->text, "-1"))
      return -1;
  } else if (n->kind == AXM_ROW && n->child[0] < t->used && n->child[1] < t->used) {
    const struct axm_node *a = &t->nodes[n->child[0]], *b = &t->nodes[n->child[1]];
    if (a->kind == AXM_TEXT && b->kind == AXM_TEXT && !strcmp(b->text, "1")) {
      if (!strcmp(a->text, "+"))
        return 1;
      if (!strcmp(a->text, "-"))
        return -1;
    }
  }
  return 2;
}
struct small_glyph {
  char c;
  uint8_t row[5];
};
/* Original 3x5 script alphabet: mathematical case remains significant. */
static const struct small_glyph small[] = {
    {'0', {7, 5, 5, 5, 7}}, {'1', {2, 6, 2, 2, 7}}, {'2', {7, 1, 7, 4, 7}}, {'3', {7, 1, 7, 1, 7}},
    {'4', {5, 5, 7, 1, 1}}, {'5', {7, 4, 7, 1, 7}}, {'6', {7, 4, 7, 5, 7}}, {'7', {7, 1, 2, 2, 2}},
    {'8', {7, 5, 7, 5, 7}}, {'9', {7, 5, 7, 1, 7}}, {'A', {2, 5, 7, 5, 5}}, {'B', {6, 5, 6, 5, 6}},
    {'C', {3, 4, 4, 4, 3}}, {'D', {6, 5, 5, 5, 6}}, {'E', {7, 4, 6, 4, 7}}, {'F', {7, 4, 6, 4, 4}},
    {'G', {3, 4, 5, 5, 3}}, {'H', {5, 5, 7, 5, 5}}, {'I', {7, 2, 2, 2, 7}}, {'J', {1, 1, 1, 5, 2}},
    {'K', {5, 5, 6, 5, 5}}, {'L', {4, 4, 4, 4, 7}}, {'M', {5, 7, 7, 5, 5}}, {'N', {5, 7, 7, 7, 5}},
    {'O', {2, 5, 5, 5, 2}}, {'P', {6, 5, 6, 4, 4}}, {'Q', {2, 5, 5, 3, 1}}, {'R', {6, 5, 6, 5, 5}},
    {'S', {3, 4, 2, 1, 6}}, {'T', {7, 2, 2, 2, 2}}, {'U', {5, 5, 5, 5, 7}}, {'V', {5, 5, 5, 5, 2}},
    {'W', {5, 5, 7, 7, 5}}, {'X', {5, 5, 2, 5, 5}}, {'Y', {5, 5, 2, 2, 2}}, {'Z', {7, 1, 2, 4, 7}},
    {'a', {0, 3, 5, 7, 5}}, {'b', {4, 6, 5, 5, 6}}, {'c', {0, 3, 4, 4, 3}}, {'d', {1, 3, 5, 5, 3}},
    {'e', {0, 3, 7, 4, 3}}, {'f', {1, 2, 7, 2, 2}}, {'g', {0, 3, 5, 3, 1}}, {'h', {4, 6, 5, 5, 5}},
    {'i', {2, 0, 2, 2, 2}}, {'j', {1, 0, 1, 5, 2}}, {'k', {4, 5, 6, 5, 5}}, {'l', {6, 2, 2, 2, 3}},
    {'m', {0, 5, 7, 7, 5}}, {'n', {0, 6, 5, 5, 5}}, {'o', {0, 2, 5, 5, 2}}, {'p', {0, 6, 5, 6, 4}},
    {'q', {0, 3, 5, 3, 1}}, {'r', {0, 6, 5, 4, 4}}, {'s', {0, 3, 6, 1, 6}}, {'t', {2, 7, 2, 2, 3}},
    {'u', {0, 5, 5, 5, 3}}, {'v', {0, 5, 5, 5, 2}}, {'w', {0, 5, 7, 7, 5}}, {'x', {0, 5, 2, 5, 0}},
    {'y', {0, 5, 5, 3, 1}}, {'z', {0, 7, 1, 2, 7}}, {'+', {0, 2, 7, 2, 0}}, {'-', {0, 0, 7, 0, 0}},
    {'*', {0, 5, 2, 5, 0}}, {'/', {1, 1, 2, 4, 4}}, {'=', {0, 7, 0, 7, 0}}, {'^', {2, 5, 0, 0, 0}},
    {'(', {1, 2, 2, 2, 1}}, {')', {4, 2, 2, 2, 4}}, {'[', {3, 2, 2, 2, 3}}, {']', {6, 2, 2, 2, 6}},
    {',', {0, 0, 0, 2, 4}}, {'.', {0, 0, 0, 0, 2}}, {':', {0, 2, 0, 2, 0}}, {'!', {2, 2, 2, 0, 2}},
    {'?', {6, 1, 2, 0, 2}}, {'<', {1, 2, 4, 2, 1}}, {'>', {4, 2, 1, 2, 4}}, {'_', {0, 0, 0, 0, 7}},
    {'|', {2, 2, 2, 2, 2}}, {' ', {0, 0, 0, 0, 0}}};
static void bitmap(const struct axm_painter* p, int32_t x, int32_t y, const uint8_t* rows,
                   unsigned w, unsigned h) {
  for (unsigned r = 0; r < h; ++r)
    for (unsigned c = 0; c < w; ++c)
      if (rows[r] & (1u << (w - c - 1)))
        p->line(p->context, x + (int32_t)c, y - (int32_t)h + (int32_t)r, x + (int32_t)c,
                y - (int32_t)h + (int32_t)r);
}
static void text(const struct axm_painter* p, int32_t x, int32_t y, const char* s, size_t bytes,
                 unsigned script) {
  if (!script) {
    p->text(p->context, x, y, s, bytes);
    return;
  }
  for (size_t i = 0; i < bytes; ++i) {
    const uint8_t* rows = NULL;
    for (unsigned j = 0; j < sizeof(small) / sizeof(*small); ++j)
      if (small[j].c == s[i]) {
        rows = small[j].row;
        break;
      }
    if (!rows)
      for (unsigned j = 0; j < sizeof(small) / sizeof(*small); ++j)
        if (small[j].c == '?')
          rows = small[j].row;
    bitmap(p, x + (int32_t)i * 4, y, rows, 3, 5);
  }
}
static void symbol(const struct axm_painter* p, int32_t x, int32_t y, const uint8_t original[7],
                   unsigned script) {
  if (!script) {
    bitmap(p, x, y, original, 5, 7);
    return;
  }
  uint8_t rows[5] = {0};
  for (unsigned r = 0; r < 5; ++r) {
    unsigned source = r == 0 ? 0 : r + 1;
    uint8_t row = (uint8_t)(original[source] | (r == 0 ? original[1] : r == 4 ? original[6] : 0));
    rows[r] = (uint8_t)((row & 24 ? 4 : 0) | (row & 4 ? 2 : 0) | (row & 3 ? 1 : 0));
  }
  bitmap(p, x, y, rows, 3, 5);
}
struct layout {
  const struct axm_tree* tree;
  struct axm_box* box;
  uint8_t* seen;
};
static int collect(const struct axm_tree* t, uint16_t id, enum axm_kind join, uint16_t out[64],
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
static int32_t align_cells(struct layout* l, uint16_t id, const int32_t widths[64], unsigned* col,
                           int32_t gap) {
  const struct axm_node* n = &l->tree->nodes[id];
  if (n->kind != AXM_CELLS && n->kind != AXM_COMMA)
    return widths[(*col)++];
  int32_t a = align_cells(l, n->child[0], widths, col, gap),
          b = align_cells(l, n->child[1], widths, col, gap);
  l->box[id].x[0] = (a - l->box[n->child[0]].width) / 2;
  l->box[id].x[1] = a + gap + (b - l->box[n->child[1]].width) / 2;
  l->box[id].width = a + b + gap;
  return a + b + gap;
}
static void stack_width(struct layout* l, uint16_t id, int32_t width) {
  l->box[id].width = width;
  if (l->tree->nodes[id].kind == AXM_STACK) {
    l->box[id].x[0] = l->box[id].x[1] = 0;
    stack_width(l, l->tree->nodes[id].child[0], width);
    stack_width(l, l->tree->nodes[id].child[1], width);
  }
}
static int matrix(struct layout* l, uint16_t id, unsigned script) {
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
    if (r && nc != count)
      return AXM_INVALID;
    nc = count;
    for (unsigned c = 0; c < nc; ++c)
      widths[c] = max32(widths[c], l->box[cells[c]].width);
  }
  int32_t gap = cell(script), width = nc ? (int32_t)(nc - 1) * gap : 0;
  for (unsigned c = 0; c < nc; ++c)
    width += widths[c];
  for (unsigned r = 0; r < nr; ++r) {
    uint16_t child = l->tree->nodes[rows[r]].child[0];
    unsigned col = 0;
    int32_t span = align_cells(l, child, widths, &col, gap);
    l->box[rows[r]].x[0] = (span - l->box[child].width) / 2;
    l->box[rows[r]].width = width;
  }
  stack_width(l, l->tree->nodes[id].child[0], width);
  return AXM_OK;
}
static int measure(struct layout* l, uint16_t id, unsigned depth, unsigned script) {
  if (id >= l->tree->used || depth > 64 || l->seen[id])
    return AXM_INVALID;
  l->seen[id] = 1;
  const struct axm_node* n = &l->tree->nodes[id];
  unsigned count = axm_child_count(n->kind);
  if (count > 4)
    return AXM_INVALID;
  struct axm_box* b = &l->box[id];
  *b = (struct axm_box){0};
  struct axm_box* c[4] = {0};
  for (unsigned i = 0; i < count; ++i) {
    int rc = measure(l, n->child[i], depth + 1, script_child(n->kind, i, script));
    if (rc)
      return rc;
    c[i] = &l->box[n->child[i]];
  }
  int32_t cw = cell(script), fh = height(script), gap = hx(4, script);
  if (n->kind == AXM_TEXT) {
    size_t len = length32(n->text);
    if (len > 31)
      return AXM_INVALID;
    b->width = (int32_t)(len ? len : 1) * cw;
    b->ascent = fh;
  } else if (n->kind == AXM_CONSTANT || n->kind == AXM_SYMBOL) {
    uint8_t glyph[7];
    if (length32(n->text) > 31)
      return AXM_INVALID;
    if (n->kind == AXM_SYMBOL && axm_symbol_bitmap(n->text, glyph))
      return AXM_INVALID;
    if (n->kind == AXM_CONSTANT && strcmp(n->text, "pi") && strcmp(n->text, "e") &&
        strcmp(n->text, "i") && strcmp(n->text, "infinity") && strcmp(n->text, "ans"))
      return AXM_INVALID;
    b->width = !strcmp(n->text, "ans") ? 3 * cw : !strcmp(n->text, "infinity") ? 6 : cw;
    b->ascent = fh;
  } else if (n->kind == AXM_ROW || n->kind == AXM_COMMA || n->kind == AXM_CELLS ||
             n->kind == AXM_EQUATION) {
    int32_t space = n->kind == AXM_ROW && !axm_row_product(l->tree, id) ? 0 : cw;
    b->width = c[0]->width + c[1]->width + space;
    b->x[1] = c[0]->width + space;
    b->ascent = max32(c[0]->ascent, c[1]->ascent);
    b->descent = max32(c[0]->descent, c[1]->descent);
  } else if (n->kind == AXM_FRACTION) {
    b->width = max32(c[0]->width, c[1]->width) + gap;
    b->x[0] = (b->width - c[0]->width) / 2;
    b->x[1] = (b->width - c[1]->width) / 2;
    b->y[0] = -vy(4, script) - c[0]->descent;
    b->y[1] = 1 + c[1]->ascent;
    b->ascent = c[0]->ascent - b->y[0];
    b->descent = b->y[1] + c[1]->descent;
  } else if (n->kind == AXM_POWER || n->kind == AXM_SUBSCRIPT) {
    b->x[0] = grouped_child(l->tree, id, 0) ? cw : 0;
    b->x[1] = c[0]->width + 2 * b->x[0] + 1;
    b->y[1] = n->kind == AXM_POWER ? -max32(vy(3, script), c[0]->ascent / 2 + c[1]->descent)
                                   : max32(vy(3, script), c[0]->descent + c[1]->ascent / 2);
    b->width = b->x[1] + c[1]->width;
    b->ascent = max32(c[0]->ascent, c[1]->ascent - b->y[1]);
    b->descent = max32(c[0]->descent, c[1]->descent + b->y[1]);
  } else if (n->kind == AXM_ROOT || n->kind == AXM_NTH_ROOT) {
    b->x[0] = hx(8, script) + (n->kind == AXM_NTH_ROOT ? c[1]->width : 0);
    b->width = b->x[0] + c[0]->width + hx(2, script);
    b->ascent = c[0]->ascent + vy(3, script);
    b->descent = c[0]->descent;
    if (n->kind == AXM_NTH_ROOT) {
      b->y[1] = -max32(vy(4, script), c[0]->ascent / 2 + c[1]->descent);
      b->ascent = max32(b->ascent, c[1]->ascent - b->y[1]);
    }
  } else if (n->kind == AXM_MATRIX2) {
    int32_t w0 = max32(c[0]->width, c[2]->width), w1 = max32(c[1]->width, c[3]->width),
            td = max32(c[0]->descent, c[1]->descent), ba = max32(c[2]->ascent, c[3]->ascent);
    b->width = w0 + w1 + 3 * gap;
    b->ascent = vy(4, script) + td + max32(c[0]->ascent, c[1]->ascent);
    b->descent = 1 + ba + max32(c[2]->descent, c[3]->descent);
    for (unsigned i = 0; i < 4; ++i) {
      b->x[i] = gap + (i % 2 ? w0 + gap : 0) + ((i % 2 ? w1 : w0) - c[i]->width) / 2;
      b->y[i] = i < 2 ? -vy(4, script) - td : 1 + ba;
    }
  } else if (n->kind == AXM_MATRIX_ROW) {
    *b = *c[0];
    for (unsigned i = 0; i < 4; ++i)
      b->x[i] = b->y[i] = 0;
  } else if (n->kind == AXM_STACK) {
    b->width = max32(c[0]->width, c[1]->width);
    b->ascent = vy(3, script) + c[0]->ascent + c[0]->descent;
    b->descent = vy(2, script) + c[1]->ascent + c[1]->descent;
    b->y[0] = -vy(3, script) - c[0]->descent;
    b->y[1] = vy(2, script) + c[1]->ascent;
  } else if (n->kind == AXM_GROUP || n->kind == AXM_ABS || n->kind == AXM_VECTOR ||
             n->kind == AXM_LIST || n->kind == AXM_MATRIX || n->kind == AXM_SYSTEM ||
             n->kind == AXM_FUNCTION) {
    if (n->kind == AXM_MATRIX) {
      int rc = matrix(l, id, script);
      if (rc)
        return rc;
    }
    size_t label = n->kind == AXM_FUNCTION ? length32(n->text) : 0;
    if (label > 31 || (n->kind == AXM_FUNCTION && !label))
      return AXM_INVALID;
    b->x[0] = (int32_t)(label + 1) * cw;
    b->width = b->x[0] + c[0]->width + (n->kind == AXM_SYSTEM ? 0 : cw);
    b->ascent = max32(fh, c[0]->ascent);
    b->descent = c[0]->descent;
  } else if (n->kind == AXM_DERIVATIVE) {
    int32_t left = cw + c[1]->width + c[2]->width + gap;
    int32_t enclosure = grouped_child(l->tree, id, 0) ? cw : 0;
    b->x[0] = left + hx(3, script) + enclosure;
    b->x[1] = hx(2, script) + cw;
    b->y[1] = 1 + c[1]->ascent;
    b->x[2] = b->x[1] + c[1]->width;
    b->y[2] = b->y[1] - vy(3, script) - c[2]->descent;
    b->width = b->x[0] + c[0]->width + enclosure;
    b->ascent = max32(c[0]->ascent,
                      max32(vy(4, script) + fh, vy(7, script) + c[2]->ascent + c[2]->descent));
    b->descent = max32(c[0]->descent, max32(b->y[1] + c[1]->descent, b->y[2] + c[2]->descent));
  } else if (n->kind == AXM_LIMIT) {
    int32_t lower = c[1]->width + 8 + c[2]->width + c[3]->width, left = max32(3 * cw, lower);
    b->x[0] = left + gap;
    b->x[1] = 0;
    b->x[2] = c[1]->width + 8;
    b->x[3] = b->x[2] + c[2]->width;
    b->y[1] = b->y[2] = vy(3, script) + max32(c[1]->ascent, c[2]->ascent);
    b->y[3] = b->y[2] - 2;
    b->width = b->x[0] + c[0]->width;
    b->ascent = max32(fh, c[0]->ascent);
    b->descent = max32(c[0]->descent, max32(b->y[1] + c[1]->descent, b->y[2] + c[2]->descent));
    b->ascent = max32(b->ascent, c[3]->ascent - b->y[3]);
    b->descent = max32(b->descent, b->y[3] + c[3]->descent);
  } else if (n->kind == AXM_COMPLEX) {
    int32_t enclosure = grouped_child(l->tree, id, 1) ? cw : 0;
    b->x[1] = c[0]->width + cw + enclosure;
    b->width = b->x[1] + c[1]->width + cw + enclosure;
    b->ascent = max32(c[0]->ascent, c[1]->ascent);
    b->descent = max32(c[0]->descent, c[1]->descent);
  } else if (n->kind == AXM_INDEFINITE_INTEGRAL) {
    b->x[0] = 2 * cw;
    b->x[1] = 3 * cw + c[0]->width + hx(2, script);
    b->width = b->x[1] + c[1]->width;
    b->ascent = max32(vy(9, script), max32(c[0]->ascent, c[1]->ascent));
    b->descent = max32(vy(7, script), max32(c[0]->descent, c[1]->descent));
  } else {
    int is_integral = n->kind == AXM_INTEGRAL;
    int32_t sign_top = max32(vy(9, script), c[0]->ascent),
            sign_bottom = max32(vy(7, script), c[0]->descent);
    int32_t left =
        max32(hx(9, script), max32(c[2]->width, c[1]->width + (is_integral ? 0 : c[3]->width + 4)));
    int32_t enclosure = grouped_child(l->tree, id, 0) ? cw : 0;
    b->x[0] = left + gap + enclosure;
    b->x[2] = (left - c[2]->width) / 2;
    b->y[2] = -sign_top - vy(2, script) - c[2]->descent;
    b->y[1] = sign_bottom + vy(2, script) + c[1]->ascent;
    b->ascent = -b->y[2] + c[2]->ascent;
    b->descent = b->y[1] + c[1]->descent;
    if (is_integral) {
      b->x[1] = (left - c[1]->width) / 2;
      b->x[3] = b->x[0] + c[0]->width + cw;
      b->width = b->x[3] + c[3]->width;
      b->ascent = max32(b->ascent, c[3]->ascent);
      b->descent = max32(b->descent, c[3]->descent);
    } else {
      b->x[3] = 0;
      b->x[1] = c[3]->width + 4;
      b->y[3] = b->y[1] = sign_bottom + vy(2, script) + max32(c[1]->ascent, c[3]->ascent);
      b->descent = b->y[1] + max32(c[1]->descent, c[3]->descent);
      b->width = b->x[0] + c[0]->width + enclosure;
    }
  }
  if (b->width < 0 || b->width > 32767 || b->ascent < 0 || b->ascent > 32767 || b->descent < 0 ||
      b->descent > 32767)
    return AXM_RANGE;
  return AXM_OK;
}
int axm_layout_natural(const struct axm_tree* t, struct axm_box* boxes, size_t count,
                       uint8_t* workspace, size_t bytes) {
  if (!t || !t->nodes || !t->used || t->used > t->capacity || t->capacity == AXM_NONE ||
      t->root >= t->used || !boxes || count < t->used || !workspace || bytes < t->used)
    return AXM_INVALID;
  for (unsigned i = 0; i < t->used; ++i)
    workspace[i] = 0;
  struct layout l = {t, boxes, workspace};
  return measure(&l, t->root, 0, 0);
}
static void bracket(const struct axm_painter* p, int32_t x, int32_t top, int32_t bottom,
                    int32_t side, int type, int right) {
  int32_t sign = right ? -1 : 1, inset = max32(1, side - 2), mid = (top + bottom) / 2;
  if (type == 0) {
    p->line(p->context, x + sign * inset, top, x + sign, top + 2);
    p->line(p->context, x + sign, top + 2, x + sign, bottom - 2);
    p->line(p->context, x + sign, bottom - 2, x + sign * inset, bottom);
  } else if (type == 2) {
    p->line(p->context, x + sign * inset, top, x + sign * 2, top + 2);
    p->line(p->context, x + sign * 2, top + 2, x + sign * 2, mid - 1);
    p->line(p->context, x + sign * 2, mid - 1, x, mid);
    p->line(p->context, x, mid, x + sign * 2, mid + 1);
    p->line(p->context, x + sign * 2, mid + 1, x + sign * 2, bottom - 2);
    p->line(p->context, x + sign * 2, bottom - 2, x + sign * inset, bottom);
  } else {
    p->line(p->context, x + sign, top, x + sign, bottom);
    if (type == 1) {
      p->line(p->context, x + sign, top, x + sign * inset, top);
      p->line(p->context, x + sign, bottom, x + sign * inset, bottom);
    }
  }
}
static int draw(const struct axm_tree* t, const struct axm_box* boxes, uint16_t id, int32_t x,
                int32_t y, const struct axm_painter* p, unsigned depth, unsigned script,
                unsigned* left) {
  if (id >= t->used || depth > 64 || !*left)
    return AXM_INVALID;
  --*left;
  const struct axm_node* n = &t->nodes[id];
  const struct axm_box* b = &boxes[id];
  unsigned count = axm_child_count(n->kind);
  if (count > 4 || b->width < 0 || b->width > 32767 || b->ascent < 0 || b->ascent > 32767 ||
      b->descent < 0 || b->descent > 32767)
    return AXM_INVALID;
  for (unsigned i = 0; i < count; ++i)
    if (n->child[i] >= t->used)
      return AXM_INVALID;
  int32_t cw = cell(script), gap = hx(4, script);
  if (n->kind == AXM_TEXT) {
    size_t length = length32(n->text);
    if (length > 31)
      return AXM_INVALID;
    text(p, x, y, length ? n->text : "_", length ? length : 1, script);
  } else if (n->kind == AXM_SYMBOL || n->kind == AXM_CONSTANT) {
    uint8_t rows[7];
    if (length32(n->text) > 31)
      return AXM_INVALID;
    if (script && !strcmp(n->text, "infinity")) {
      const uint8_t infinity[5] = {0, 10, 21, 10, 0};
      bitmap(p, x, y, infinity, 5, 5);
    } else if (!axm_symbol_bitmap(n->text, rows))
      symbol(p, x, y, rows, script);
    else if (n->kind == AXM_CONSTANT && !strcmp(n->text, "ans"))
      text(p, x, y, "Ans", 3, script);
    else if (n->kind == AXM_CONSTANT && (!strcmp(n->text, "e") || !strcmp(n->text, "i")))
      text(p, x, y, n->text, 1, script);
    else
      return AXM_INVALID;
  } else if (n->kind == AXM_FRACTION)
    p->line(p->context, x, y - vy(2, script), x + b->width - 1, y - vy(2, script));
  else if (n->kind == AXM_ROOT || n->kind == AXM_NTH_ROOT) {
    int32_t xx = x + b->x[0] - hx(8, script), top = y - boxes[n->child[0]].ascent - vy(2, script);
    p->line(p->context, xx, y - vy(2, script), xx + hx(2, script), y);
    p->line(p->context, xx + hx(2, script), y, xx + hx(4, script), y + b->descent);
    p->line(p->context, xx + hx(4, script), y + b->descent, xx + hx(7, script), top);
    p->line(p->context, xx + hx(7, script), top, x + b->width - 1, top);
  } else if (n->kind == AXM_GROUP || n->kind == AXM_ABS || n->kind == AXM_VECTOR ||
             n->kind == AXM_LIST || n->kind == AXM_MATRIX || n->kind == AXM_MATRIX2 ||
             n->kind == AXM_SYSTEM || n->kind == AXM_FUNCTION) {
    int32_t xx = n->kind == AXM_MATRIX2 ? x : x + b->x[0] - cw;
    int type = n->kind == AXM_GROUP || n->kind == AXM_FUNCTION ? 0
               : n->kind == AXM_LIST || n->kind == AXM_SYSTEM  ? 2
               : n->kind == AXM_ABS                            ? 3
                                                               : 1;
    if (n->kind == AXM_FUNCTION)
      text(p, x, y, n->text, length32(n->text), script);
    bracket(p, xx, y - b->ascent, y + b->descent, n->kind == AXM_MATRIX2 ? gap : cw, type, 0);
    if (n->kind != AXM_SYSTEM)
      bracket(p, x + b->width - 1, y - b->ascent, y + b->descent, n->kind == AXM_MATRIX2 ? gap : cw,
              type, 1);
  } else if (n->kind == AXM_ROW && axm_row_product(t, id))
    p->line(p->context, x + b->x[1] - cw / 2, y - 3, x + b->x[1] - cw / 2, y - 3);
  else if (n->kind == AXM_COMMA || n->kind == AXM_EQUATION || n->kind == AXM_COMPLEX) {
    text(p, x + boxes[n->child[0]].width, y,
         n->kind == AXM_COMMA      ? ","
         : n->kind == AXM_EQUATION ? "="
                                   : "+",
         1, script);
    if (n->kind == AXM_COMPLEX)
      text(p, x + b->width - cw, y, "i", 1, script);
  } else if (n->kind == AXM_DERIVATIVE) {
    text(p, x + hx(2, script), y - vy(4, script), "d", 1, script);
    text(p, x + hx(2, script), y + b->y[1], "d", 1, script);
    p->line(p->context, x, y - vy(2, script),
            x + b->x[0] - hx(3, script) - (grouped_child(t, id, 0) ? cw : 0) - 1,
            y - vy(2, script));
    unsigned order_left = t->used;
    int rc = draw(t, boxes, n->child[2], x + hx(2, script) + cw,
                  y - vy(7, script) - boxes[n->child[2]].descent, p, depth + 1, 1, &order_left);
    if (rc)
      return rc;
  } else if (n->kind == AXM_LIMIT) {
    text(p, x, y, "lim", 3, script);
    text(p, x + b->x[2] - 8, y + b->y[2], "->", 2, 1);
  } else if (n->kind == AXM_INTEGRAL || n->kind == AXM_INDEFINITE_INTEGRAL || n->kind == AXM_SUM ||
             n->kind == AXM_PRODUCT) {
    int is_integral = n->kind == AXM_INTEGRAL || n->kind == AXM_INDEFINITE_INTEGRAL;
    int32_t center = x + (n->kind == AXM_INDEFINITE_INTEGRAL
                              ? cw
                              : (b->x[0] - gap - (grouped_child(t, id, 0) ? cw : 0)) / 2);
    int32_t top = y - max32(vy(9, script), boxes[n->child[0]].ascent),
            bottom = y + max32(vy(7, script), boxes[n->child[0]].descent);
    if (is_integral) {
      int32_t hook = hx(3, script);
      p->line(p->context, center + hook, top, center + 1, top);
      p->line(p->context, center + 1, top, center, top + 2);
      p->line(p->context, center, top + 2, center - 1, bottom - 2);
      p->line(p->context, center - 1, bottom - 2, center - 2, bottom);
      p->line(p->context, center - 2, bottom, center - hook, bottom);
      unsigned variable = n->kind == AXM_INTEGRAL ? 3 : 1;
      text(p, x + b->x[variable] - cw, y, "d", 1, script);
    } else {
      int32_t half = hx(4, script);
      text(p, x + b->x[1] - 4, y + b->y[1], "=", 1, 1);
      p->line(p->context, center - half, top, center + half, top);
      if (n->kind == AXM_PRODUCT) {
        p->line(p->context, center - half + 1, top, center - half + 1, bottom);
        p->line(p->context, center + half - 1, top, center + half - 1, bottom);
      } else {
        int32_t mid = (top + bottom) / 2;
        p->line(p->context, center - half, top, center + half - 1, mid);
        p->line(p->context, center + half - 1, mid, center - half, bottom);
        p->line(p->context, center - half, bottom, center + half, bottom);
      }
    }
  }
  for (unsigned i = 0; i < count; ++i) {
    if (n->kind == AXM_LIMIT && i == 3) {
      int direction = direction_value(t, n->child[i]);
      if (!direction)
        continue;
      if (direction == -1 || direction == 1) {
        text(p, x + b->x[i], y + b->y[i], direction < 0 ? "-" : "+", 1, 1);
        continue;
      }
    }
    int64_t xx = (int64_t)x + b->x[i], yy = (int64_t)y + b->y[i];
    if (xx < -1048576 || xx > 1048576 || yy < -1048576 || yy > 1048576)
      return AXM_RANGE;
    if (grouped_child(t, id, i)) {
      const struct axm_box* child_box = &boxes[n->child[i]];
      bracket(p, (int32_t)xx - cw, (int32_t)yy - child_box->ascent,
              (int32_t)yy + child_box->descent, cw, 0, 0);
      bracket(p, (int32_t)xx + child_box->width + cw - 1, (int32_t)yy - child_box->ascent,
              (int32_t)yy + child_box->descent, cw, 0, 1);
    }
    int rc = draw(t, boxes, n->child[i], (int32_t)xx, (int32_t)yy, p, depth + 1,
                  script_child(n->kind, i, script), left);
    if (rc)
      return rc;
  }
  return AXM_OK;
}
int axm_render_natural(const struct axm_tree* t, const struct axm_box* boxes, int32_t x,
                       int32_t baseline, const struct axm_painter* painter) {
  if (!t || !t->nodes || !t->used || t->used > t->capacity || t->root >= t->used || !boxes ||
      !painter || !painter->text || !painter->line || x < -1048576 || x > 1048576 ||
      baseline < -1048576 || baseline > 1048576)
    return AXM_INVALID;
  unsigned left = t->used;
  return draw(t, boxes, t->root, x, baseline, painter, 0, 0, &left);
}
