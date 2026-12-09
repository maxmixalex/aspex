/* SPDX-License-Identifier: MIT */
#include "ax_mathdoc.h"
#include <limits.h>
#include <string.h>

struct parser {
  struct axd_document* d;
  uint16_t at;
  unsigned depth;
  int status;
  unsigned flags;
};
static void spaces(struct parser* p) {
  while (p->at < p->d->length && p->d->source[p->at] == ' ')
    ++p->at;
}
static int peek(struct parser* p) {
  spaces(p);
  return p->at < p->d->length ? (unsigned char)p->d->source[p->at] : 0;
}
static uint16_t node(struct parser* p, enum axd_kind kind, uint16_t begin, uint16_t end) {
  if (p->status || p->d->used >= p->d->capacity) {
    if (!p->status)
      p->status = AXD_FULL;
    return AXD_NONE;
  }
  uint16_t id = p->d->used++;
  p->d->nodes[id] = (struct axd_node){kind, AXD_NONE, AXD_NONE, AXD_NONE, begin, end, 0, 0, 0, 0};
  return id;
}
static void child(struct parser* p, uint16_t parent, uint16_t id) {
  if (p->status || parent == AXD_NONE || id == AXD_NONE)
    return;
  struct axd_node* a = &p->d->nodes[parent];
  if (a->first == AXD_NONE)
    a->first = id;
  else {
    uint16_t tail = a->first;
    while (p->d->nodes[tail].next != AXD_NONE)
      tail = p->d->nodes[tail].next;
    p->d->nodes[tail].next = id;
  }
  p->d->nodes[id].parent = parent;
  ++a->count;
}
static int enter(struct parser* p) {
  if (++p->depth > ((p->flags & AXD_PARSE_NATURAL) ? 4u * AXD_LIMIT_DEPTH : AXD_MAX_DEPTH)) {
    p->status = AXD_DEPTH;
    return 0;
  }
  return !p->status;
}
static int name_char(int c) {
  return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || c == '_';
}
static int digit(int c) {
  return c >= '0' && c <= '9';
}
static int text_is(const struct axd_document* d, uint16_t id, const char* text) {
  const struct axd_node* n = &d->nodes[id];
  return n->kind == AXD_TEXT && strlen(text) == (size_t)(n->end - n->begin) &&
         !memcmp(d->source + n->begin, text, n->end - n->begin);
}
static uint16_t expression(struct parser*);
static uint16_t power(struct parser*);

static uint16_t factor(struct parser* p) {
  if (!enter(p))
    return AXD_NONE;
  int c = peek(p);
  uint16_t begin = p->at, id = AXD_NONE;
  if (c == '(') {
    ++p->at;
    id = node(p, AXD_GROUP, begin, begin);
    child(p, id, expression(p));
    while (!p->status && peek(p) == ',') {
      ++p->at;
      child(p, id, expression(p));
    }
    if (!p->status && peek(p) != ')')
      p->status = AXD_SYNTAX;
    if (!p->status) {
      ++p->at;
      struct axd_node* n = &p->d->nodes[id];
      n->end = p->at;
      if (n->count > 1) {
        n->kind = AXD_MATRIX;
        n->rows = 1;
        n->columns = n->count;
        if (n->count > ((p->flags & AXD_PARSE_NATURAL) ? AXD_LIMIT_MATRIX : AXD_MAX_MATRIX))
          p->status = AXD_UNSUPPORTED;
        uint16_t cell = n->first;
        if (p->d->nodes[cell].kind == AXD_MATRIX) {
          n->rows = n->count;
          n->columns = p->d->nodes[cell].columns;
          while (cell != AXD_NONE && !p->status) {
            struct axd_node* row = &p->d->nodes[cell];
            if (row->kind != AXD_MATRIX || row->rows != 1 || row->columns != n->columns)
              p->status = AXD_UNSUPPORTED;
            else
              row->kind = AXD_MATRIX_ROW;
            cell = row->next;
          }
        } else {
          while (cell != AXD_NONE && !p->status) {
            if (p->d->nodes[cell].kind == AXD_MATRIX)
              p->status = AXD_UNSUPPORTED;
            cell = p->d->nodes[cell].next;
          }
        }
      }
    }
  } else if (name_char(c)) {
    ++p->at;
    while (p->at < p->d->length && (name_char(p->d->source[p->at]) || digit(p->d->source[p->at])))
      ++p->at;
    uint16_t name_end = p->at;
    id = node(p, AXD_TEXT, begin, name_end);
    if (!p->status && peek(p) == '(' &&
        (!(p->flags & AXD_PARSE_SPACED_PRODUCTS) || p->at == name_end)) {
      uint16_t name = id;
      ++p->at;
      id = node(p, AXD_CALL, begin, p->at);
      child(p, id, name);
      if (peek(p) != ')') {
        child(p, id, expression(p));
        while (!p->status && peek(p) == ',') {
          ++p->at;
          child(p, id, expression(p));
        }
      }
      if (!p->status && peek(p) != ')')
        p->status = AXD_SYNTAX;
      if (!p->status) {
        ++p->at;
        struct axd_node* n = &p->d->nodes[id];
        n->end = p->at;
        if (text_is(p->d, name, "sqrt") && n->count == 2)
          n->kind = AXD_ROOT;
        if ((text_is(p->d, name, "integral") && n->count == 3) ||
            (text_is(p->d, name, "defint") && n->count == 5))
          n->kind = AXD_INTEGRAL;
        if (text_is(p->d, name, "sum") && n->count == 5)
          n->kind = AXD_SUM;
        if (text_is(p->d, name, "product") && n->count == 5)
          n->kind = AXD_PRODUCT;
        if ((p->flags & AXD_PARSE_EIGENMATH) && (n->kind == AXD_SUM || n->kind == AXD_PRODUCT)) {
          uint16_t index = p->d->nodes[name].next;
          uint16_t lower = p->d->nodes[index].next;
          uint16_t upper = p->d->nodes[lower].next;
          uint16_t body = p->d->nodes[upper].next;
          p->d->nodes[name].next = body;
          p->d->nodes[body].next = index;
          p->d->nodes[upper].next = AXD_NONE;
        }
        if (text_is(p->d, name, "abs") && n->count == 2)
          n->kind = AXD_ABS;
        if ((text_is(p->d, name, "d") || text_is(p->d, name, "derivative")) &&
            (n->count == 3 || n->count == 4))
          n->kind = AXD_DERIVATIVE;
        if (text_is(p->d, name, "limit") && (n->count == 4 || n->count == 5))
          n->kind = AXD_LIMIT;
        if (p->flags & AXD_PARSE_NATURAL) {
          if (text_is(p->d, name, "vector") && n->count > 1)
            n->kind = AXD_VECTOR;
          if (text_is(p->d, name, "list") && n->count > 1)
            n->kind = AXD_LIST;
          if (text_is(p->d, name, "system") && n->count > 1)
            n->kind = AXD_SYSTEM;
        }
      }
    }
  } else if (c == '"' && (p->flags & AXD_PARSE_NATURAL)) {
    ++p->at;
    while (p->at < p->d->length && p->d->source[p->at] != '"') {
      unsigned char byte = (unsigned char)p->d->source[p->at];
      if (byte < 32 || byte > 126) {
        p->status = AXD_UNSUPPORTED;
        break;
      }
      ++p->at;
    }
    if (!p->status && p->at == p->d->length)
      p->status = AXD_SYNTAX;
    if (!p->status) {
      ++p->at;
      id = node(p, AXD_TEXT, begin, p->at);
    }
  } else if (digit(c) || c == '.') {
    int has_digit = 0;
    while (p->at < p->d->length && digit(p->d->source[p->at])) {
      ++p->at;
      has_digit = 1;
    }
    if (p->at < p->d->length && p->d->source[p->at] == '.') {
      ++p->at;
      while (p->at < p->d->length && digit(p->d->source[p->at])) {
        ++p->at;
        has_digit = 1;
      }
    }
    if (!has_digit)
      p->status = AXD_SYNTAX;
    if (p->at < p->d->length && (p->d->source[p->at] == 'e' || p->d->source[p->at] == 'E')) {
      ++p->at;
      if (p->at < p->d->length && (p->d->source[p->at] == '+' || p->d->source[p->at] == '-'))
        ++p->at;
      unsigned start = p->at;
      while (p->at < p->d->length && digit(p->d->source[p->at]))
        ++p->at;
      if (p->at == start)
        p->status = AXD_SYNTAX;
    }
    id = node(p, AXD_TEXT, begin, p->at);
  } else
    p->status = AXD_SYNTAX;
  if (!p->status && peek(p) == '[') {
    ++p->at;
    uint16_t base = id;
    id = node(p, AXD_SUBSCRIPT, begin, p->at);
    child(p, id, base);
    child(p, id, expression(p));
    while (!p->status && peek(p) == ',') {
      ++p->at;
      child(p, id, expression(p));
    }
    if (!p->status && peek(p) != ']')
      p->status = AXD_SYNTAX;
    if (!p->status)
      p->d->nodes[id].end = ++p->at;
  }
  while (!p->status && peek(p) == '!') {
    uint16_t base = id;
    id = node(p, AXD_POSTFIX, begin, ++p->at);
    child(p, id, base);
    if (!p->status)
      p->d->nodes[id].token = '!';
  }
  --p->depth;
  return id;
}
static uint16_t ungroup(const struct axd_document* d, uint16_t id) {
  while (d->nodes[id].kind == AXD_GROUP)
    id = d->nodes[id].first;
  return id;
}
static uint16_t power(struct parser* p) {
  if (!enter(p))
    return AXD_NONE;
  uint16_t left = factor(p);
  if (!p->status && peek(p) == '^') {
    ++p->at;
    uint16_t saved_used = p->d->used, right;
    int sign = peek(p);
    if ((p->flags & AXD_PARSE_NATURAL) && (sign == '+' || sign == '-')) {
      uint16_t begin = p->at++;
      uint16_t body = power(p);
      right = body;
      if (!p->status) {
        right = node(p, AXD_PREFIX, begin, p->d->nodes[body].end);
        child(p, right, body);
        if (!p->status)
          p->d->nodes[right].token = (uint16_t)sign;
      }
    } else
      right = power(p);
    if (!p->status) {
      uint16_t begin = p->d->nodes[left].begin, end = p->d->nodes[right].end;
      uint16_t exponent = ungroup(p->d, right);
      const struct axd_node* e = &p->d->nodes[exponent];
      int half = e->kind == AXD_FRACTION && text_is(p->d, e->first, "1") &&
                 text_is(p->d, p->d->nodes[e->first].next, "2");
      if (half)
        p->d->used = saved_used;
      uint16_t parent = node(p, half ? AXD_ROOT : AXD_POWER, begin, end);
      child(p, parent, left);
      if (!half)
        child(p, parent, right);
      left = parent;
    }
  }
  --p->depth;
  return left;
}
static uint16_t term(struct parser* p) {
  uint16_t left = power(p);
  while (!p->status) {
    int token = peek(p);
    int implicit = (p->flags & AXD_PARSE_SPACED_PRODUCTS) && p->at > p->d->nodes[left].end &&
                   (name_char(token) || digit(token) || token == '.' || token == '(');
    if (token != '*' && token != '/' && !implicit)
      break;
    if (implicit)
      token = '*';
    else
      ++p->at;
    uint16_t right = power(p);
    if (!p->status) {
      uint16_t parent = node(p, token == '/' ? AXD_FRACTION : AXD_INFIX, p->d->nodes[left].begin,
                             p->d->nodes[right].end);
      child(p, parent, left);
      child(p, parent, right);
      if (!p->status)
        p->d->nodes[parent].token = (uint16_t)token;
      left = parent;
    }
  }
  return left;
}
static uint16_t sum_expression(struct parser* p) {
  if (!enter(p))
    return AXD_NONE;
  int token = peek(p);
  uint16_t begin = p->at;
  if (token == '+' || token == '-')
    ++p->at;
  uint16_t left = term(p);
  if (!p->status && (token == '+' || token == '-')) {
    uint16_t parent = node(p, AXD_PREFIX, begin, p->d->nodes[left].end);
    child(p, parent, left);
    if (!p->status)
      p->d->nodes[parent].token = (uint16_t)token;
    left = parent;
  }
  while (!p->status && (peek(p) == '+' || peek(p) == '-')) {
    token = peek(p);
    ++p->at;
    uint16_t right = term(p);
    if (!p->status) {
      uint16_t parent = node(p, AXD_INFIX, p->d->nodes[left].begin, p->d->nodes[right].end);
      child(p, parent, left);
      child(p, parent, right);
      if (!p->status)
        p->d->nodes[parent].token = (uint16_t)token;
      left = parent;
    }
  }
  --p->depth;
  return left;
}
static uint16_t expression(struct parser* p) {
  uint16_t left = sum_expression(p);
  if (!p->status && (p->flags & AXD_PARSE_NATURAL) && peek(p) == '=') {
    ++p->at;
    uint16_t right = sum_expression(p);
    if (!p->status) {
      uint16_t eq = node(p, AXD_EQUATION, p->d->nodes[left].begin, p->d->nodes[right].end);
      child(p, eq, left);
      child(p, eq, right);
      if (!p->status)
        p->d->nodes[eq].token = '=';
      left = eq;
    }
  }
  return left;
}
int axd_parse(struct axd_document* d, const char* source, size_t length, struct axd_node* nodes,
              size_t capacity) {
  return axd_parse_ex(d, source, length, nodes, capacity, 0);
}
int axd_parse_ex(struct axd_document* d, const char* source, size_t length, struct axd_node* nodes,
                 size_t capacity, unsigned flags) {
  if (!d)
    return AXD_INVALID;
  *d = (struct axd_document){0};
  d->root = AXD_NONE;
  if (!source || !nodes || !length ||
      length > ((flags & AXD_PARSE_NATURAL) ? AXD_LIMIT_SOURCE : AXD_MAX_SOURCE) || !capacity ||
      capacity > AXD_LIMIT_NODES ||
      (flags & ~(AXD_PARSE_SPACED_PRODUCTS | AXD_PARSE_NATURAL | AXD_PARSE_EIGENMATH)))
    return AXD_INVALID;
  for (size_t i = 0; i < length; ++i)
    if ((unsigned char)source[i] < 32 || (unsigned char)source[i] > 126 ||
        (source[i] == '"' && !(flags & AXD_PARSE_NATURAL)))
      return AXD_UNSUPPORTED;
  *d = (struct axd_document){source, nodes, (uint16_t)length, (uint16_t)capacity, 0, AXD_NONE};
  struct parser p = {d, 0, 0, AXD_OK, flags};
  uint16_t root = expression(&p);
  if (!p.status && peek(&p))
    p.status = AXD_SYNTAX;
  if (p.status) {
    d->root = AXD_NONE;
    d->used = 0;
    return p.status;
  }
  d->root = root;
  return AXD_OK;
}

static int basic(const struct axd_document* d) {
  return d && d->source && d->nodes && d->length && d->length <= AXD_LIMIT_SOURCE && d->capacity &&
         d->capacity <= AXD_LIMIT_NODES && d->used && d->used <= d->capacity && d->root < d->used;
}
static int validate_node(const struct axd_document* d, uint16_t id, uint16_t parent, unsigned depth,
                         uint8_t* seen) {
  if (id >= d->used || seen[id] || depth > AXD_LIMIT_DEPTH)
    return AXD_INVALID;
  seen[id] = 1;
  const struct axd_node* n = &d->nodes[id];
  if (n->parent != parent || n->begin >= n->end || n->end > d->length || n->kind > AXD_SYSTEM)
    return AXD_INVALID;
  unsigned count = 0;
  for (uint16_t c = n->first; c != AXD_NONE; c = d->nodes[c].next) {
    if (c >= d->used || ++count > d->used || validate_node(d, c, id, depth + 1u, seen) != AXD_OK)
      return AXD_INVALID;
  }
  if (count != n->count)
    return AXD_INVALID;
  if ((n->kind == AXD_TEXT && count) ||
      ((n->kind == AXD_PREFIX || n->kind == AXD_POSTFIX || n->kind == AXD_GROUP) && count != 1) ||
      ((n->kind == AXD_INFIX || n->kind == AXD_FRACTION || n->kind == AXD_POWER ||
        n->kind == AXD_EQUATION) &&
       count != 2) ||
      (n->kind == AXD_ROOT && count != 1 && count != 2) || (n->kind == AXD_CALL && !count) ||
      (n->kind == AXD_SUBSCRIPT && count < 2) ||
      (n->kind == AXD_INTEGRAL && count != 3 && count != 5) ||
      ((n->kind == AXD_SUM || n->kind == AXD_PRODUCT) && count != 5) ||
      (n->kind == AXD_ABS && count != 2) ||
      (n->kind == AXD_DERIVATIVE && count != 3 && count != 4) ||
      (n->kind == AXD_LIMIT && count != 4 && count != 5) ||
      ((n->kind == AXD_VECTOR || n->kind == AXD_LIST || n->kind == AXD_SYSTEM) && count < 2))
    return AXD_INVALID;
  if (n->kind == AXD_MATRIX || n->kind == AXD_MATRIX_ROW) {
    if (!n->rows || n->rows > AXD_LIMIT_MATRIX || n->columns < 2 || n->columns > AXD_LIMIT_MATRIX ||
        count != (n->rows > 1 ? n->rows : n->columns))
      return AXD_INVALID;
    for (uint16_t c = n->first; c != AXD_NONE; c = d->nodes[c].next) {
      if (n->rows > 1) {
        if (d->nodes[c].kind != AXD_MATRIX_ROW || d->nodes[c].columns != n->columns)
          return AXD_INVALID;
      } else if (d->nodes[c].kind == AXD_MATRIX || d->nodes[c].kind == AXD_MATRIX_ROW)
        return AXD_UNSUPPORTED;
    }
  }
  return AXD_OK;
}
int axd_validate(const struct axd_document* d, uint8_t* workspace, size_t bytes) {
  if (!basic(d) || !workspace || bytes < d->used || d->nodes[d->root].next != AXD_NONE)
    return AXD_INVALID;
  // Length is checked against workspace bytes above; Annex K is absent in newlib.
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(workspace, 0, d->used);
  int status = validate_node(d, d->root, AXD_NONE, 0, workspace);
  if (status)
    return status;
  for (uint16_t i = 0; i < d->used; ++i)
    if (!workspace[i])
      return AXD_INVALID;
  return AXD_OK;
}
int axd_extract(const struct axd_document* d, uint16_t id, char* output, size_t capacity) {
  if (!basic(d) || id >= d->used || !output)
    return AXD_INVALID;
  const struct axd_node* n = &d->nodes[id];
  if (n->begin >= n->end || n->end > d->length)
    return AXD_INVALID;
  size_t length = n->end - n->begin;
  if (capacity <= length)
    return AXD_FULL;
  // Validated source span and output capacity above; overlap is supported.
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memmove(output, d->source + n->begin, length);
  output[length] = 0;
  return AXD_OK;
}
uint16_t axd_navigate(const struct axd_document* d, uint16_t id, enum axd_move move) {
  if (!basic(d) || id >= d->used)
    return AXD_NONE;
  const struct axd_node* n = &d->nodes[id];
  uint16_t result = AXD_NONE;
  if (move == AXD_PARENT)
    result = n->parent;
  else if (move == AXD_FIRST_CHILD)
    result = n->first;
  else if (move == AXD_NEXT)
    result = n->next;
  else if (move == AXD_PREVIOUS && n->parent < d->used) {
    uint16_t previous = AXD_NONE, current = d->nodes[n->parent].first;
    for (unsigned steps = 0; current < d->used && steps < d->used; ++steps) {
      if (current == id) {
        result = previous;
        break;
      }
      previous = current;
      current = d->nodes[current].next;
    }
  }
  return result < d->used ? result : id;
}

static int32_t max32(int32_t a, int32_t b) {
  return a > b ? a : b;
}
static int extent(const struct axd_box* b) {
  return b->width >= 0 && b->width <= AXD_MAX_EXTENT && b->ascent >= 0 &&
         b->ascent <= AXD_MAX_EXTENT && b->descent >= 0 && b->descent <= AXD_MAX_EXTENT &&
         b->x >= -AXD_MAX_EXTENT && b->x <= AXD_MAX_EXTENT && b->y >= -AXD_MAX_EXTENT &&
         b->y <= AXD_MAX_EXTENT;
}
// axd_layout validates every reachable node's exact arity, indices and ownership
// before entering this private recursive pass. Nodes are immutable through it;
// therefore the first/second child pointers below exist for their matching kind.
// NOLINTBEGIN(clang-analyzer-core.NullDereference)
static void inline_child(struct axd_box* b, struct axd_box* c, int32_t gap) {
  c->x = b->width + gap;
  c->y = 0;
  b->width = c->x + c->width;
  b->ascent = max32(b->ascent, c->ascent);
  b->descent = max32(b->descent, c->descent);
}
static void measure_matrix(const struct axd_document* d, struct axd_box* box, uint16_t id) {
  const struct axd_node* n = &d->nodes[id];
  struct axd_box* b = &box[id];
  uint16_t first = n->first;
  int32_t columns[AXD_LIMIT_MATRIX] = {0}, height = 0;
  for (uint16_t row = first; row != AXD_NONE; row = d->nodes[row].next) {
    unsigned column = 0;
    for (uint16_t cell = d->nodes[row].first; cell != AXD_NONE; cell = d->nodes[cell].next)
      columns[column] = max32(columns[column], box[cell].width), ++column;
    height += box[row].ascent + box[row].descent + 4;
  }
  height -= 4;
  b->width = 8 + (n->columns - 1) * 6;
  for (unsigned c = 0; c < n->columns; ++c)
    b->width += columns[c];
  b->ascent = (height + 1) / 2;
  b->descent = height - b->ascent;
  int32_t y = -b->ascent;
  for (uint16_t row = first; row != AXD_NONE; row = d->nodes[row].next) {
    box[row].x = 4;
    box[row].y = y + box[row].ascent;
    box[row].width = b->width - 8;
    y += box[row].ascent + box[row].descent + 4;
    int32_t x = 0;
    unsigned column = 0;
    for (uint16_t cell = d->nodes[row].first; cell != AXD_NONE; cell = d->nodes[cell].next) {
      box[cell].x = x + (columns[column] - box[cell].width) / 2;
      box[cell].y = 0;
      x += columns[column++] + 6;
    }
  }
}
static int measure_node(const struct axd_document* d, struct axd_box* box, uint16_t id) {
  const struct axd_node* n = &d->nodes[id];
  struct axd_box* b = &box[id];
  *b = (struct axd_box){0};
  for (uint16_t c = n->first; c != AXD_NONE; c = d->nodes[c].next) {
    int status = measure_node(d, box, c);
    if (status)
      return status;
  }
  uint16_t first = n->first;
  uint16_t second = first == AXD_NONE ? AXD_NONE : d->nodes[first].next;
  struct axd_box* a = first == AXD_NONE ? NULL : &box[first];
  struct axd_box* z = second == AXD_NONE ? NULL : &box[second];
  if (n->kind == AXD_TEXT) {
    b->width = (n->end - n->begin) * 6;
    b->ascent = 7;
  } else if (n->kind == AXD_FRACTION) {
    b->width = max32(a->width, z->width) + 4;
    b->ascent = a->ascent + a->descent + 4;
    b->descent = z->ascent + z->descent + 1;
    a->x = (b->width - a->width) / 2;
    a->y = -4 - a->descent;
    z->x = (b->width - z->width) / 2;
    z->y = 1 + z->ascent;
  } else if (n->kind == AXD_POWER || n->kind == AXD_SUBSCRIPT) {
    inline_child(b, a, 0);
    int32_t x = a->width + 1;
    for (uint16_t c = second; c != AXD_NONE; c = d->nodes[c].next) {
      struct axd_box* e = &box[c];
      e->x = x;
      e->y = n->kind == AXD_POWER ? -max32(4, a->ascent / 2 + e->descent)
                                  : max32(4, a->descent + e->ascent / 2);
      b->ascent = max32(b->ascent, e->ascent - e->y);
      b->descent = max32(b->descent, e->descent + e->y);
      x += e->width + 6;
    }
    b->width = x - 6;
  } else if (n->kind == AXD_ROOT) {
    if (n->count == 2) {
      *a = (struct axd_box){0};
      a = z;
    }
    a->x = 8;
    b->width = a->width + 10;
    b->ascent = a->ascent + 3;
    b->descent = a->descent;
  } else if (n->kind == AXD_ABS) {
    *a = (struct axd_box){0};
    z->x = 4;
    b->width = z->width + 8;
    b->ascent = z->ascent;
    b->descent = z->descent;
  } else if (n->kind == AXD_VECTOR || n->kind == AXD_LIST || n->kind == AXD_SYSTEM) {
    *a = (struct axd_box){0};
    b->width = 6;
    b->ascent = 7;
    for (uint16_t c = second; c != AXD_NONE; c = d->nodes[c].next)
      inline_child(b, &box[c], c == second ? 0 : 6);
    b->width += 6;
  } else if (n->kind == AXD_MATRIX && n->rows > 1) {
    measure_matrix(d, box, id);
  } else if (n->kind == AXD_INTEGRAL || n->kind == AXD_SUM || n->kind == AXD_PRODUCT) {
    uint16_t body = second, variable = d->nodes[body].next;
    uint16_t lower = d->nodes[variable].next;
    uint16_t upper = lower == AXD_NONE ? AXD_NONE : d->nodes[lower].next;
    *a = (struct axd_box){0};
    int32_t left = 10;
    if (lower != AXD_NONE)
      left = max32(left, max32(box[lower].width, box[upper].width));
    box[body].x = left + 4;
    box[variable].x = left + 4 + box[body].width + 8;
    b->width = box[variable].x + box[variable].width;
    b->ascent = max32(9, max32(box[body].ascent, box[variable].ascent));
    b->descent = max32(7, max32(box[body].descent, box[variable].descent));
    if (lower != AXD_NONE) {
      box[lower].x = (left - box[lower].width) / 2;
      box[lower].y = 9 + box[lower].ascent;
      box[upper].x = (left - box[upper].width) / 2;
      box[upper].y = -10 - box[upper].descent;
      b->ascent = max32(b->ascent, 10 + box[upper].ascent + box[upper].descent);
      b->descent = max32(b->descent, 9 + box[lower].ascent + box[lower].descent);
    }
  } else {
    b->ascent = 7;
    if (n->kind == AXD_PREFIX || n->kind == AXD_GROUP || n->kind == AXD_MATRIX)
      b->width = n->kind == AXD_MATRIX ? 4 : 6;
    unsigned index = 0;
    for (uint16_t c = first; c != AXD_NONE; c = d->nodes[c].next, ++index) {
      int32_t gap =
          index && (n->kind == AXD_INFIX || n->kind == AXD_EQUATION || n->kind == AXD_CALL ||
                    n->kind == AXD_DERIVATIVE || n->kind == AXD_LIMIT || n->kind == AXD_MATRIX ||
                    n->kind == AXD_MATRIX_ROW)
              ? 6
              : 0;
      inline_child(b, &box[c], gap);
    }
    if (n->kind == AXD_POSTFIX || n->kind == AXD_GROUP || n->kind == AXD_CALL ||
        n->kind == AXD_DERIVATIVE || n->kind == AXD_LIMIT)
      b->width += n->kind == AXD_CALL && n->count == 1 ? 12 : 6;
    if (n->kind == AXD_MATRIX)
      b->width += 4;
  }
  return extent(b) ? AXD_OK : AXD_RANGE;
}
// NOLINTEND(clang-analyzer-core.NullDereference)
int axd_layout(const struct axd_document* d, struct axd_box* box, size_t count, uint8_t* workspace,
               size_t bytes) {
  int status = axd_validate(d, workspace, bytes);
  if (status)
    return status;
  if (!box || count < d->used)
    return AXD_INVALID;
  status = measure_node(d, box, d->root);
  if (status)
    return status;
  for (uint16_t i = 0; i < d->used; ++i)
    if (!extent(&box[i]))
      return AXD_RANGE;
  return AXD_OK;
}
static void glyph(const struct axd_painter* p, int32_t x, int32_t y, char c) {
  p->text(p->context, x, y, &c, 1);
}
static void brackets(const struct axd_painter* p, int32_t x, int32_t y, const struct axd_box* b,
                     int square) {
  int32_t top = y - b->ascent, bottom = y + b->descent;
  if (!square && b->ascent <= 7 && b->descent == 0) {
    glyph(p, x, y, '(');
    glyph(p, x + b->width - 6, y, ')');
    return;
  }
  int32_t inset = square ? 0 : 2;
  p->line(p->context, x + 3, top, x + inset, top + inset);
  p->line(p->context, x + inset, top + inset, x + inset, bottom - inset);
  p->line(p->context, x + inset, bottom - inset, x + 3, bottom);
  p->line(p->context, x + b->width - 4, top, x + b->width - 1 - inset, top + inset);
  p->line(p->context, x + b->width - 1 - inset, top + inset, x + b->width - 1 - inset,
          bottom - inset);
  p->line(p->context, x + b->width - 1 - inset, bottom - inset, x + b->width - 4, bottom);
}
static void render_node(const struct axd_document* d, const struct axd_box* boxes, uint16_t id,
                        int32_t x, int32_t y, const struct axd_painter* p) {
  const struct axd_node* n = &d->nodes[id];
  const struct axd_box* b = &boxes[id];
  uint16_t first = n->first;
  if (n->kind == AXD_TEXT) {
    p->text(p->context, x, y, d->source + n->begin, n->end - n->begin);
    return;
  }
  if (n->kind == AXD_FRACTION)
    p->line(p->context, x, y - 2, x + b->width - 1, y - 2);
  else if (n->kind == AXD_ROOT) {
    p->line(p->context, x, y - 2, x + 2, y);
    p->line(p->context, x + 2, y, x + 4, y + b->descent);
    p->line(p->context, x + 4, y + b->descent, x + 7, y - b->ascent + 1);
    p->line(p->context, x + 7, y - b->ascent + 1, x + b->width - 1, y - b->ascent + 1);
  } else if (n->kind == AXD_PREFIX)
    glyph(p, x, y, (char)n->token);
  else if (n->kind == AXD_POSTFIX)
    glyph(p, x + b->width - 6, y, (char)n->token);
  else if (n->kind == AXD_ABS) {
    p->line(p->context, x + 1, y - b->ascent, x + 1, y + b->descent);
    p->line(p->context, x + b->width - 2, y - b->ascent, x + b->width - 2, y + b->descent);
  } else if (n->kind == AXD_GROUP || n->kind == AXD_MATRIX || n->kind == AXD_VECTOR ||
             n->kind == AXD_LIST || n->kind == AXD_SYSTEM)
    brackets(p, x, y, b, n->kind != AXD_GROUP);
  else if (n->kind == AXD_INTEGRAL || n->kind == AXD_SUM || n->kind == AXD_PRODUCT) {
    uint16_t body = d->nodes[first].next, variable = d->nodes[body].next;
    int32_t center = x + (boxes[body].x - 4) / 2;
    if (n->kind == AXD_INTEGRAL) {
      p->line(p->context, center + 2, y - 8, center, y - 8);
      p->line(p->context, center, y - 8, center, y + 6);
      p->line(p->context, center, y + 6, center - 2, y + 6);
      glyph(p, x + boxes[variable].x - 6, y, 'd');
    } else if (n->kind == AXD_PRODUCT) {
      p->line(p->context, center - 4, y - 7, center + 4, y - 7);
      p->line(p->context, center - 3, y - 7, center - 3, y + 5);
      p->line(p->context, center + 3, y - 7, center + 3, y + 5);
    } else {
      p->line(p->context, center + 4, y - 7, center - 4, y - 7);
      p->line(p->context, center - 4, y - 7, center + 2, y - 1);
      p->line(p->context, center + 2, y - 1, center - 4, y + 5);
      p->line(p->context, center - 4, y + 5, center + 4, y + 5);
      glyph(p, x + boxes[variable].x - 6, y, ':');
    }
  }
  unsigned index = 0;
  for (uint16_t c = first; c != AXD_NONE; c = d->nodes[c].next, ++index) {
    const struct axd_box* cb = &boxes[c];
    int hidden = !index && ((n->kind == AXD_ROOT && n->count == 2) || n->kind == AXD_INTEGRAL ||
                            n->kind == AXD_SUM || n->kind == AXD_PRODUCT || n->kind == AXD_ABS ||
                            n->kind == AXD_VECTOR || n->kind == AXD_LIST || n->kind == AXD_SYSTEM);
    if (hidden)
      continue;
    if (index && (n->kind == AXD_INFIX || n->kind == AXD_EQUATION))
      glyph(p, x + cb->x - 6, y, (char)n->token);
    if (index && (n->kind == AXD_CALL || n->kind == AXD_DERIVATIVE || n->kind == AXD_LIMIT))
      glyph(p, x + cb->x - 6, y, index == 1 ? '(' : ',');
    if (index > 1 && (n->kind == AXD_VECTOR || n->kind == AXD_LIST || n->kind == AXD_SYSTEM))
      glyph(p, x + cb->x - 6, y, ',');
    if (index > 1 && n->kind == AXD_SUBSCRIPT)
      glyph(p, x + cb->x - 6, y + cb->y, ',');
    render_node(d, boxes, c, x + cb->x, y + cb->y, p);
  }
  if (n->kind == AXD_CALL || n->kind == AXD_DERIVATIVE || n->kind == AXD_LIMIT) {
    if (n->count == 1)
      glyph(p, x + b->width - 12, y, '(');
    glyph(p, x + b->width - 6, y, ')');
  }
}
int axd_render(const struct axd_document* d, const struct axd_box* boxes, int32_t x,
               int32_t baseline, const struct axd_painter* p) {
  uint8_t workspace[AXD_MAX_NODES];
  return axd_render_ex(d, boxes, x, baseline, p, workspace, sizeof(workspace));
}
int axd_render_ex(const struct axd_document* d, const struct axd_box* boxes, int32_t x,
                  int32_t baseline, const struct axd_painter* p, uint8_t* workspace, size_t bytes) {
  int status = axd_validate(d, workspace, bytes);
  if (status)
    return status;
  if (!boxes || !p || !p->text || !p->line)
    return AXD_INVALID;
  int32_t margin = AXD_MAX_EXTENT * (AXD_LIMIT_DEPTH + 2);
  if (x < INT32_MIN + margin || x > INT32_MAX - margin || baseline < INT32_MIN + margin ||
      baseline > INT32_MAX - margin)
    return AXD_RANGE;
  for (uint16_t i = 0; i < d->used; ++i)
    if (!extent(&boxes[i]))
      return AXD_RANGE;
  render_node(d, boxes, d->root, x, baseline, p);
  return AXD_OK;
}
int axd_position(const struct axd_document* d, const struct axd_box* boxes, uint16_t id, int32_t* x,
                 int32_t* baseline) {
  if (!basic(d) || !boxes || id >= d->used || !x || !baseline)
    return AXD_INVALID;
  int32_t dx = 0, dy = 0;
  for (unsigned depth = 0; depth <= AXD_LIMIT_DEPTH; ++depth) {
    if (!extent(&boxes[id]))
      return AXD_RANGE;
    dx += boxes[id].x;
    dy += boxes[id].y;
    if (id == d->root) {
      *x = dx;
      *baseline = dy;
      return AXD_OK;
    }
    id = d->nodes[id].parent;
    if (id >= d->used)
      return AXD_INVALID;
  }
  return AXD_DEPTH;
}
