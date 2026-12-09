/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "defs.h"
#include <float.h>

/* This value-only codec never calls eval(). It distinguishes a saved tensor or
 * list from an unevaluated constructor call inside quote(). Counts use bounded
 * hexadecimal digits terminated by '.', words use eight hex digits. Symbols
 * and strings are length-prefixed hex bytes, with no C/host endian dependence.
 * Old scalar/ordinary-tuple saves remain text; only values needing this codec
 * and literal calls that would otherwise be ambiguous take this path. */
static const char hex[] = "0123456789abcdef";

int compact_value_encoded(U* value, unsigned depth) {
  if (depth > 28 || compact_is_list(value) || value == symbol(COMPACT_VALUE_LITERAL))
    return 1;
  if (isstr(value))
    return strpbrk(value->u.str, "\"\r\n") != NULL;
  if (istensor(value)) {
    for (int i = 0; i < value->u.tensor->ndim; ++i)
      if (value->u.tensor->dim[i] < 2)
        return 1;
    for (int i = 0; i < value->u.tensor->nelem; ++i)
      if (compact_value_encoded(value->u.tensor->elem[i], depth + 1))
        return 1;
  } else if (iscons(value)) {
    for (; iscons(value); value = cdr(value))
      if (compact_value_encoded(car(value), depth + 1))
        return 1;
  }
  return 0;
}

int compact_value_replayable(U* value, unsigned depth) {
  if (!value || depth > 28)
    return 0;
  if (isdouble(value))
    return isfinite(value->u.d);
  if (isstr(value) || issymbol(value) || isrational(value))
    return 1;
  if (istensor(value)) {
    T* t = value->u.tensor;
    if (t->ndim < 1 || t->ndim > MAXDIM)
      return 0;
    size_t count = 1;
    for (int i = 0; i < t->ndim; ++i) {
      if (t->dim[i] < 1 || (unsigned)t->dim[i] > SIZE_MAX / count)
        return 0;
      count *= (unsigned)t->dim[i];
    }
    if (count != (unsigned)t->nelem)
      return 0;
    for (int i = 0; i < t->nelem; ++i)
      if (!compact_value_replayable(t->elem[i], depth + 1))
        return 0;
    return 1;
  }
  if (iscons(value)) {
    for (; iscons(value); value = cdr(value))
      if (!compact_value_replayable(car(value), depth + 1))
        return 0;
    return value == symbol(NIL);
  }
  return 0;
}

static void write_count(unsigned count) {
  char digits[8];
  unsigned used = 0;
  do {
    digits[used++] = hex[count & 15u];
    count >>= 4;
  } while (count);
  while (used)
    print_char(digits[--used]);
  print_char('.');
}

static void write_word(uint32_t word) {
  for (int shift = 28; shift >= 0; shift -= 4)
    print_char(hex[(word >> shift) & 15u]);
}

static void write_bytes(const char* value) {
  size_t count = strlen(value);
  if (count > 4096)
    stop((char*)"saved value text exceeds input capacity");
  write_count((unsigned)count);
  for (size_t i = 0; i < count; ++i) {
    unsigned byte = (unsigned char)value[i];
    print_char(hex[byte >> 4]);
    print_char(hex[byte & 15u]);
  }
}

static void write_mp(unsigned* value) {
  print_char(MSIGN(value) < 0 ? '-' : '+');
  write_count(MLENGTH(value));
  for (int i = 0; i < MLENGTH(value); ++i)
    write_word(value[i]);
}

static void encode(U* value, unsigned depth) {
  eigen_poll();
  if (depth > 28)
    stop((char*)"saved value nesting exceeds limit");
  if (isrational(value)) {
    print_char('Q');
    write_mp(value->u.q.a);
    write_mp(value->u.q.b);
  } else if (isdouble(value)) {
    uint64_t bits;
    // Fixed sizeof(double)==sizeof(uint64_t) is asserted below.
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    memcpy(&bits, &value->u.d, sizeof(bits));
    print_char('D');
    write_word((uint32_t)(bits >> 32));
    write_word((uint32_t)bits);
  } else if (issymbol(value) || isstr(value)) {
    print_char(issymbol(value) ? 'S' : 'T');
    write_bytes(issymbol(value) ? get_printname(value) : value->u.str);
  } else if (istensor(value)) {
    print_char('A');
    T* t = value->u.tensor;
    write_count(t->ndim);
    for (int i = 0; i < t->ndim; ++i)
      write_count(t->dim[i]);
    for (int i = 0; i < t->nelem; ++i)
      encode(t->elem[i], depth + 1);
  } else if (iscons(value)) {
    int ordered = compact_is_list(value);
    print_char(ordered ? 'L' : 'C');
    if (ordered)
      value = cdr(value);
    write_count(length(value));
    for (; iscons(value); value = cdr(value))
      encode(car(value), depth + 1);
  } else
    stop((char*)"unrepresentable saved value");
}

void compact_value_print(U* value) {
  if (!compact_value_replayable(value, 0))
    stop((char*)"unrepresentable saved value");
  print_str((char*)"axvalue(\"1");
  encode(value, 0);
  print_str((char*)"\")");
}

struct decoder {
  const char* next;
  const char* end;
};

static void invalid(void) {
  stop((char*)"invalid saved value encoding");
}

static unsigned digit(decoder* d) {
  if (d->next == d->end)
    invalid();
  unsigned c = (unsigned char)*d->next++;
  if (c >= '0' && c <= '9')
    return c - '0';
  if (c >= 'a' && c <= 'f')
    return c - 'a' + 10;
  invalid();
  return 0;
}

static unsigned read_count(decoder* d) {
  unsigned value = 0, count = 0;
  while (d->next != d->end && *d->next != '.') {
    if (++count > 8)
      invalid();
    value = (value << 4) | digit(d);
  }
  if (!count || d->next == d->end || value > 4096)
    invalid();
  ++d->next;
  return value;
}

static uint32_t read_word(decoder* d) {
  uint32_t result = 0;
  for (unsigned i = 0; i < 8; ++i)
    result = (result << 4) | digit(d);
  return result;
}

static char* read_bytes(decoder* d) {
  unsigned count = read_count(d);
  if (count > (size_t)(d->end - d->next) / 2)
    invalid();
  char* result = (char*)malloc(count + 1u);
  for (unsigned i = 0; i < count; ++i) {
    unsigned high = digit(d), low = digit(d);
    if (!(high | low))
      invalid();
    result[i] = (char)((high << 4) | low);
  }
  result[count] = 0;
  return result;
}

static unsigned* read_mp(decoder* d) {
  if (d->next == d->end || (*d->next != '+' && *d->next != '-'))
    invalid();
  int sign = *d->next++ == '-' ? -1 : 1;
  unsigned count = read_count(d);
  if (!count || count > (size_t)(d->end - d->next) / 8)
    invalid();
  unsigned* result = mnew((int)count);
  MSIGN(result) = sign;
  MLENGTH(result) = (int)count;
  for (unsigned i = 0; i < count; ++i)
    result[i] = read_word(d);
  if ((count > 1 && !result[count - 1]) || (count == 1 && !result[0] && sign < 0))
    invalid();
  return result;
}

static U* read_symbol(const char* name) {
  /* Internal operator names may be nonlexical, but only existing symbols may
   * use those spellings. A new user symbol must round-trip through scan.cpp. */
  for (int i = 0; i < NSYM && symtab[i].u.printname; ++i)
    if (!strcmp(name, symtab[i].u.printname)) {
      if (i == COMPACT_LIST_VALUE)
        invalid();
      return symbol(i);
    }
  const unsigned char* p = (const unsigned char*)name;
  if (!((*p >= 'A' && *p <= 'Z') || (*p >= 'a' && *p <= 'z')))
    invalid();
  for (++p; *p; ++p)
    if (!((*p >= 'A' && *p <= 'Z') || (*p >= 'a' && *p <= 'z') || (*p >= '0' && *p <= '9')))
      invalid();
  return usr_symbol((char*)name);
}

static void decode(decoder* d, unsigned depth) {
  eigen_poll();
  if (depth > 28 || d->next == d->end)
    invalid();
  save();
  char kind = *d->next++;
  if (kind == 'Q') {
    p1 = alloc();
    p1->k = NUM;
    p1->u.q.a = read_mp(d);
    p1->u.q.b = read_mp(d);
    if (MSIGN(p1->u.q.b) != 1 || MZERO(p1->u.q.b))
      invalid();
    if (!MEQUAL(p1->u.q.b, 1)) {
      unsigned* divisor = mgcd(p1->u.q.a, p1->u.q.b);
      int canonical = MEQUAL(divisor, 1);
      mfree(divisor);
      if (!canonical)
        invalid();
    }
    push(p1);
  } else if (kind == 'D') {
    uint64_t high = read_word(d), low = read_word(d);
    uint64_t bits = (high << 32) | low;
    double number;
    // Fixed-size bit copy preserves signed zero and every finite binary64.
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    memcpy(&number, &bits, sizeof(number));
    if (!isfinite(number))
      invalid();
    push_double(number);
  } else if (kind == 'S' || kind == 'T') {
    char* bytes = read_bytes(d);
    if (kind == 'S') {
      if (!*bytes)
        invalid();
      push(read_symbol(bytes));
      free(bytes);
    } else {
      p1 = alloc();
      p1->k = STR;
      p1->u.str = bytes;
      push(p1);
    }
  } else if (kind == 'A') {
    unsigned rank = read_count(d), count = 1, dimensions[MAXDIM];
    if (!rank || rank > MAXDIM)
      invalid();
    for (unsigned i = 0; i < rank; ++i) {
      dimensions[i] = read_count(d);
      if (!dimensions[i] || dimensions[i] > 4096u / count)
        invalid();
      count *= dimensions[i];
    }
    p1 = alloc_tensor((int)count);
    p1->u.tensor->ndim = (int)rank;
    for (unsigned i = 0; i < rank; ++i)
      p1->u.tensor->dim[i] = (int)dimensions[i];
    for (unsigned i = 0; i < count; ++i) {
      decode(d, depth + 1);
      p1->u.tensor->elem[i] = pop();
      compact_value_tensor_cell(p1->u.tensor->elem[i]);
      if (istensor(p1->u.tensor->elem[i]))
        invalid();
    }
    push(p1);
  } else if (kind == 'L' || kind == 'C') {
    unsigned count = read_count(d);
    if ((kind == 'C' && !count) || count > (size_t)(d->end - d->next))
      invalid();
    int start = tos;
    if (kind == 'L')
      push(symbol(COMPACT_LIST_VALUE));
    for (unsigned i = 0; i < count; ++i)
      decode(d, depth + 1);
    list(tos - start);
  } else
    invalid();
  restore();
}

void compact_value_restore(void) {
  save();
  p1 = pop();
  if (car(p1) != symbol(COMPACT_VALUE_LITERAL)) {
    push(p1);
    restore();
    return;
  }
  if (length(p1) != 2 || !isstr(cadr(p1)))
    invalid();
  const char* source = cadr(p1)->u.str;
  size_t count = strlen(source);
  if (!count || count > 4096 || source[0] != '1')
    invalid();
  decoder d = {source + 1, source + count};
  decode(&d, 0);
  if (d.next != d.end)
    invalid();
  restore();
}

static_assert(sizeof(double) == sizeof(uint64_t), "compact values require binary64 doubles");
static_assert(DBL_MANT_DIG == 53 && DBL_MAX_EXP == 1024,
              "compact values require IEEE binary64 doubles");
