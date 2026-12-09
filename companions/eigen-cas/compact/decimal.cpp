/* SPDX-License-Identifier: GPL-2.0-or-later
 * Exact decimal rational -> nearest-even IEEE binary64. Reuse the charged,
 * cancellable integer backend; no floating accumulation or power-of-ten
 * approximation participates in rounding. */
#include "defs.h"
#include <stdint.h>
#include <string.h>

static unsigned* shifted(unsigned* a, unsigned shift) {
  unsigned words = shift / 32, bits = shift % 32;
  unsigned length = (unsigned)MLENGTH(a), count = length + words + (bits != 0);
  unsigned* result = mnew((int)count);
  for (unsigned i = 0; i < count; ++i)
    result[i] = 0;
  uint64_t carry = 0;
  for (unsigned i = 0; i < length; ++i) {
    uint64_t value = ((uint64_t)a[i] << bits) | carry;
    result[i + words] = (unsigned)value;
    carry = value >> 32;
  }
  if (bits)
    result[length + words] = (unsigned)carry;
  while (count > 1 && !result[count - 1])
    --count;
  MLENGTH(result) = (int)count;
  MSIGN(result) = 1;
  return result;
}
static int bit_length(unsigned* a) {
  unsigned top = a[MLENGTH(a) - 1];
  int bits = (MLENGTH(a) - 1) * 32;
  do {
    ++bits;
    top >>= 1;
  } while (top);
  return bits;
}
static double from_bits(uint64_t bits) {
  double value;
  memcpy(&value, &bits, sizeof(value));
  return value;
}
double compact_strtod(const char* text) {
  unsigned bytes = 0;
  while (bytes <= 4096 && text[bytes])
    ++bytes;
  if (!bytes || bytes > 4096)
    stop((char*)"floating literal length limit");
  const char* p = text;
  uint64_t sign = *p == '-' ? UINT64_C(1) << 63 : 0;
  if (*p == '-' || *p == '+')
    ++p;
  const char *first = NULL, *last = NULL;
  unsigned digits = 0, significant = 0, decimals = 0, trailing = 0;
  int point = 0;
  for (; (*p >= '0' && *p <= '9') || *p == '.'; ++p) {
    if (*p == '.') {
      if (point)
        stop((char*)"malformed floating literal");
      point = 1;
      continue;
    }
    ++digits;
    decimals += (unsigned)point;
    if (*p != '0') {
      if (!first)
        first = p;
      last = p;
      trailing = 0;
    } else if (first)
      ++trailing;
    if (first)
      ++significant;
  }
  int scale = -(int)decimals;
  if (*p == 'e' || *p == 'E') {
    ++p;
    int negative = *p == '-';
    if (*p == '+' || *p == '-')
      ++p;
    if (*p < '0' || *p > '9')
      stop((char*)"malformed floating literal");
    int exponent = 0;
    for (; *p >= '0' && *p <= '9'; ++p)
      if (exponent < 100000)
        exponent = exponent * 10 + (*p - '0');
    scale += negative ? -exponent : exponent;
  }
  if (!digits || *p)
    stop((char*)"malformed floating literal");
  if (!first)
    return from_bits(sign);
  int order = (int)significant + scale - 1;
  if (order > 308)
    stop((char*)"floating literal out of range");
  if (order < -324)
    return from_bits(sign);
  scale += (int)trailing;
  /* 10/3 > log2(10), so ceil(digits * 10 / 96) 32-bit limbs suffice.
   * Allocate the coefficient once, then append nine-digit groups in place.
   * Leading/trailing zeros and a second complete input copy are omitted. */
  unsigned capacity = ((significant - trailing) * 10 + 95) / 96;
  unsigned* a = mnew((int)capacity);
  MLENGTH(a) = 1;
  MSIGN(a) = 1;
  a[0] = 0;
  unsigned chunk = 0, factor = 1;
  for (p = first; p <= last; ++p) {
    if (*p == '.')
      continue;
    chunk = chunk * 10 + (unsigned)(*p - '0');
    factor *= 10;
    if (factor != 1000000000u && p != last)
      continue;
    eigen_poll();
    uint64_t carry = chunk;
    unsigned length = (unsigned)MLENGTH(a);
    for (unsigned i = 0; i < length; ++i) {
      if (!(i & 63))
        eigen_poll();
      uint64_t product = (uint64_t)a[i] * factor + carry;
      a[i] = (unsigned)product;
      carry = product >> 32;
    }
    if (carry) {
      if (length == capacity)
        stop((char*)"floating conversion invariant");
      a[length] = (unsigned)carry;
      MLENGTH(a) = (int)length + 1;
    }
    chunk = 0;
    factor = 1;
  }
  unsigned* ten = mint(10);
  unsigned* power = mpow(ten, (unsigned)(scale < 0 ? -scale : scale));
  mfree(ten);
  unsigned* b;
  if (scale > 0) {
    unsigned* product = mmul(a, power);
    mfree(a);
    mfree(power);
    a = product;
    b = mint(1);
  } else
    b = power;
  int exponent = bit_length(a) - bit_length(b);
  unsigned* comparison =
      shifted(exponent < 0 ? a : b, (unsigned)(exponent < 0 ? -exponent : exponent));
  if ((exponent < 0 ? mcmp(comparison, b) : mcmp(a, comparison)) < 0)
    --exponent;
  mfree(comparison);
  int quantum = exponent < -1022 ? -1074 : exponent - 52;
  unsigned* scaled = shifted(quantum < 0 ? a : b, (unsigned)(quantum < 0 ? -quantum : quantum));
  if (quantum < 0) {
    mfree(a);
    a = scaled;
  } else {
    mfree(b);
    b = scaled;
  }
  unsigned *q, *r;
  mdivrem(&q, &r, a, b);
  unsigned* twice = shifted(r, 1);
  int rounding = mcmp(twice, b);
  if (MLENGTH(q) > 2)
    stop((char*)"floating conversion invariant");
  uint64_t significand = q[0];
  if (MLENGTH(q) == 2)
    significand |= (uint64_t)q[1] << 32;
  if (rounding > 0 || (rounding == 0 && (significand & 1)))
    ++significand;
  mfree(a);
  mfree(b);
  mfree(q);
  mfree(r);
  mfree(twice);
  if (exponent >= -1022) {
    if (significand == (UINT64_C(1) << 53)) {
      significand >>= 1;
      ++exponent;
    }
    if (exponent > 1023)
      stop((char*)"floating literal out of range");
    significand =
        ((uint64_t)(exponent + 1023) << 52) | (significand & UINT64_C(0x000fffffffffffff));
  }
  return from_bits(sign | significand);
}
