/* SPDX-License-Identifier: MIT */
#include "ax_mathui.h"
#include <string.h>
static unsigned children(enum axm_kind k) {
  switch (k) {
  case AXM_TEXT:
    return 0;
  case AXM_ROOT:
    return 1;
  case AXM_ROW:
  case AXM_FRACTION:
  case AXM_POWER:
    return 2;
  case AXM_MATRIX2:
  case AXM_INTEGRAL:
  case AXM_SUM:
    return 4;
  default:
    return 5;
  }
}
static int tree_ok(const struct axm_tree* t) {
  return t && t->nodes && t->capacity > 0 && t->capacity <= 1024 && t->used > 0 &&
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
  if (!t || !nodes || !capacity || capacity > 1024)
    return AXM_INVALID;
  *t = (struct axm_tree){nodes, capacity, 1, 0, 0, 0};
  nodes[0] = blank();
  return 0;
}
int axm_select(struct axm_tree* t, uint16_t id, size_t cursor) {
  if (!tree_ok(t) || id >= t->used || t->nodes[id].kind != AXM_TEXT ||
      cursor > text_len(t->nodes[id].text) || cursor > 31)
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
  unsigned n = children(k);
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
static int measure(struct layout* l, uint16_t id, unsigned depth) {
  if (id >= l->tree->used || depth > 64 || l->state[id] == 1)
    return AXM_INVALID;
  if (l->state[id] == 2)
    return AXM_INVALID;
  const struct axm_node* n = &l->tree->nodes[id];
  unsigned count = children(n->kind);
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
  if (n->kind == AXM_TEXT) {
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
  } else if (n->kind == AXM_ROW) {
    if (!c[0] || !c[1])
      return AXM_INVALID;
    b->width = c[0]->width + c[1]->width;
    b->ascent = maximum(c[0]->ascent, c[1]->ascent);
    b->descent = maximum(c[0]->descent, c[1]->descent);
    b->x[1] = c[0]->width;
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
  } else if (n->kind == AXM_POWER) {
    if (!c[0] || !c[1])
      return AXM_INVALID;
    int32_t lift = maximum(3, c[0]->ascent / 2 + c[1]->descent);
    b->width = c[0]->width + c[1]->width + 1;
    b->ascent = maximum(c[0]->ascent, lift + c[1]->ascent);
    b->descent = maximum(c[0]->descent, c[1]->descent - lift);
    b->x[1] = c[0]->width + 1;
    b->y[1] = -lift;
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
  unsigned count = children(n->kind);
  if (count > 4)
    return AXM_INVALID;
  if (b->width < 0 || b->width > 32767 || b->ascent < 0 || b->ascent > 32767 || b->descent < 0 ||
      b->descent > 32767)
    return AXM_RANGE;
  for (unsigned i = 0; i < count; ++i)
    if (b->x[i] < -32767 || b->x[i] > 32767 || b->y[i] < -32767 || b->y[i] > 32767)
      return AXM_RANGE;
  if (n->kind == AXM_TEXT) {
    size_t len = text_len(n->text);
    if (len > 31)
      return AXM_INVALID;
    p->text(p->context, x, y, len ? n->text : "_", len ? len : 1);
  } else if (n->kind == AXM_FRACTION)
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
  } else if (n->kind == AXM_INTEGRAL || n->kind == AXM_SUM) {
    int32_t center = x + (b->x[0] - 4) / 2;
    if (n->kind == AXM_INTEGRAL) {
      p->line(p->context, center + 2, y - 8, center, y - 8);
      p->line(p->context, center, y - 8, center, y + 6);
      p->line(p->context, center, y + 6, center - 2, y + 6);
      p->text(p->context, x + b->x[3] - 6, y, "d", 1);
    } else {
      p->line(p->context, center + 4, y - 7, center - 4, y - 7);
      p->line(p->context, center - 4, y - 7, center + 2, y - 1);
      p->line(p->context, center + 2, y - 1, center - 4, y + 5);
      p->line(p->context, center - 4, y + 5, center + 4, y + 5);
    }
  }
  for (unsigned i = 0; i < count; ++i) {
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
struct writer {
  char* text;
  size_t used, capacity;
};
static int append(struct writer* w, const char* s) {
  size_t n = strlen(s);
  if (n >= w->capacity - w->used)
    return AXM_FULL;
  /* The checked remainder includes n bytes and the terminator. Input is a
   * validated leaf or an internal literal; output never aliases the tree. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(w->text + w->used, s, n + 1);
  w->used += n;
  return 0;
}
static int serial(const struct axm_tree* t, uint16_t id, struct writer* w, unsigned depth,
                  unsigned* remaining) {
  if (id >= t->used || depth > 64 || !*remaining)
    return AXM_INVALID;
  --*remaining;
  const struct axm_node* n = &t->nodes[id];
  unsigned count = children(n->kind);
  if (count > 4)
    return AXM_INVALID;
  if (n->kind == AXM_TEXT) {
    size_t len = text_len(n->text);
    return len == 0 || len > 31 ? AXM_INVALID : append(w, n->text);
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
    rc = serial(t, n->child[i], w, depth + 1, remaining);                                          \
    if (rc)                                                                                        \
      return rc;                                                                                   \
  } while (0)
  if (n->kind == AXM_ROW) {
    CHILD(0);
    CHILD(1);
  } else if (n->kind == AXM_ROOT) {
    PUT("sqrt(");
    CHILD(0);
    PUT(")");
  } else if (n->kind == AXM_FRACTION || n->kind == AXM_POWER) {
    PUT("((");
    CHILD(0);
    PUT(n->kind == AXM_FRACTION ? ")/(" : ")^(");
    CHILD(1);
    PUT("))");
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
  } else {
    PUT(n->kind == AXM_INTEGRAL ? "defint(" : "sum(");
    CHILD(0);
    PUT(",");
    CHILD(3);
    PUT(",");
    CHILD(1);
    PUT(",");
    CHILD(2);
    PUT(")");
  }
  return 0;
#undef PUT
#undef CHILD
}
int axm_serialize(const struct axm_tree* t, char* output, size_t capacity) {
  if (!tree_ok(t) || !output || !capacity)
    return AXM_INVALID;
  output[0] = 0;
  struct writer w = {output, 0, capacity};
  unsigned remaining = t->used;
  int rc = serial(t, t->root, &w, 0, &remaining);
  if (rc)
    output[0] = 0;
  return rc;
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
  unsigned count = children(n->kind);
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
      t->nodes[t->selected].kind != AXM_TEXT)
    return AXM_INVALID;
  size_t length = text_len(t->nodes[t->selected].text);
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
  length = text_len(t->nodes[target].text);
  size_t cursor = direction == AXM_LEFT ? length : direction == AXM_RIGHT ? 0 : t->cursor;
  if (cursor > length)
    cursor = length;
  return axm_select(t, target, cursor);
}
