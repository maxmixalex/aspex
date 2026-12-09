/* SPDX-License-Identifier: MIT */
#include "ax_mathedit.h"
#include <string.h>

/* Internal buffers always carry their actual writable capacity. No Annex K
 * runtime is required by the freestanding SDK. Failure leaves bytes unchanged. */
static int copy_bytes(void* output, size_t capacity, const void* input, size_t bytes) {
  if (bytes > capacity || (bytes && (!output || !input)))
    return AXM_FULL;
  unsigned char* to = output;
  const unsigned char* from = input;
  for (size_t i = 0; i < bytes; ++i)
    to[i] = from[i];
  return AXM_OK;
}
static int node_text(struct axm_node* node, const char* text, size_t length) {
  if (length >= sizeof(node->text))
    return AXM_FULL;
  int rc = copy_bytes(node->text, sizeof(node->text), text, length);
  if (!rc)
    node->text[length] = 0;
  return rc;
}

struct saved {
  struct saved* next;
  uint16_t used, root, selected, selected_node, range_leaf, boundary_node;
  uint8_t cursor, range_begin, range_end, fallback, boundary_after, has_spans;
  int32_t scroll_x, scroll_y;
  size_t source_length;
  /* Node array, then NUL-terminated original source, follow this header. */
};
static size_t saved_span_offset(uint16_t used) {
  return (sizeof(struct saved) + (size_t)used * sizeof(struct axm_node) + 3u) & ~(size_t)3u;
}
static const char* saved_source(const struct saved* s) {
  return (const char*)s + saved_span_offset(s->used) +
         (s->has_spans ? (size_t)s->used * sizeof(uint32_t) : 0);
}
static struct axm_node blank(void) {
  struct axm_node n = {AXM_TEXT, {AXM_NONE, AXM_NONE, AXM_NONE, AXM_NONE}, {0}};
  return n;
}
static void* alloc(struct axme_editor* e, size_t bytes) {
  return e->allocator.allocate(e->allocator.context, bytes);
}
static void release(struct axme_editor* e, void* p) {
  if (p)
    e->allocator.release(e->allocator.context, p);
}
static void clear_history(struct axme_editor* e, void** head) {
  struct saved* s = *head;
  while (s) {
    struct saved* next = s->next;
    release(e, s);
    s = next;
  }
  *head = NULL;
}
static int valid(const struct axme_editor* e) {
  return e && e->allocator.allocate && e->allocator.release && e->tree.nodes && e->tree.used &&
         e->tree.used <= e->tree.capacity && e->tree.capacity <= e->maximum_nodes &&
         e->tree.root < e->tree.used;
}
static int reserve(struct axme_editor* e, unsigned want) {
  if (want <= e->tree.capacity)
    return AXM_OK;
  if (want > e->maximum_nodes)
    return AXM_FULL;
  unsigned cap = e->tree.capacity ? e->tree.capacity : 8;
  while (cap < want)
    cap = cap > e->maximum_nodes / 2 ? e->maximum_nodes : cap * 2;
  struct axm_node* nodes = alloc(e, cap * sizeof(*nodes));
  struct axm_box* boxes = alloc(e, cap * sizeof(*boxes));
  uint8_t* work = alloc(e, cap);
  uint32_t* spans = e->source_spans ? alloc(e, cap * sizeof(*spans)) : NULL;
  if (!nodes || !boxes || !work || (e->source_spans && !spans)) {
    release(e, nodes);
    release(e, boxes);
    release(e, work);
    release(e, spans);
    return AXM_FULL;
  }
  int rc = e->tree.nodes ? copy_bytes(nodes, cap * sizeof(*nodes), e->tree.nodes,
                                      e->tree.used * sizeof(*nodes))
                         : AXM_OK;
  if (spans) {
    for (unsigned i = 0; i < cap; ++i)
      spans[i] = UINT32_MAX;
    if (!rc)
      rc = copy_bytes(spans, cap * sizeof(*spans), e->source_spans, e->tree.used * sizeof(*spans));
  }
  if (rc) {
    release(e, nodes);
    release(e, boxes);
    release(e, work);
    release(e, spans);
    return rc;
  }
  release(e, e->tree.nodes);
  release(e, e->boxes);
  release(e, e->workspace);
  e->tree.nodes = nodes;
  e->boxes = boxes;
  e->workspace = work;
  release(e, e->source_spans);
  e->source_spans = spans;
  e->tree.capacity = (uint16_t)cap;
  return AXM_OK;
}
int axme_init(struct axme_editor* e, const struct axme_allocator* a, uint16_t initial,
              uint16_t max) {
  if (!e || !a || !a->allocate || !a->release || !initial || max < initial || max == AXM_NONE)
    return AXM_INVALID;
  *e = (struct axme_editor){0};
  e->allocator = *a;
  e->maximum_nodes = max;
  e->history_limit = 4;
  e->selected_node = e->range_leaf = e->boundary_node = AXM_NONE;
  int rc = reserve(e, initial);
  if (rc) {
    *e = (struct axme_editor){0};
    return rc;
  }
  return axm_init(&e->tree, e->tree.nodes, e->tree.capacity);
}
void axme_destroy(struct axme_editor* e) {
  if (!e || !e->allocator.release)
    return;
  clear_history(e, &e->undo);
  clear_history(e, &e->redo);
  release(e, e->tree.nodes);
  release(e, e->boxes);
  release(e, e->workspace);
  release(e, e->source);
  release(e, e->source_spans);
  *e = (struct axme_editor){0};
}
static void trim(struct axme_editor* e, void** head) {
  struct saved** p = (struct saved**)head;
  unsigned count = 0;
  while (*p && count < e->history_limit) {
    p = &(*p)->next;
    ++count;
  }
  if (*p) {
    void* rest = *p;
    *p = NULL;
    clear_history(e, &rest);
  }
}
void axme_history_limit(struct axme_editor* e, unsigned steps) {
  if (!valid(e))
    return;
  e->history_limit = (uint8_t)(steps > 32 ? 32 : steps);
  trim(e, &e->undo);
  trim(e, &e->redo);
}
static struct saved* save(struct axme_editor* e) {
  size_t bytes = saved_span_offset(e->tree.used) +
                 (e->source_spans ? (size_t)e->tree.used * sizeof(uint32_t) : 0) +
                 (e->source ? e->source_length + 1 : 0);
  struct saved* s = alloc(e, bytes);
  if (!s)
    return NULL;
  *s = (struct saved){.next = NULL,
                      .used = e->tree.used,
                      .root = e->tree.root,
                      .selected = e->tree.selected,
                      .selected_node = e->selected_node,
                      .range_leaf = e->range_leaf,
                      .boundary_node = e->boundary_node,
                      .cursor = e->tree.cursor,
                      .range_begin = e->range_begin,
                      .range_end = e->range_end,
                      .fallback = e->fallback,
                      .boundary_after = e->boundary_after,
                      .has_spans = e->source_spans != NULL,
                      .scroll_x = e->scroll_x,
                      .scroll_y = e->scroll_y,
                      .source_length = e->source ? e->source_length : SIZE_MAX};
  int rc =
      copy_bytes(s + 1, bytes - sizeof(*s), e->tree.nodes, e->tree.used * sizeof(struct axm_node));
  if (!rc && e->source_spans)
    rc = copy_bytes((char*)s + saved_span_offset(s->used), bytes - saved_span_offset(s->used),
                    e->source_spans, e->tree.used * sizeof(uint32_t));
  if (!rc && e->source)
    rc = copy_bytes((char*)saved_source(s), bytes - (size_t)(saved_source(s) - (char*)s), e->source,
                    e->source_length + 1);
  if (rc) {
    release(e, s);
    return NULL;
  }
  return s;
}
static int restore_tree(struct axme_editor* e, const struct saved* s) {
  if (s->used > e->tree.capacity)
    return AXM_INVALID;
  const struct axm_node* nodes = (const struct axm_node*)(s + 1);
  for (unsigned i = 0; i < s->used; ++i)
    e->tree.nodes[i] = nodes[i];
  e->tree.used = s->used;
  e->tree.root = s->root;
  e->tree.selected = s->selected;
  e->tree.cursor = s->cursor;
  e->selected_node = s->selected_node;
  e->range_leaf = s->range_leaf;
  e->boundary_node = s->boundary_node;
  e->boundary_after = s->boundary_after;
  e->range_begin = s->range_begin;
  e->range_end = s->range_end;
  e->fallback = s->fallback;
  e->scroll_x = s->scroll_x;
  e->scroll_y = s->scroll_y;
  return AXM_OK;
}
static int finish(struct axme_editor* e, struct saved* old, int rc) {
  if (rc) {
    int restored = restore_tree(e, old);
    release(e, old);
    return restored ? restored : rc;
  }
  release(e, e->source);
  e->source = NULL;
  e->source_length = 0;
  release(e, e->source_spans);
  e->source_spans = NULL;
  e->fallback = 0;
  old->next = e->undo;
  e->undo = old;
  trim(e, &e->undo);
  clear_history(e, &e->redo);
  e->selected_node = e->range_leaf = e->boundary_node = AXM_NONE;
  return AXM_OK;
}
static uint16_t new_node(struct axme_editor* e, enum axm_kind kind, int* rc) {
  if (*rc)
    return AXM_NONE;
  *rc = reserve(e, (unsigned)e->tree.used + 1);
  if (*rc)
    return AXM_NONE;
  uint16_t id = e->tree.used++;
  e->tree.nodes[id] = blank();
  e->tree.nodes[id].kind = kind;
  return id;
}
static uint16_t text_tree(struct axme_editor* e, const char* text, size_t length, int* rc) {
  uint16_t id = new_node(e, length > 31 ? AXM_ROW : AXM_TEXT, rc);
  if (*rc)
    return AXM_NONE;
  if (length <= 31) {
    *rc = node_text(&e->tree.nodes[id], text, length);
  } else {
    size_t split = ((length + 30) / 31 / 2) * 31;
    uint16_t left = text_tree(e, text, split, rc),
             right = text_tree(e, text + split, length - split, rc);
    if (!*rc) {
      e->tree.nodes[id].child[0] = left;
      e->tree.nodes[id].child[1] = right;
    }
  }
  return id;
}
static uint16_t first_leaf(const struct axm_tree* t, uint16_t id) {
  for (unsigned depth = 0; depth <= 64 && id < t->used; ++depth) {
    if (t->nodes[id].kind == AXM_TEXT || t->nodes[id].kind == AXM_CONSTANT ||
        t->nodes[id].kind == AXM_SYMBOL)
      return id;
    if (!axm_child_count(t->nodes[id].kind))
      return AXM_NONE;
    id = t->nodes[id].child[0];
  }
  return AXM_NONE;
}
static uint16_t last_leaf(const struct axm_tree* t, uint16_t id) {
  for (unsigned depth = 0; depth <= 64 && id < t->used; ++depth) {
    unsigned count = axm_child_count(t->nodes[id].kind);
    if (t->nodes[id].kind == AXM_TEXT || t->nodes[id].kind == AXM_CONSTANT ||
        t->nodes[id].kind == AXM_SYMBOL)
      return id;
    if (!count || count > 4)
      return AXM_NONE;
    id = t->nodes[id].child[count - 1];
  }
  return AXM_NONE;
}
static uint16_t combine(struct axme_editor* e, enum axm_kind k, uint16_t a, uint16_t b, int* rc) {
  uint16_t id = new_node(e, k, rc);
  if (!*rc) {
    e->tree.nodes[id].child[0] = a;
    e->tree.nodes[id].child[1] = b;
  }
  return id;
}
static void normalize_cells(struct axm_tree* t, uint16_t id) {
  if (t->nodes[id].kind == AXM_COMMA) {
    t->nodes[id].kind = AXM_CELLS;
    normalize_cells(t, t->nodes[id].child[0]);
    normalize_cells(t, t->nodes[id].child[1]);
  }
}
static void normalize_rows(struct axm_tree* t, uint16_t id) {
  if (t->nodes[id].kind == AXM_STACK) {
    normalize_rows(t, t->nodes[id].child[0]);
    normalize_rows(t, t->nodes[id].child[1]);
  } else if (t->nodes[id].kind == AXM_VECTOR) {
    t->nodes[id].kind = AXM_MATRIX_ROW;
    normalize_cells(t, t->nodes[id].child[0]);
  }
}
static uint16_t mark_text_span(struct axme_editor* e, uint16_t id, uint16_t begin) {
  uint16_t end = begin;
  if (e->tree.nodes[id].kind == AXM_TEXT)
    end = (uint16_t)(begin + strlen(e->tree.nodes[id].text));
  else if (e->tree.nodes[id].kind == AXM_ROW) {
    end = mark_text_span(e, e->tree.nodes[id].child[0], begin);
    end = mark_text_span(e, e->tree.nodes[id].child[1], end);
  }
  if (e->source_spans)
    /* Reversed endpoints mark generated chunks; extraction normalizes them. */
    e->source_spans[id] = ((uint32_t)end << 16) | begin;
  return end;
}
static int pure_text(const struct axm_tree*, uint16_t, unsigned);
static uint16_t convert(struct axme_editor*, const struct axd_document*, uint16_t, int*, unsigned);
static uint16_t sequence(struct axme_editor* e, const struct axd_document* d, uint16_t first,
                         unsigned count, enum axm_kind join, int* rc, unsigned depth) {
  if (!count)
    return text_tree(e, "", 0, rc);
  if (count == 1)
    return convert(e, d, first, rc, depth + 1);
  unsigned left_count = count / 2;
  uint16_t second = first;
  for (unsigned i = 0; i < left_count; ++i)
    second = d->nodes[second].next;
  uint16_t a = sequence(e, d, first, left_count, join, rc, depth + 1),
           b = sequence(e, d, second, count - left_count, join, rc, depth + 1);
  return combine(e, join, a, b, rc);
}
static int source_is(const struct axd_document* d, uint16_t id, const char* name) {
  const struct axd_node* n = &d->nodes[id];
  return (size_t)(n->end - n->begin) == strlen(name) &&
         !memcmp(d->source + n->begin, name, strlen(name));
}
static uint16_t convert_inner(struct axme_editor* e, const struct axd_document* d, uint16_t at,
                              int* rc, unsigned depth) {
  if (*rc || depth > 60 || at >= d->used) {
    *rc = AXM_RANGE;
    return AXM_NONE;
  }
  const struct axd_node n = d->nodes[at];
  uint16_t c[5] = {AXD_NONE, AXD_NONE, AXD_NONE, AXD_NONE, AXD_NONE};
  uint16_t it = n.first;
  for (unsigned i = 0; i < 5 && it != AXD_NONE; ++i) {
    c[i] = it;
    it = d->nodes[it].next;
  }
  if (n.kind == AXD_TEXT) {
    size_t length = n.end - n.begin;
    char name[32];
    uint8_t bitmap[7];
    if (length < 32) {
      *rc = copy_bytes(name, sizeof(name) - 1, d->source + n.begin, length);
      if (*rc)
        return AXM_NONE;
      name[length] = 0;
      if (!strcmp(name, "infty") || !strcmp(name, "minfty")) {
        uint16_t infinity = new_node(e, AXM_CONSTANT, rc);
        if (!*rc)
          *rc = node_text(&e->tree.nodes[infinity], "infinity", 8);
        if (!strcmp(name, "minfty")) {
          uint16_t minus = text_tree(e, "-", 1, rc);
          return combine(e, AXM_ROW, minus, infinity, rc);
        }
        return infinity;
      }
      if (strcmp(name, "infinity") && !axm_symbol_bitmap(name, bitmap)) {
        uint16_t id = new_node(e, AXM_SYMBOL, rc);
        if (!*rc)
          *rc = node_text(&e->tree.nodes[id], name, strlen(name));
        return id;
      }
    }
    return text_tree(e, d->source + n.begin, length, rc);
  }
  if (n.kind == AXD_INFIX || n.kind == AXD_PREFIX || n.kind == AXD_POSTFIX) {
    char token = (char)n.token;
    uint16_t a = convert(e, d, c[0], rc, depth + 1), op = text_tree(e, &token, 1, rc);
    if (n.kind == AXD_PREFIX)
      return combine(e, AXM_ROW, op, a, rc);
    if (n.kind == AXD_POSTFIX)
      return combine(e, AXM_ROW, a, op, rc);
    uint16_t b = convert(e, d, c[1], rc, depth + 1);
    return combine(e, AXM_ROW, a, combine(e, AXM_ROW, op, b, rc), rc);
  }
  enum axm_kind kind = AXM_FUNCTION;
  uint16_t mapped[4] = {AXD_NONE, AXD_NONE, AXD_NONE, AXD_NONE};
  unsigned count = 0;
  int defaults = 0;
  switch (n.kind) {
  case AXD_GROUP:
    kind = AXM_GROUP;
    mapped[0] = c[0];
    count = 1;
    break;
  case AXD_FRACTION:
    kind = AXM_FRACTION;
    mapped[0] = c[0];
    mapped[1] = c[1];
    count = 2;
    break;
  case AXD_POWER:
    kind = AXM_POWER;
    mapped[0] = c[0];
    mapped[1] = c[1];
    count = 2;
    break;
  case AXD_ROOT:
    kind = AXM_ROOT;
    mapped[0] = c[n.count == 2];
    count = 1;
    break;
  case AXD_ABS:
    kind = AXM_ABS;
    mapped[0] = c[1];
    count = 1;
    break;
  case AXD_EQUATION:
    kind = AXM_EQUATION;
    mapped[0] = c[0];
    mapped[1] = c[1];
    count = 2;
    break;
  case AXD_INTEGRAL:
    if (n.count == 3) {
      kind = AXM_INDEFINITE_INTEGRAL;
      mapped[0] = c[1];
      mapped[1] = c[2];
      count = 2;
    } else {
      kind = AXM_INTEGRAL;
      mapped[0] = c[1];
      mapped[1] = c[3];
      mapped[2] = c[4];
      mapped[3] = c[2];
      count = 4;
    }
    break;
  case AXD_SUM:
  case AXD_PRODUCT:
    kind = n.kind == AXD_SUM ? AXM_SUM : AXM_PRODUCT;
    mapped[0] = c[1];
    mapped[1] = c[3];
    mapped[2] = c[4];
    mapped[3] = c[2];
    count = 4;
    break;
  case AXD_DERIVATIVE:
    kind = AXM_DERIVATIVE;
    mapped[0] = c[1];
    mapped[1] = c[2];
    mapped[2] = c[3];
    count = 3;
    defaults = 1;
    break;
  case AXD_LIMIT:
    kind = AXM_LIMIT;
    mapped[0] = c[1];
    mapped[1] = c[2];
    mapped[2] = c[3];
    mapped[3] = c[4];
    count = 4;
    defaults = 2;
    break;
  case AXD_SUBSCRIPT: {
    uint16_t a = convert(e, d, c[0], rc, depth + 1),
             b = sequence(e, d, c[1], n.count - 1, AXM_COMMA, rc, depth + 1);
    return combine(e, AXM_SUBSCRIPT, a, b, rc);
  }
  case AXD_MATRIX:
  case AXD_MATRIX_ROW: {
    enum axm_kind join = n.kind == AXD_MATRIX && n.rows > 1 ? AXM_STACK
                         : n.kind == AXD_MATRIX_ROW         ? AXM_CELLS
                                                            : AXM_COMMA;
    uint16_t child = sequence(e, d, n.first, n.count, join, rc, depth + 1);
    uint16_t id = new_node(e,
                           join == AXM_STACK          ? AXM_MATRIX
                           : n.kind == AXD_MATRIX_ROW ? AXM_MATRIX_ROW
                                                      : AXM_VECTOR,
                           rc);
    if (!*rc)
      e->tree.nodes[id].child[0] = child;
    return id;
  }
  case AXD_VECTOR:
  case AXD_LIST:
  case AXD_SYSTEM: {
    uint16_t child = sequence(e, d, c[1], n.count - 1, n.kind == AXD_SYSTEM ? AXM_STACK : AXM_COMMA,
                              rc, depth + 1);
    uint16_t id = new_node(e,
                           n.kind == AXD_VECTOR ? AXM_VECTOR
                           : n.kind == AXD_LIST ? AXM_LIST
                                                : AXM_SYSTEM,
                           rc);
    if (!*rc)
      e->tree.nodes[id].child[0] = child;
    return id;
  }
  case AXD_CALL: {
    if (source_is(d, c[0], "symbol") && n.count == 2) {
      size_t length = d->nodes[c[1]].end - d->nodes[c[1]].begin;
      char name[32];
      uint8_t bitmap[7];
      if (length < 32) {
        *rc = copy_bytes(name, sizeof(name) - 1, d->source + d->nodes[c[1]].begin, length);
        if (*rc)
          return AXM_NONE;
        name[length] = 0;
        if (!axm_symbol_bitmap(name, bitmap)) {
          uint16_t id = new_node(e, AXM_SYMBOL, rc);
          if (!*rc)
            *rc = node_text(&e->tree.nodes[id], name, strlen(name));
          return id;
        }
      }
    }
    if (source_is(d, c[0], "constant") && n.count == 2) {
      const char* name = source_is(d, c[1], "pi")         ? "pi"
                         : source_is(d, c[1], "e")        ? "e"
                         : source_is(d, c[1], "i")        ? "i"
                         : source_is(d, c[1], "infinity") ? "infinity"
                         : source_is(d, c[1], "ans")      ? "ans"
                                                          : NULL;
      if (name) {
        uint16_t id = new_node(e, AXM_CONSTANT, rc);
        if (!*rc)
          *rc = node_text(&e->tree.nodes[id], name, strlen(name));
        return id;
      }
    }
    if (source_is(d, c[0], "root") && n.count == 3) {
      kind = AXM_NTH_ROOT;
      mapped[0] = c[1];
      mapped[1] = c[2];
      count = 2;
      break;
    }
    if (source_is(d, c[0], "eq") && n.count == 3) {
      kind = AXM_EQUATION;
      mapped[0] = c[1];
      mapped[1] = c[2];
      count = 2;
      break;
    }
    if (source_is(d, c[0], "complex") && n.count == 3) {
      kind = AXM_COMPLEX;
      mapped[0] = c[1];
      mapped[1] = c[2];
      count = 2;
      break;
    }
    if (source_is(d, c[0], "matrix") && n.count > 1) {
      uint16_t child = sequence(e, d, c[1], n.count - 1, AXM_STACK, rc, depth + 1),
               id = new_node(e, AXM_MATRIX, rc);
      if (!*rc) {
        e->tree.nodes[id].child[0] = child;
        normalize_rows(&e->tree, child);
      }
      return id;
    }
    size_t name = d->nodes[c[0]].end - d->nodes[c[0]].begin;
    if (name > 31 || n.count == 1)
      return text_tree(e, d->source + n.begin, n.end - n.begin, rc);
    uint16_t child = sequence(e, d, c[1], n.count - 1, AXM_COMMA, rc, depth + 1),
             id = new_node(e, AXM_FUNCTION, rc);
    if (!*rc) {
      e->tree.nodes[id].child[0] = child;
      *rc = node_text(&e->tree.nodes[id], d->source + d->nodes[c[0]].begin, name);
    }
    return id;
  }
  default:
    *rc = AXM_UNSUPPORTED;
    return AXM_NONE;
  }
  uint16_t id = new_node(e, kind, rc);
  for (unsigned i = 0; i < count && !*rc; ++i) {
    uint16_t child = mapped[i] == AXD_NONE ? text_tree(e, defaults == 1 ? "1" : "0", 1, rc)
                                           : convert(e, d, mapped[i], rc, depth + 1);
    if (!*rc)
      e->tree.nodes[id].child[i] = child;
  }
  return id;
}
static uint16_t convert(struct axme_editor* e, const struct axd_document* d, uint16_t at, int* rc,
                        unsigned depth) {
  uint16_t id = convert_inner(e, d, at, rc, depth);
  if (!*rc && e->source_spans) {
    const struct axd_node* n = &d->nodes[at];
    if (n->kind == AXD_TEXT && pure_text(&e->tree, id, 0))
      (void)mark_text_span(e, id, n->begin);
    /* Forward endpoints identify an original semantic source node. */
    e->source_spans[id] = ((uint32_t)n->begin << 16) | n->end;
  }
  return id;
}
int axme_load(struct axme_editor* e, const char* text, size_t length, unsigned flags) {
  if (!valid(e) || !text || length > AXD_LIMIT_SOURCE ||
      (flags & ~(AXD_PARSE_SPACED_PRODUCTS | AXD_PARSE_NATURAL | AXD_PARSE_EIGENMATH)))
    return AXM_INVALID;
  for (size_t i = 0; i < length; ++i)
    if ((unsigned char)text[i] < 32 || (unsigned char)text[i] > 126)
      return AXM_UNSUPPORTED;
  struct saved* old = save(e);
  if (!old)
    return AXM_FULL;
  struct axme_editor next;
  int rc = axme_init(&next, &e->allocator, e->tree.capacity < 32 ? e->tree.capacity : 32,
                     e->maximum_nodes);
  if (rc) {
    release(e, old);
    return rc;
  }
  next.source_spans = alloc(&next, next.tree.capacity * sizeof(uint32_t));
  if (!next.source_spans) {
    axme_destroy(&next);
    release(e, old);
    return AXM_FULL;
  }
  for (unsigned i = 0; i < next.tree.capacity; ++i)
    next.source_spans[i] = UINT32_MAX;
  next.tree.used = 0;
  unsigned parser_capacity = e->maximum_nodes < 32 ? e->maximum_nodes : 32;
  struct axd_node* nodes = NULL;
  struct axd_document doc;
  int parsed = AXD_SYNTAX;
  for (;;) {
    nodes = alloc(e, parser_capacity * sizeof(*nodes));
    if (!nodes) {
      axme_destroy(&next);
      release(e, old);
      return AXM_FULL;
    }
    parsed =
        length ? axd_parse_ex(&doc, text, length, nodes, parser_capacity, flags | AXD_PARSE_NATURAL)
               : AXD_SYNTAX;
    if (parsed != AXD_FULL || parser_capacity == e->maximum_nodes)
      break;
    release(e, nodes);
    nodes = NULL;
    parser_capacity =
        parser_capacity > e->maximum_nodes / 2 ? e->maximum_nodes : parser_capacity * 2;
  }
  if (parsed == AXD_OK)
    next.tree.root = convert(&next, &doc, doc.root, &rc, 0);
  if (rc == AXM_FULL) {
    release(e, nodes);
    axme_destroy(&next);
    release(e, old);
    return rc;
  }
  if (parsed != AXD_OK || rc) {
    next.tree.used = 0;
    rc = 0;
    next.tree.root = text_tree(&next, text, length, &rc);
    if (!rc) {
      (void)mark_text_span(&next, next.tree.root, 0);
      next.source_spans[next.tree.root] = (uint32_t)length;
    }
    next.fallback = length != 0;
  }
  release(e, nodes);
  if (!rc) {
    next.tree.selected = last_leaf(&next.tree, next.tree.root);
    next.tree.cursor = next.tree.nodes[next.tree.selected].kind == AXM_TEXT
                           ? (uint8_t)strlen(next.tree.nodes[next.tree.selected].text)
                           : 1;
    rc = axme_layout(&next);
  }
  char* original = NULL;
  if (!rc) {
    original = alloc(e, length + 1);
    if (!original)
      rc = AXM_FULL;
    else {
      rc = copy_bytes(original, length + 1, text, length);
      original[length] = 0;
    }
  }
  if (rc) {
    release(e, original);
    axme_destroy(&next);
    release(e, old);
    return rc;
  }
  release(e, e->tree.nodes);
  release(e, e->boxes);
  release(e, e->workspace);
  release(e, e->source);
  e->tree = next.tree;
  e->boxes = next.boxes;
  e->workspace = next.workspace;
  release(e, e->source_spans);
  e->source_spans = next.source_spans;
  e->source = original;
  e->source_length = length;
  e->selected_node = e->range_leaf = e->boundary_node = AXM_NONE;
  e->fallback = next.fallback;
  e->boundary_node = next.boundary_node;
  e->boundary_after = next.boundary_after;
  e->scroll_x = e->scroll_y = 0;
  old->next = e->undo;
  e->undo = old;
  trim(e, &e->undo);
  clear_history(e, &e->redo);
  return e->fallback ? AXME_FALLBACK : AXM_OK;
}
static int compact_walk(struct axme_editor* e, struct axm_node* out, uint16_t* map, uint16_t id,
                        uint16_t* used, unsigned depth) {
  if (id >= e->tree.used || depth > 64 || map[id] != AXM_NONE)
    return AXM_INVALID;
  uint16_t dest = (*used)++;
  map[id] = dest;
  out[dest] = e->tree.nodes[id];
  unsigned count = axm_child_count(out[dest].kind);
  if (count > 4)
    return AXM_INVALID;
  for (unsigned i = 0; i < count; ++i) {
    uint16_t child = out[dest].child[i];
    int rc = compact_walk(e, out, map, child, used, depth + 1);
    if (rc)
      return rc;
    out[dest].child[i] = map[child];
  }
  return AXM_OK;
}
static int compact(struct axme_editor* e) {
  struct axm_node* out = alloc(e, e->tree.used * sizeof(*out));
  uint16_t* map = alloc(e, e->tree.used * sizeof(*map));
  if (!out || !map) {
    release(e, out);
    release(e, map);
    return AXM_FULL;
  }
  for (unsigned i = 0; i < e->tree.used; ++i)
    map[i] = AXM_NONE;
  uint16_t used = 0;
  int rc = compact_walk(e, out, map, e->tree.root, &used, 0);
  if (!rc) {
    e->tree.selected = e->tree.selected < e->tree.used ? map[e->tree.selected] : AXM_NONE;
    e->selected_node = e->selected_node < e->tree.used ? map[e->selected_node] : AXM_NONE;
    e->range_leaf = e->range_leaf < e->tree.used ? map[e->range_leaf] : AXM_NONE;
    e->boundary_node = e->boundary_node < e->tree.used ? map[e->boundary_node] : AXM_NONE;
    for (unsigned i = 0; i < used; ++i)
      e->tree.nodes[i] = out[i];
    e->tree.root = 0;
    e->tree.used = used;
    if (e->tree.selected == AXM_NONE) {
      e->tree.selected = first_leaf(&e->tree, 0);
      e->tree.cursor = 0;
    }
  }
  release(e, out);
  release(e, map);
  return rc;
}
static int commit(struct axme_editor* e, struct saved* s, int rc) {
  if (!rc)
    rc = compact(e);
  if (!rc)
    rc = axme_layout(e);
  return finish(e, s, rc);
}
int axme_select_node(struct axme_editor* e, uint16_t node) {
  if (!valid(e) || node >= e->tree.used)
    return AXM_INVALID;
  int rc = axme_layout(e);
  if (rc)
    return rc;
  e->selected_node = node;
  e->range_leaf = e->boundary_node = AXM_NONE;
  uint16_t leaf = first_leaf(&e->tree, node);
  if (leaf != AXM_NONE) {
    e->tree.selected = leaf;
    e->tree.cursor = 0;
  }
  return AXM_OK;
}
int axme_select_range(struct axme_editor* e, uint16_t leaf, size_t begin, size_t end) {
  if (!valid(e) || leaf >= e->tree.used || e->tree.nodes[leaf].kind != AXM_TEXT || begin > end ||
      end > 31 || end > strlen(e->tree.nodes[leaf].text))
    return AXM_INVALID;
  e->selected_node = e->boundary_node = AXM_NONE;
  e->range_leaf = leaf;
  e->range_begin = (uint8_t)begin;
  e->range_end = (uint8_t)end;
  return axm_select(&e->tree, leaf, end);
}
static size_t row_length(const struct axm_tree* t, uint16_t id, unsigned depth) {
  if (id >= t->used || depth > 64)
    return 0;
  if (t->nodes[id].kind == AXM_TEXT)
    return strlen(t->nodes[id].text);
  if (t->nodes[id].kind != AXM_ROW)
    return 0;
  return row_length(t, t->nodes[id].child[0], depth + 1) +
         row_length(t, t->nodes[id].child[1], depth + 1);
}
static void text_cursor(struct axme_editor* e, uint16_t id, size_t offset) {
  for (unsigned depth = 0; depth <= 64 && id < e->tree.used; ++depth) {
    if (e->tree.nodes[id].kind == AXM_TEXT) {
      e->tree.selected = id;
      e->tree.cursor = (uint8_t)offset;
      return;
    }
    uint16_t left = e->tree.nodes[id].child[0], right = e->tree.nodes[id].child[1];
    size_t length = row_length(&e->tree, left, 0);
    if (offset <= length)
      id = left;
    else {
      id = right;
      offset -= length;
    }
  }
}
static int replace_text(struct axme_editor* e, uint16_t target, const char* text, size_t length,
                        size_t cursor) {
  int rc = 0;
  if (length <= 31) {
    e->tree.nodes[target] = blank();
    rc = node_text(&e->tree.nodes[target], text, length);
    if (rc)
      return rc;
  } else {
    uint16_t root = text_tree(e, text, length, &rc);
    if (rc)
      return rc;
    e->tree.nodes[target] = e->tree.nodes[root];
  }
  text_cursor(e, target, cursor);
  return AXM_OK;
}
static uint16_t parent(const struct axm_tree*, uint16_t);
static int pure_text(const struct axm_tree* t, uint16_t id, unsigned depth) {
  if (id >= t->used || depth > 64)
    return 0;
  if (t->nodes[id].kind == AXM_TEXT)
    return 1;
  return t->nodes[id].kind == AXM_ROW && pure_text(t, t->nodes[id].child[0], depth + 1) &&
         pure_text(t, t->nodes[id].child[1], depth + 1);
}
static int copy_text(const struct axm_tree* t, uint16_t id, char* output, size_t capacity,
                     size_t* at, uint16_t target, size_t* target_offset) {
  if (id >= t->used || *at > capacity)
    return AXM_INVALID;
  if (t->nodes[id].kind == AXM_TEXT) {
    if (id == target)
      *target_offset = *at;
    size_t n = strlen(t->nodes[id].text);
    int rc = copy_bytes(output + *at, capacity - *at, t->nodes[id].text, n);
    if (rc)
      return rc;
    *at += n;
    return AXM_OK;
  }
  int rc = copy_text(t, t->nodes[id].child[0], output, capacity, at, target, target_offset);
  return rc ? rc : copy_text(t, t->nodes[id].child[1], output, capacity, at, target, target_offset);
}
static int insert_text_field(struct axme_editor* e, const char* text, size_t length) {
  uint16_t leaf = e->tree.selected, field = leaf;
  if (leaf >= e->tree.used || e->tree.nodes[leaf].kind != AXM_TEXT)
    return AXM_INVALID;
  for (unsigned depth = 0; depth <= 64; ++depth) {
    uint16_t p = parent(&e->tree, field);
    if (p == AXM_NONE || !pure_text(&e->tree, p, 0))
      break;
    field = p;
  }
  size_t n = row_length(&e->tree, field, 0), at = 0, offset = 0;
  char* before = alloc(e, n + 1);
  if (!before)
    return AXM_FULL;
  int rc = copy_text(&e->tree, field, before, n, &at, leaf, &offset);
  if (rc) {
    release(e, before);
    return rc;
  }
  before[n] = 0;
  size_t start = offset + (e->range_leaf == leaf ? e->range_begin : e->tree.cursor),
         end = offset + (e->range_leaf == leaf ? e->range_end : e->tree.cursor);
  if (start > n || end > n || start > end || n - (end - start) > AXD_LIMIT_SOURCE - length) {
    release(e, before);
    return AXM_FULL;
  }
  size_t total = n - (end - start) + length;
  char* joined = alloc(e, total + 1);
  if (!joined) {
    release(e, before);
    return AXM_FULL;
  }
  rc = copy_bytes(joined, total + 1, before, start);
  if (!rc)
    rc = copy_bytes(joined + start, total + 1 - start, text, length);
  if (!rc)
    rc = copy_bytes(joined + start + length, total + 1 - start - length, before + end, n - end + 1);
  release(e, before);
  if (rc) {
    release(e, joined);
    return rc;
  }
  if (field == e->tree.root) {
    e->tree.used = 0;
    e->tree.root = text_tree(e, joined, total, &rc);
    if (!rc)
      text_cursor(e, e->tree.root, start + length);
  } else
    rc = replace_text(e, field, joined, total, start + length);
  release(e, joined);
  return rc;
}
static uint16_t boundary_slot(struct axme_editor* e, int* rc) {
  uint16_t target = e->boundary_node;
  if (target >= e->tree.used) {
    *rc = AXM_INVALID;
    return AXM_NONE;
  }
  uint16_t original = new_node(e, AXM_TEXT, rc);
  if (*rc)
    return AXM_NONE;
  e->tree.nodes[original] = e->tree.nodes[target];
  uint16_t slot = new_node(e, AXM_TEXT, rc);
  if (*rc)
    return AXM_NONE;
  e->tree.nodes[target] = blank();
  e->tree.nodes[target].kind = AXM_ROW;
  e->tree.nodes[target].child[e->boundary_after ? 0 : 1] = original;
  e->tree.nodes[target].child[e->boundary_after ? 1 : 0] = slot;
  e->boundary_node = AXM_NONE;
  e->tree.selected = slot;
  e->tree.cursor = 0;
  return slot;
}
int axme_insert(struct axme_editor* e, const char* text, size_t length) {
  if (!valid(e) || !text || length > AXD_LIMIT_SOURCE)
    return AXM_INVALID;
  for (size_t i = 0; i < length; ++i)
    if ((unsigned char)text[i] < 32 || (unsigned char)text[i] > 126)
      return AXM_UNSUPPORTED;
  if (!length)
    return AXM_OK;
  struct saved* old = save(e);
  if (!old)
    return AXM_FULL;
  if (e->boundary_node != AXM_NONE) {
    int rc = 0;
    uint16_t slot = boundary_slot(e, &rc);
    if (!rc)
      rc = replace_text(e, slot, text, length, length);
    return commit(e, old, rc);
  }
  if (e->selected_node == AXM_NONE && e->tree.selected < e->tree.used &&
      (e->tree.nodes[e->tree.selected].kind == AXM_CONSTANT ||
       e->tree.nodes[e->tree.selected].kind == AXM_SYMBOL))
    e->selected_node = e->tree.selected;
  if (e->selected_node == AXM_NONE)
    return commit(e, old, insert_text_field(e, text, length));
  uint16_t target = e->selected_node != AXM_NONE ? e->selected_node : e->tree.selected;
  int replace = e->selected_node != AXM_NONE;
  if (target >= e->tree.used || (!replace && e->tree.nodes[target].kind != AXM_TEXT))
    return finish(e, old, AXM_INVALID);
  const char* prior = replace ? "" : e->tree.nodes[target].text;
  size_t n = strlen(prior);
  size_t start = replace ? 0 : e->range_leaf == target ? e->range_begin : e->tree.cursor;
  size_t end = replace ? 0 : e->range_leaf == target ? e->range_end : e->tree.cursor;
  if (start > n || end > n || start > end)
    return finish(e, old, AXM_INVALID);
  size_t total = n - (end - start) + length;
  if (total > AXD_LIMIT_SOURCE)
    return finish(e, old, AXM_FULL);
  char* joined = alloc(e, total + 1);
  if (!joined)
    return finish(e, old, AXM_FULL);
  int rc = copy_bytes(joined, total + 1, prior, start);
  if (!rc)
    rc = copy_bytes(joined + start, total + 1 - start, text, length);
  if (!rc)
    rc = copy_bytes(joined + start + length, total + 1 - start - length, prior + end, n - end + 1);
  if (!rc)
    rc = replace_text(e, target, joined, total, start + length);
  release(e, joined);
  return commit(e, old, rc);
}
static uint16_t blank_sequence(struct axme_editor*, unsigned, enum axm_kind, int*);
static int operand_character(char c) {
  return (c >= '0' && c <= '9') || (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || c == '_' ||
         c == ')' || c == ']' || c == '!';
}
static size_t operand_begin(const char* text, size_t end) {
  unsigned parentheses = 0, brackets = 0;
  for (size_t i = end; i > 0;) {
    char c = text[--i];
    if (c == ')') {
      ++parentheses;
      continue;
    }
    if (c == ']') {
      ++brackets;
      continue;
    }
    if (c == '(') {
      if (parentheses) {
        --parentheses;
        continue;
      }
      return i + 1;
    }
    if (c == '[') {
      if (brackets) {
        --brackets;
        continue;
      }
      return i + 1;
    }
    if (parentheses || brackets)
      continue;
    if (c == '+' || c == '-') {
      if (i >= 2 && (text[i - 1] == 'e' || text[i - 1] == 'E') &&
          ((text[i - 2] >= '0' && text[i - 2] <= '9') || text[i - 2] == '.'))
        continue;
      if (i && text[i - 1] == '^')
        continue;
      return i + 1;
    }
    if (c == '*' || c == '/' || c == ',' || c == '=' || c == ' ')
      return i + 1;
  }
  return 0;
}
static int wrap_named(struct axme_editor* e, enum axm_kind kind, const char* function,
                      unsigned arguments, const char* default_exponent, int solve_variables) {
  unsigned count = axm_child_count(kind);
  if (!valid(e) || !count || count > 4)
    return AXM_INVALID;
  struct saved* old = save(e);
  if (!old)
    return AXM_FULL;
  if (solve_variables >= 0) {
    e->selected_node = e->tree.root;
    e->boundary_node = e->range_leaf = AXM_NONE;
  }
  uint16_t target = e->boundary_node != AXM_NONE   ? e->boundary_node
                    : e->selected_node != AXM_NONE ? e->selected_node
                                                   : e->tree.selected;
  if (target >= e->tree.used)
    return finish(e, old, AXM_INVALID);
  char* flat = NULL;
  size_t length = 0, begin = 0, end = 0;
  int explicit_range = 0;
  if (e->boundary_node == AXM_NONE && e->selected_node == AXM_NONE &&
      e->tree.nodes[target].kind == AXM_TEXT) {
    if (e->range_leaf == target && e->range_end > e->range_begin) {
      explicit_range = 1;
      length = strlen(e->tree.nodes[target].text);
      begin = e->range_begin;
      end = e->range_end;
      flat = alloc(e, length + 1);
      if (flat && copy_bytes(flat, length + 1, e->tree.nodes[target].text, length + 1)) {
        release(e, flat);
        return finish(e, old, AXM_INVALID);
      }
    } else {
      uint16_t leaf = target;
      for (unsigned depth = 0; depth < 64; ++depth) {
        uint16_t p = parent(&e->tree, target);
        if (p == AXM_NONE || !pure_text(&e->tree, p, 0))
          break;
        target = p;
      }
      length = row_length(&e->tree, target, 0);
      flat = alloc(e, length + 1);
      if (flat) {
        size_t at = 0, offset = 0;
        int copied = copy_text(&e->tree, target, flat, length, &at, leaf, &offset);
        if (copied) {
          release(e, flat);
          return finish(e, old, copied);
        }
        flat[length] = 0;
        end = offset + e->tree.cursor;
        if (end > length) {
          release(e, flat);
          return finish(e, old, AXM_INVALID);
        }
        begin = operand_begin(flat, end);
      }
    }
    if (!flat)
      return finish(e, old, AXM_FULL);
  }
  int rc = 0;
  uint16_t first = flat ? text_tree(e, flat + begin, end - begin, &rc) : new_node(e, AXM_TEXT, &rc);
  if (rc) {
    release(e, flat);
    return finish(e, old, rc);
  }
  if (!flat)
    e->tree.nodes[first] = e->tree.nodes[target];
  e->tree.nodes[target] = blank();
  e->tree.nodes[target].kind = kind;
  e->tree.nodes[target].child[0] = first;
  for (unsigned i = 1; i < count && !rc; ++i) {
    uint16_t child = new_node(e, AXM_TEXT, &rc);
    if (!rc)
      e->tree.nodes[target].child[i] = child;
  }
  if (!rc && kind == AXM_POWER && default_exponent)
    rc = node_text(&e->tree.nodes[e->tree.nodes[target].child[1]], default_exponent,
                   strlen(default_exponent));
  if (!rc && kind == AXM_DERIVATIVE)
    rc = node_text(&e->tree.nodes[e->tree.nodes[target].child[2]], "1", 1);
  if (!rc && kind == AXM_LIMIT)
    rc = node_text(&e->tree.nodes[e->tree.nodes[target].child[3]], "0", 1);
  uint16_t next_argument = AXM_NONE;
  if (!rc && kind == AXM_FUNCTION) {
    const char* name = function ? function : "f";
    rc = node_text(&e->tree.nodes[target], name, strlen(name));
    if (!rc && arguments > 1) {
      uint16_t tail = blank_sequence(
          e, solve_variables > 0 ? (unsigned)solve_variables : arguments - 1, AXM_COMMA, &rc);
      if (solve_variables > 0) {
        uint16_t vector = new_node(e, AXM_VECTOR, &rc);
        if (!rc)
          e->tree.nodes[vector].child[0] = tail;
        tail = vector;
      }
      uint16_t joined = combine(e, AXM_COMMA, first, tail, &rc);
      if (!rc) {
        e->tree.nodes[target].child[0] = joined;
        next_argument = first_leaf(&e->tree, tail);
      }
    }
  }
  uint16_t wrapped = target;
  if (!rc && flat && (begin || end < length)) {
    wrapped = new_node(e, kind, &rc);
    if (!rc)
      e->tree.nodes[wrapped] = e->tree.nodes[target];
    uint16_t joined = wrapped;
    if (begin) {
      uint16_t prefix = text_tree(e, flat, begin, &rc);
      if (explicit_range && operand_character(flat[begin - 1]))
        prefix = combine(e, AXM_ROW, prefix, text_tree(e, "*", 1, &rc), &rc);
      joined = combine(e, AXM_ROW, prefix, joined, &rc);
    }
    if (end < length) {
      uint16_t suffix = text_tree(e, flat + end, length - end, &rc);
      if (operand_character(flat[end]) || flat[end] == '(')
        suffix = combine(e, AXM_ROW, text_tree(e, "*", 1, &rc), suffix, &rc);
      joined = combine(e, AXM_ROW, joined, suffix, &rc);
    }
    if (!rc)
      e->tree.nodes[target] = e->tree.nodes[joined];
  }
  release(e, flat);
  if (!rc) {
    uint16_t leaf = next_argument != AXM_NONE
                        ? next_argument
                        : first_leaf(&e->tree, e->tree.nodes[wrapped].child[count > 1 ? 1 : 0]);
    if (leaf != AXM_NONE) {
      e->tree.selected = leaf;
      e->tree.cursor =
          e->tree.nodes[leaf].kind == AXM_TEXT ? (uint8_t)strlen(e->tree.nodes[leaf].text) : 1;
    }
  }
  return commit(e, old, rc);
}

int axme_wrap(struct axme_editor* e, enum axm_kind kind) {
  return wrap_named(e, kind, NULL, 1, NULL, -1);
}
int axme_function(struct axme_editor* e, const char* name, unsigned arguments) {
  if (!name || !arguments || arguments > 64)
    return AXM_INVALID;
  size_t length = strlen(name);
  if (!length || length > 31)
    return AXM_INVALID;
  for (size_t i = 0; i < length; ++i)
    if (!((name[i] >= 'a' && name[i] <= 'z') || (name[i] >= 'A' && name[i] <= 'Z') ||
          name[i] == '_' || (i && name[i] >= '0' && name[i] <= '9')))
      return AXM_INVALID;
  return wrap_named(e, AXM_FUNCTION, name, arguments, NULL, -1);
}
static unsigned equation_count(const struct axm_tree* tree, uint16_t id, unsigned depth) {
  if (id >= tree->used || depth > 64)
    return 0;
  if (tree->nodes[id].kind != AXM_STACK)
    return 1;
  unsigned left = equation_count(tree, tree->nodes[id].child[0], depth + 1),
           right = equation_count(tree, tree->nodes[id].child[1], depth + 1);
  return left && right && left + right <= 64 ? left + right : 0;
}
int axme_solve(struct axme_editor* e) {
  if (!valid(e))
    return AXM_INVALID;
  uint16_t id = e->tree.root;
  for (unsigned depth = 0; id < e->tree.used && e->tree.nodes[id].kind == AXM_GROUP; ++depth) {
    if (depth >= 64)
      return AXM_INVALID;
    id = e->tree.nodes[id].child[0];
  }
  if (id >= e->tree.used)
    return AXM_INVALID;
  int variables = 0;
  if (e->tree.nodes[id].kind == AXM_SYSTEM) {
    variables = (int)equation_count(&e->tree, e->tree.nodes[id].child[0], 0);
    if (!variables)
      return AXM_RANGE;
  } else if (e->tree.nodes[id].kind != AXM_EQUATION)
    return AXM_UNSUPPORTED;
  return wrap_named(e, AXM_FUNCTION, "solve", 2, NULL, variables);
}
int axme_power(struct axme_editor* e, const char* exponent) {
  if (!exponent)
    return AXM_INVALID;
  size_t n = strlen(exponent);
  if (!n || n > 31)
    return AXM_INVALID;
  for (size_t i = 0; i < n; ++i)
    if ((unsigned char)exponent[i] < 32 || (unsigned char)exponent[i] > 126)
      return AXM_INVALID;
  int rc = wrap_named(e, AXM_POWER, NULL, 1, exponent, -1);
  if (!rc) {
    uint16_t power = parent(&e->tree, e->tree.selected);
    if (power != AXM_NONE && e->tree.nodes[power].kind == AXM_POWER) {
      e->boundary_node = power;
      e->boundary_after = 1;
    }
  }
  return rc;
}
int axme_constant(struct axme_editor* e, const char* name) {
  if (!valid(e) || !name ||
      (strcmp(name, "pi") && strcmp(name, "e") && strcmp(name, "i") && strcmp(name, "infinity") &&
       strcmp(name, "ans")))
    return AXM_INVALID;
  struct saved* old = save(e);
  if (!old)
    return AXM_FULL;
  if (e->boundary_node != AXM_NONE) {
    int edge_status = 0;
    (void)boundary_slot(e, &edge_status);
    if (edge_status)
      return finish(e, old, edge_status);
  }
  uint16_t target = e->selected_node != AXM_NONE ? e->selected_node : e->tree.selected;
  if (target >= e->tree.used)
    return finish(e, old, AXM_INVALID);
  e->tree.nodes[target] = blank();
  e->tree.nodes[target].kind = AXM_CONSTANT;
  int rc = node_text(&e->tree.nodes[target], name, strlen(name));
  e->tree.selected = target;
  e->tree.cursor = 1;
  return commit(e, old, rc);
}
int axme_symbol(struct axme_editor* e, const char* name) {
  uint8_t bitmap[7];
  if (!valid(e) || !name || strlen(name) > 31 || axm_symbol_bitmap(name, bitmap))
    return AXM_INVALID;
  struct saved* old = save(e);
  if (!old)
    return AXM_FULL;
  if (e->boundary_node != AXM_NONE) {
    int edge_status = 0;
    (void)boundary_slot(e, &edge_status);
    if (edge_status)
      return finish(e, old, edge_status);
  }
  uint16_t target = e->selected_node != AXM_NONE ? e->selected_node : e->tree.selected;
  if (target >= e->tree.used)
    return finish(e, old, AXM_INVALID);
  e->tree.nodes[target] = blank();
  e->tree.nodes[target].kind = AXM_SYMBOL;
  int rc = node_text(&e->tree.nodes[target], name, strlen(name));
  e->tree.selected = target;
  e->tree.cursor = 1;
  return commit(e, old, rc);
}
static int insert_atom(struct axme_editor* e, enum axm_kind kind, const char* name) {
  uint8_t bitmap[7];
  if (!valid(e) || !name || strlen(name) > 31 ||
      (kind == AXM_SYMBOL ? axm_symbol_bitmap(name, bitmap)
                          : (strcmp(name, "pi") && strcmp(name, "e") && strcmp(name, "i") &&
                             strcmp(name, "infinity") && strcmp(name, "ans"))))
    return AXM_INVALID;
  struct saved* old = save(e);
  if (!old)
    return AXM_FULL;
  int rc = 0;
  uint16_t target = e->selected_node != AXM_NONE ? e->selected_node : e->tree.selected;
  if (target >= e->tree.used)
    return finish(e, old, AXM_INVALID);
  char* flat = NULL;
  size_t length = 0, begin = 0, end = 0;
  int edge_after = e->boundary_after;
  if (e->boundary_node == AXM_NONE && e->selected_node == AXM_NONE &&
      e->tree.nodes[target].kind != AXM_TEXT) {
    e->boundary_node = target;
    edge_after = e->boundary_after = e->tree.cursor != 0;
  }
  if (e->boundary_node != AXM_NONE) {
    target = boundary_slot(e, &rc);
    flat = alloc(e, 2);
    if (flat) {
      flat[0] = '*';
      flat[1] = 0;
      length = 1;
      begin = end = edge_after ? 1 : 0;
    } else
      rc = AXM_FULL;
  } else if (e->selected_node == AXM_NONE) {
    uint16_t leaf = target;
    for (unsigned depth = 0; depth < 64; ++depth) {
      uint16_t p = parent(&e->tree, target);
      if (p == AXM_NONE || !pure_text(&e->tree, p, 0))
        break;
      target = p;
    }
    length = row_length(&e->tree, target, 0);
    flat = alloc(e, length + 1);
    if (flat) {
      size_t at = 0, offset = 0;
      rc = copy_text(&e->tree, target, flat, length, &at, leaf, &offset);
      flat[length] = 0;
      begin = offset + (e->range_leaf == leaf ? e->range_begin : e->tree.cursor);
      end = offset + (e->range_leaf == leaf ? e->range_end : e->tree.cursor);
      if (begin > end || end > length)
        rc = AXM_INVALID;
    } else
      rc = AXM_FULL;
  }
  uint16_t atom = target;
  if (!rc) {
    if (flat && (begin || end < length))
      atom = new_node(e, kind, &rc);
    if (!rc) {
      e->tree.nodes[atom] = blank();
      e->tree.nodes[atom].kind = kind;
      rc = node_text(&e->tree.nodes[atom], name, strlen(name));
    }
  }
  uint16_t joined = atom;
  if (!rc && flat && begin) {
    uint16_t prefix = text_tree(e, flat, begin, &rc);
    if (operand_character(flat[begin - 1]))
      prefix = combine(e, AXM_ROW, prefix, text_tree(e, "*", 1, &rc), &rc);
    joined = combine(e, AXM_ROW, prefix, joined, &rc);
  }
  if (!rc && flat && end < length) {
    uint16_t suffix = text_tree(e, flat + end, length - end, &rc);
    if (operand_character(flat[end]) || flat[end] == '(')
      suffix = combine(e, AXM_ROW, text_tree(e, "*", 1, &rc), suffix, &rc);
    joined = combine(e, AXM_ROW, joined, suffix, &rc);
  }
  if (!rc) {
    e->tree.nodes[target] = e->tree.nodes[joined];
    e->tree.selected = atom;
    e->tree.cursor = 1;
  }
  release(e, flat);
  rc = commit(e, old, rc);
  if (!rc) {
    e->boundary_node = e->tree.selected;
    e->boundary_after = 1;
  }
  return rc;
}
int axme_insert_constant(struct axme_editor* e, const char* name) {
  return insert_atom(e, AXM_CONSTANT, name);
}
int axme_insert_symbol(struct axme_editor* e, const char* name) {
  return insert_atom(e, AXM_SYMBOL, name);
}
static uint16_t blank_sequence(struct axme_editor* e, unsigned count, enum axm_kind join, int* rc) {
  if (count == 1)
    return text_tree(e, "", 0, rc);
  uint16_t a = blank_sequence(e, count / 2, join, rc),
           b = blank_sequence(e, count - count / 2, join, rc);
  return combine(e, join, a, b, rc);
}
static uint16_t matrix_rows(struct axme_editor* e, unsigned rows, unsigned cols, int* rc) {
  if (rows == 1) {
    uint16_t cells = blank_sequence(e, cols, AXM_CELLS, rc), id = new_node(e, AXM_MATRIX_ROW, rc);
    if (!*rc)
      e->tree.nodes[id].child[0] = cells;
    return id;
  }
  uint16_t a = matrix_rows(e, rows / 2, cols, rc), b = matrix_rows(e, rows - rows / 2, cols, rc);
  return combine(e, AXM_STACK, a, b, rc);
}
int axme_container(struct axme_editor* e, enum axm_kind kind, unsigned rows, unsigned columns) {
  if (!valid(e) || !rows || !columns || rows > 64 || columns > 64 ||
      (kind != AXM_MATRIX && kind != AXM_VECTOR && kind != AXM_LIST && kind != AXM_SYSTEM) ||
      (kind != AXM_MATRIX && rows != 1))
    return AXM_INVALID;
  struct saved* old = save(e);
  if (!old)
    return AXM_FULL;
  if (e->boundary_node != AXM_NONE) {
    int edge_status = 0;
    (void)boundary_slot(e, &edge_status);
    if (edge_status)
      return finish(e, old, edge_status);
  }
  uint16_t target = e->selected_node != AXM_NONE ? e->selected_node : e->tree.selected;
  int rc = 0;
  uint16_t child =
      kind == AXM_MATRIX
          ? matrix_rows(e, rows, columns, &rc)
          : blank_sequence(e, columns, kind == AXM_SYSTEM ? AXM_STACK : AXM_COMMA, &rc);
  if (!rc) {
    e->tree.nodes[target] = blank();
    e->tree.nodes[target].kind = kind;
    e->tree.nodes[target].child[0] = child;
    e->tree.selected = first_leaf(&e->tree, child);
    e->tree.cursor = 0;
  }
  return commit(e, old, rc);
}
static uint16_t parent(const struct axm_tree* t, uint16_t child) {
  for (uint16_t id = 0; id < t->used; ++id) {
    unsigned count = axm_child_count(t->nodes[id].kind);
    if (count > 4)
      return AXM_NONE;
    for (unsigned i = 0; i < count; ++i)
      if (t->nodes[id].child[i] == child)
        return id;
  }
  return AXM_NONE;
}
static int erase(struct axme_editor* e, int forward) {
  if (!valid(e))
    return AXM_INVALID;
  struct saved* old = save(e);
  if (!old)
    return AXM_FULL;
  if (e->boundary_node != AXM_NONE) {
    if ((e->boundary_after && !forward) || (!e->boundary_after && forward))
      e->selected_node = e->boundary_node;
    else {
      e->boundary_node = AXM_NONE;
      release(e, old);
      return AXM_OK;
    }
    e->boundary_node = AXM_NONE;
  }
  if (e->selected_node != AXM_NONE) {
    uint16_t id = e->selected_node;
    e->tree.nodes[id] = blank();
    e->tree.selected = id;
    e->tree.cursor = 0;
    return commit(e, old, 0);
  }
  uint16_t id = e->tree.selected;
  if (id < e->tree.used &&
      (e->tree.nodes[id].kind == AXM_CONSTANT || e->tree.nodes[id].kind == AXM_SYMBOL)) {
    e->tree.nodes[id] = blank();
    e->tree.cursor = 0;
    return commit(e, old, 0);
  }
  if (id >= e->tree.used || e->tree.nodes[id].kind != AXM_TEXT)
    return finish(e, old, AXM_INVALID);
  size_t length = strlen(e->tree.nodes[id].text), begin = e->tree.cursor, end = begin;
  if (e->range_leaf == id) {
    begin = e->range_begin;
    end = e->range_end;
  }
  if (begin == end) {
    if (!forward && begin)
      --begin;
    else if (forward && end < length)
      ++end;
    else {
      if (!length) {
        uint16_t p = parent(&e->tree, id);
        release(e, old);
        if (p != AXM_NONE)
          return axme_select_node(e, p);
        return AXM_OK;
      }
      int rc = axme_layout(e);
      if (!rc)
        rc = axm_move(&e->tree, e->boxes, forward ? AXM_RIGHT : AXM_LEFT);
      if (rc)
        return finish(e, old, rc);
      if (e->tree.selected == id) {
        release(e, old);
        return AXM_OK;
      }
      id = e->tree.selected;
      length = strlen(e->tree.nodes[id].text);
      begin = forward ? 0 : length ? length - 1 : 0;
      end = forward ? (length ? 1 : 0) : length;
    }
  }
  if (end > length || begin > end || length >= sizeof(e->tree.nodes[id].text))
    return finish(e, old, AXM_INVALID);
  for (size_t i = 0; i <= length - end; ++i)
    e->tree.nodes[id].text[begin + i] = e->tree.nodes[id].text[end + i];
  e->tree.cursor = (uint8_t)begin;
  return commit(e, old, 0);
}
int axme_backspace(struct axme_editor* e) {
  return erase(e, 0);
}
int axme_delete(struct axme_editor* e) {
  return erase(e, 1);
}
int axme_layout(struct axme_editor* e) {
  if (!valid(e))
    return AXM_INVALID;
  return axm_layout_natural(&e->tree, e->boxes, e->tree.capacity, e->workspace, e->tree.capacity);
}
int axme_render(struct axme_editor* e, int32_t x, int32_t baseline,
                const struct axm_painter* painter) {
  int rc = axme_layout(e);
  return rc ? rc : axm_render_natural(&e->tree, e->boxes, x, baseline, painter);
}
static int structural(enum axm_kind kind) {
  return kind != AXM_TEXT && kind != AXM_ROW && kind != AXM_COMMA && kind != AXM_CELLS &&
         kind != AXM_STACK && kind != AXM_MATRIX_ROW;
}
static size_t field_length(const struct axm_tree* t, uint16_t id) {
  return t->nodes[id].kind == AXM_TEXT ? strlen(t->nodes[id].text) : 1;
}
static uint16_t enclosing_edge(const struct axm_tree* t, uint16_t start, uint16_t leaf, int after) {
  uint16_t at = parent(t, start);
  for (unsigned depth = 0; at != AXM_NONE && depth < 64; ++depth) {
    if (structural(t->nodes[at].kind) && (after ? last_leaf(t, at) : first_leaf(t, at)) == leaf)
      return at;
    at = parent(t, at);
  }
  return AXM_NONE;
}
int axme_move(struct axme_editor* e, enum axm_direction direction) {
  if (!valid(e) || (unsigned)direction > AXM_DOWN)
    return AXM_INVALID;
  int rc = axme_layout(e);
  if (rc)
    return rc;
  e->selected_node = e->range_leaf = AXM_NONE;
  if (e->boundary_node != AXM_NONE) {
    uint16_t edge = e->boundary_node;
    int after = e->boundary_after;
    uint16_t leaf = after ? last_leaf(&e->tree, edge) : first_leaf(&e->tree, edge);
    if (leaf == AXM_NONE)
      return AXM_INVALID;
    e->tree.selected = leaf;
    e->tree.cursor = after ? (uint8_t)field_length(&e->tree, leaf) : 0;
    if ((after && direction == AXM_LEFT) || (!after && direction == AXM_RIGHT)) {
      e->boundary_node = AXM_NONE;
      return AXM_OK;
    }
    if (direction == AXM_LEFT || direction == AXM_RIGHT) {
      uint16_t outer = enclosing_edge(&e->tree, edge, leaf, after);
      if (outer != AXM_NONE) {
        e->boundary_node = outer;
        return AXM_OK;
      }
      rc = axm_move(&e->tree, e->boxes, direction);
      if (!rc && e->tree.selected != leaf)
        e->boundary_node = AXM_NONE;
      return rc;
    }
    e->boundary_node = AXM_NONE;
  }
  uint16_t leaf = e->tree.selected;
  if (leaf >= e->tree.used)
    return AXM_INVALID;
  size_t length = field_length(&e->tree, leaf);
  if (length && ((direction == AXM_RIGHT && e->tree.cursor == length) ||
                 (direction == AXM_LEFT && !e->tree.cursor))) {
    int after = direction == AXM_RIGHT;
    uint16_t edge = enclosing_edge(&e->tree, leaf, leaf, after);
    if (edge == AXM_NONE && structural(e->tree.nodes[leaf].kind)) {
      uint16_t p = parent(&e->tree, leaf);
      if (p == AXM_NONE || e->tree.nodes[p].kind == AXM_ROW)
        edge = leaf;
    }
    if (edge != AXM_NONE) {
      e->boundary_node = edge;
      e->boundary_after = (uint8_t)after;
      return AXM_OK;
    }
  }
  return axm_move(&e->tree, e->boxes, direction);
}
int axme_cursor_position(struct axme_editor* e, int32_t* x, int32_t* baseline) {
  if (!valid(e) || !x || !baseline)
    return AXM_INVALID;
  int rc = axme_layout(e);
  if (rc)
    return rc;
  uint16_t id = e->boundary_node != AXM_NONE ? e->boundary_node : e->tree.selected;
  rc = axm_position(&e->tree, e->boxes, id, x, baseline);
  if (rc)
    return rc;
  if (e->boundary_node != AXM_NONE) {
    if (e->boundary_after)
      *x += e->boxes[id].width;
  } else {
    size_t length = field_length(&e->tree, id);
    *x += length ? e->boxes[id].width * (int32_t)e->tree.cursor / (int32_t)length : 0;
  }
  return AXM_OK;
}

static int history(struct axme_editor* e, void** from, void** to) {
  if (!valid(e) || !*from)
    return AXM_INVALID;
  struct saved* next = *from;
  struct saved* now = save(e);
  if (!now)
    return AXM_FULL;
  int rc = reserve(e, next->used);
  char* source = NULL;
  if (!rc && next->source_length != SIZE_MAX) {
    source = alloc(e, next->source_length + 1);
    if (!source)
      rc = AXM_FULL;
    else
      rc = copy_bytes(source, next->source_length + 1, saved_source(next), next->source_length + 1);
  }
  uint32_t* spans = NULL;
  if (!rc && next->has_spans) {
    spans = alloc(e, e->tree.capacity * sizeof(*spans));
    if (!spans)
      rc = AXM_FULL;
    else {
      for (unsigned i = 0; i < e->tree.capacity; ++i)
        spans[i] = UINT32_MAX;
      rc = copy_bytes(spans, e->tree.capacity * sizeof(*spans),
                      (const char*)next + saved_span_offset(next->used),
                      next->used * sizeof(*spans));
    }
  }
  if (rc) {
    release(e, now);
    release(e, source);
    release(e, spans);
    return rc;
  }
  rc = restore_tree(e, next);
  if (rc) {
    release(e, now);
    release(e, source);
    release(e, spans);
    return rc;
  }
  release(e, e->source_spans);
  e->source_spans = spans;
  release(e, e->source);
  e->source = source;
  e->source_length = source ? next->source_length : 0;
  *from = next->next;
  now->next = *to;
  *to = now;
  release(e, next);
  trim(e, to);
  return axme_layout(e);
}
int axme_undo(struct axme_editor* e) {
  return e ? history(e, &e->undo, &e->redo) : AXM_INVALID;
}
int axme_redo(struct axme_editor* e) {
  return e ? history(e, &e->redo, &e->undo) : AXM_INVALID;
}
int axme_scroll(struct axme_editor* e, int32_t width, int32_t height) {
  if (!valid(e) || width < 8 || height < 8)
    return AXM_INVALID;
  int rc = axme_layout(e);
  if (rc)
    return rc;
  uint16_t id = e->selected_node != AXM_NONE ? e->selected_node : e->tree.selected;
  int32_t x, y;
  rc = axm_position(&e->tree, e->boxes, id, &x, &y);
  if (rc)
    return rc;
  int32_t top = y - e->boxes[id].ascent, bottom = y + e->boxes[id].descent;
  if (e->boundary_node != AXM_NONE) {
    rc = axme_cursor_position(e, &x, &y);
    if (rc)
      return rc;
    top = y - 7;
    bottom = y + 1;
  } else if (e->selected_node == AXM_NONE) {
    size_t length = field_length(&e->tree, id);
    x += length ? e->boxes[id].width * (int32_t)e->tree.cursor / (int32_t)length : 0;
  }
  if (x < e->scroll_x + 2)
    e->scroll_x = x - 2;
  if (x > e->scroll_x + width - 4)
    e->scroll_x = x - width + 4;
  if (top < e->scroll_y + 2)
    e->scroll_y = top - 2;
  if (bottom > e->scroll_y + height - 2)
    e->scroll_y = bottom - height + 2;
  return AXM_OK;
}
int axme_source_span(const struct axme_editor* e, uint16_t id, size_t* begin, size_t* end) {
  if (!valid(e) || id >= e->tree.used || !begin || !end)
    return AXM_INVALID;
  if (!e->source || !e->source_spans || e->source_spans[id] == UINT32_MAX)
    return AXM_UNSUPPORTED;
  size_t a = e->source_spans[id] >> 16, b = e->source_spans[id] & 65535u;
  if (a > b) {
    size_t swap = a;
    a = b;
    b = swap;
  }
  if (b > e->source_length)
    return AXM_INVALID;
  *begin = a;
  *end = b;
  return AXM_OK;
}
int axme_extract(const struct axme_editor* e, uint16_t id, char* output, size_t capacity) {
  if (!valid(e) || id >= e->tree.used || !output || !capacity)
    return AXM_INVALID;
  size_t begin, end;
  int rc = axme_source_span(e, id, &begin, &end);
  if (!rc) {
    if (end - begin >= capacity)
      return AXM_FULL;
    const char* from = e->source + begin;
    size_t n = end - begin;
    if ((uintptr_t)output > (uintptr_t)from && (uintptr_t)output - (uintptr_t)from < n) {
      for (size_t i = n; i; --i)
        output[i - 1] = from[i - 1];
    } else {
      rc = copy_bytes(output, capacity, from, n);
      if (rc)
        return rc;
    }
    output[end - begin] = 0;
    return AXM_OK;
  }
  struct axm_tree selected = e->tree;
  selected.root = id;
  size_t bytes;
  rc = axm_serialize_ex(&selected, AXM_NEUTRAL, NULL, 0, &bytes);
  if (rc)
    return rc;
  if (bytes > capacity)
    return AXM_FULL;
  return axm_serialize_ex(&selected, AXM_NEUTRAL, output, capacity, NULL);
}
static int semantic_source(const struct axme_editor* e, uint16_t id) {
  if (id >= e->tree.used)
    return 0;
  uint32_t span = e->source_spans[id];
  return span != UINT32_MAX && (span >> 16) <= (span & 65535u);
}
struct navigation {
  uint16_t current, previous, target;
  enum axd_move direction;
  int after;
};
static int semantic_children(const struct axme_editor* e, uint16_t at, struct navigation* nav,
                             unsigned depth) {
  if (at >= e->tree.used || depth > 64)
    return 0;
  if (semantic_source(e, at)) {
    if (nav->direction == AXD_FIRST_CHILD || (nav->direction == AXD_NEXT && nav->after)) {
      nav->target = at;
      return 1;
    }
    if (at == nav->current) {
      if (nav->direction == AXD_PREVIOUS) {
        nav->target = nav->previous;
        return 1;
      }
      nav->after = 1;
    }
    nav->previous = at;
    return 0;
  }
  unsigned count = axm_child_count(e->tree.nodes[at].kind);
  for (unsigned i = 0; i < count && i < 4; ++i)
    if (semantic_children(e, e->tree.nodes[at].child[i], nav, depth + 1))
      return 1;
  return 0;
}
uint16_t axme_navigate(const struct axme_editor* e, uint16_t id, enum axd_move move) {
  if (!valid(e) || id >= e->tree.used)
    return AXM_NONE;
  uint16_t p = parent(&e->tree, id);
  if (e->source && e->source_spans) {
    for (unsigned depth = 0; p != AXM_NONE && !semantic_source(e, p) && depth < 64; ++depth)
      p = parent(&e->tree, p);
    if (move == AXD_PARENT)
      return p == AXM_NONE ? id : p;
    uint16_t from = move == AXD_FIRST_CHILD ? id : p;
    if (from == AXM_NONE)
      return id;
    struct navigation nav = {id, AXM_NONE, AXM_NONE, move, 0};
    unsigned count = axm_child_count(e->tree.nodes[from].kind);
    for (unsigned i = 0; i < count && i < 4; ++i)
      if (semantic_children(e, e->tree.nodes[from].child[i], &nav, 0))
        break;
    return nav.target == AXM_NONE ? id : nav.target;
  }
  if (move == AXD_PARENT)
    return p == AXM_NONE ? id : p;
  unsigned count = axm_child_count(e->tree.nodes[id].kind);
  if (move == AXD_FIRST_CHILD)
    return count && count <= 4 ? e->tree.nodes[id].child[0] : id;
  if (p == AXM_NONE)
    return id;
  count = axm_child_count(e->tree.nodes[p].kind);
  if (count > 4)
    return AXM_NONE;
  for (unsigned i = 0; i < count; ++i)
    if (e->tree.nodes[p].child[i] == id) {
      if (move == AXD_PREVIOUS && i)
        return e->tree.nodes[p].child[i - 1];
      if (move == AXD_NEXT && i + 1 < count)
        return e->tree.nodes[p].child[i + 1];
      break;
    }
  return id;
}
int axme_export(const struct axme_editor* e, enum axme_dialect dialect, char* output,
                size_t capacity, size_t* needed) {
  if (needed)
    *needed = 0;
  if (!valid(e) || (unsigned)dialect > AXME_ASPEX_EIGENMATH)
    return AXM_INVALID;
  if (dialect == AXME_SOURCE && e->source) {
    if (needed)
      *needed = e->source_length + 1;
    if (!output)
      return AXM_OK;
    if (capacity <= e->source_length)
      return AXM_FULL;
    return copy_bytes(output, capacity, e->source, e->source_length + 1);
  }
  enum axm_dialect mode = dialect == AXME_EIGENMATH         ? AXM_EIGENMATH
                          : dialect == AXME_ASPEX_EIGENMATH ? AXM_ASPEX_EIGENMATH
                                                            : AXM_NEUTRAL;
  size_t bytes;
  int rc = axm_serialize_ex(&e->tree, mode, NULL, 0, &bytes);
  if (rc)
    return rc;
  if (needed)
    *needed = bytes;
  if (!output)
    return AXM_OK;
  if (capacity < bytes)
    return AXM_FULL;
  return axm_serialize_ex(&e->tree, mode, output, capacity, NULL);
}

/* Versioned logical tree codec. Two printable tag bytes per node; no pointers,
 * padding, font boxes, host endian words, or engine objects cross this boundary. */
static const char codec64[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";
struct checkpoint_writer {
  char* text;
  size_t used, capacity;
  uint16_t selected, node, range, boundary;
};
static int checkpoint_tree(const struct axme_editor* e, uint16_t id, unsigned depth, unsigned* left,
                           uint16_t* ordinal, struct checkpoint_writer* w) {
  if (id >= e->tree.used || depth > 64 || !*left)
    return AXM_INVALID;
  --*left;
  if (id == e->tree.selected)
    w->selected = *ordinal;
  if (id == e->selected_node)
    w->node = *ordinal;
  if (id == e->range_leaf)
    w->range = *ordinal;
  if (id == e->boundary_node)
    w->boundary = *ordinal;
  ++*ordinal;
  const struct axm_node* n = &e->tree.nodes[id];
  unsigned count = axm_child_count(n->kind);
  if (count > 4 || (unsigned)n->kind >= 64)
    return AXM_INVALID;
  size_t length = 0;
  while (length < 32 && n->text[length])
    ++length;
  if (length > 31)
    return AXM_INVALID;
  if (n->kind != AXM_TEXT && n->kind != AXM_CONSTANT && n->kind != AXM_FUNCTION &&
      n->kind != AXM_SYMBOL)
    length = 0;
  for (size_t i = 0; i < length; ++i)
    if ((unsigned char)n->text[i] < 32 || (unsigned char)n->text[i] > 126)
      return AXM_INVALID;
  if (w->text) {
    if (w->used > w->capacity || length + 2 > w->capacity - w->used)
      return AXM_FULL;
    w->text[w->used] = codec64[n->kind];
    w->text[w->used + 1] = codec64[length];
    int rc = copy_bytes(w->text + w->used + 2, w->capacity - w->used - 2, n->text, length);
    if (rc)
      return rc;
  }
  w->used += length + 2;
  for (unsigned i = 0; i < count; ++i) {
    int rc = checkpoint_tree(e, n->child[i], depth + 1, left, ordinal, w);
    if (rc)
      return rc;
  }
  return AXM_OK;
}
static size_t decimal(char* out, unsigned n) {
  char reversed[10];
  size_t used = 0;
  do {
    reversed[used++] = (char)('0' + n % 10);
    n /= 10;
  } while (n);
  for (size_t i = 0; i < used; ++i)
    out[i] = reversed[used - i - 1];
  return used;
}
int axme_checkpoint_export(const struct axme_editor* e, char* output, size_t capacity,
                           size_t* needed) {
  if (needed)
    *needed = 0;
  if (!valid(e))
    return AXM_INVALID;
  struct checkpoint_writer w = {NULL, 0, 0, AXM_NONE, AXM_NONE, AXM_NONE, AXM_NONE};
  unsigned left = e->tree.used;
  uint16_t ordinal = 0;
  int rc = checkpoint_tree(e, e->tree.root, 0, &left, &ordinal, &w);
  if (rc || left)
    return rc ? rc : AXM_INVALID;
  char header[80] = "AXME2:";
  size_t h = 6;
  unsigned values[9] = {w.selected,   e->tree.cursor, w.node,     w.range,          e->range_begin,
                        e->range_end, e->fallback,    w.boundary, e->boundary_after};
  for (unsigned i = 0; i < 9; ++i) {
    h += decimal(header + h, values[i]);
    header[h++] = i == 8 ? ';' : ',';
  }
  size_t bytes = h + w.used + 1;
  if (needed)
    *needed = bytes;
  if (!output)
    return AXM_OK;
  if (capacity < bytes)
    return AXM_FULL;
  rc = copy_bytes(output, capacity, header, h);
  if (rc)
    return rc;
  w.text = output;
  w.capacity = capacity - 1;
  w.used = h;
  left = e->tree.used;
  ordinal = 0;
  rc = checkpoint_tree(e, e->tree.root, 0, &left, &ordinal, &w);
  if (rc)
    return rc;
  output[w.used] = 0;
  return AXM_OK;
}
static int codec_value(char c) {
  for (unsigned i = 0; i < 64; ++i)
    if (codec64[i] == c)
      return (int)i;
  return -1;
}
static uint16_t checkpoint_read(struct axme_editor* e, const char* text, size_t length, size_t* at,
                                unsigned depth, int* rc) {
  if (*rc)
    return AXM_NONE;
  if (depth > 64 || length - *at < 2) {
    *rc = AXM_INVALID;
    return AXM_NONE;
  }
  int kind = codec_value(text[(*at)++]), bytes = codec_value(text[(*at)++]);
  if (kind < 0 || bytes < 0 || bytes > 31 || axm_child_count((enum axm_kind)kind) > 4 ||
      (size_t)bytes > length - *at) {
    *rc = AXM_INVALID;
    return AXM_NONE;
  }
  if (kind != AXM_TEXT && kind != AXM_CONSTANT && kind != AXM_FUNCTION && kind != AXM_SYMBOL &&
      bytes) {
    *rc = AXM_INVALID;
    return AXM_NONE;
  }
  for (int i = 0; i < bytes; ++i)
    if ((unsigned char)text[*at + (size_t)i] < 32 || (unsigned char)text[*at + (size_t)i] > 126) {
      *rc = AXM_INVALID;
      return AXM_NONE;
    }
  uint16_t id = new_node(e, (enum axm_kind)kind, rc);
  if (*rc)
    return AXM_NONE;
  *rc = node_text(&e->tree.nodes[id], text + *at, (size_t)bytes);
  *at += (size_t)bytes;
  unsigned count = axm_child_count((enum axm_kind)kind);
  for (unsigned i = 0; i < count && !*rc; ++i) {
    uint16_t child = checkpoint_read(e, text, length, at, depth + 1, rc);
    if (!*rc)
      e->tree.nodes[id].child[i] = child;
  }
  return id;
}
int axme_checkpoint_import(struct axme_editor* e, const char* text, size_t length) {
  if (!valid(e) || !text || length < 8 || (memcmp(text, "AXME1:", 6) && memcmp(text, "AXME2:", 6)))
    return AXM_INVALID;
  unsigned field_count = text[4] == '2' ? 9 : 7;
  unsigned fields[9] = {0};
  if (field_count == 7)
    fields[7] = AXM_NONE;
  size_t at = 6;
  for (unsigned i = 0; i < field_count; ++i) {
    unsigned digits = 0;
    while (at < length && text[at] >= '0' && text[at] <= '9') {
      if (++digits > 5)
        return AXM_INVALID;
      fields[i] = fields[i] * 10 + (unsigned)(text[at++] - '0');
    }
    if (!digits || at >= length || text[at++] != (i + 1 == field_count ? ';' : ',') ||
        fields[i] > AXM_NONE)
      return AXM_INVALID;
  }
  struct axme_editor next;
  int rc = axme_init(&next, &e->allocator, 8 < e->maximum_nodes ? 8 : e->maximum_nodes,
                     e->maximum_nodes);
  if (rc)
    return rc;
  next.tree.used = 0;
  next.tree.root = checkpoint_read(&next, text, length, &at, 0, &rc);
  if (!rc && (at != length || fields[0] >= next.tree.used || fields[1] > 31 ||
              (fields[2] >= next.tree.used && fields[2] != AXM_NONE) ||
              (fields[3] >= next.tree.used && fields[3] != AXM_NONE) || fields[4] > fields[5] ||
              fields[5] > 31 || fields[6] > 1 ||
              (fields[7] >= next.tree.used && fields[7] != AXM_NONE) || fields[8] > 1))
    rc = AXM_INVALID;
  if (!rc) {
    next.tree.selected = (uint16_t)fields[0];
    next.tree.cursor = (uint8_t)fields[1];
    next.selected_node = (uint16_t)fields[2];
    next.range_leaf = (uint16_t)fields[3];
    next.range_begin = (uint8_t)fields[4];
    next.range_end = (uint8_t)fields[5];
    next.fallback = (uint8_t)fields[6];
    next.boundary_node = (uint16_t)fields[7];
    next.boundary_after = (uint8_t)fields[8];
    if ((next.tree.nodes[next.tree.selected].kind != AXM_TEXT &&
         next.tree.nodes[next.tree.selected].kind != AXM_CONSTANT &&
         next.tree.nodes[next.tree.selected].kind != AXM_SYMBOL) ||
        next.tree.cursor > (next.tree.nodes[next.tree.selected].kind == AXM_TEXT
                                ? strlen(next.tree.nodes[next.tree.selected].text)
                                : 1))
      rc = AXM_INVALID;
    if (next.selected_node != AXM_NONE && next.selected_node >= next.tree.used)
      rc = AXM_INVALID;
    if (next.range_leaf != AXM_NONE &&
        (next.range_leaf >= next.tree.used || next.tree.nodes[next.range_leaf].kind != AXM_TEXT ||
         next.range_end > strlen(next.tree.nodes[next.range_leaf].text)))
      rc = AXM_INVALID;
  }
  if (!rc)
    rc = axme_layout(&next);
  struct saved* old = NULL;
  if (!rc) {
    old = save(e);
    if (!old)
      rc = AXM_FULL;
  }
  if (rc) {
    axme_destroy(&next);
    return rc;
  }
  release(e, e->tree.nodes);
  release(e, e->boxes);
  release(e, e->workspace);
  release(e, e->source);
  e->tree = next.tree;
  e->boxes = next.boxes;
  e->workspace = next.workspace;
  release(e, e->source_spans);
  e->source_spans = next.source_spans;
  e->source = NULL;
  e->source_length = 0;
  e->selected_node = next.selected_node;
  e->range_leaf = next.range_leaf;
  e->range_begin = next.range_begin;
  e->range_end = next.range_end;
  e->fallback = next.fallback;
  e->boundary_node = next.boundary_node;
  e->boundary_after = next.boundary_after;
  e->scroll_x = e->scroll_y = 0;
  old->next = e->undo;
  e->undo = old;
  trim(e, &e->undo);
  clear_history(e, &e->redo);
  return AXM_OK;
}
