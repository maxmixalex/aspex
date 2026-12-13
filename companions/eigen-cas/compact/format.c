/* SPDX-License-Identifier: GPL-2.0-or-later
 * Bounded integer formatting and correctly rounded binary64 %g conversion.
 * Decimal limbs hold the exact value, so rounding does not use floating point.
 */
#include "format.h"
#include <stdint.h>
#include <stdarg.h>
#include <string.h>
#include <limits.h>
struct sink {
  char* out;
  size_t cap, used;
};
static void emit(struct sink* s, char c) {
  if (s->used + 1 < s->cap)
    s->out[s->used] = c;
  ++s->used;
}
static int finish(struct sink* s) {
  if (s->cap)
    s->out[s->used < s->cap ? s->used : s->cap - 1] = 0;
  return s->used > INT_MAX ? -1 : (int)s->used;
}
static void unsigned_decimal(struct sink* s, uint64_t value, unsigned width, char padding) {
  char digits[20];
  unsigned n = 0;
  do {
    digits[n++] = (char)('0' + value % 10);
    value /= 10;
  } while (value);
  while (width > n) {
    emit(s, padding);
    --width;
  }
  while (n)
    emit(s, digits[--n]);
}
int eigen_snprintf(char* out, size_t cap, const char* format, ...) {
  if ((!out && cap) || !format)
    return -1;
  struct sink s = {out, cap, 0};
  va_list ap;
  va_start(ap, format);
  while (*format) {
    if (*format++ != '%') {
      emit(&s, format[-1]);
      continue;
    }
    if (*format == '%') {
      emit(&s, *format++);
      continue;
    }
    char padding = *format == '0' ? '0' : ' ';
    unsigned width = 0;
    while (*format >= '0' && *format <= '9') {
      if (width > 1000)
        goto invalid;
      width = width * 10 + (unsigned)(*format++ - '0');
    }
    size_t precision = SIZE_MAX;
    if (*format == '.') {
      ++format;
      precision = 0;
      while (*format >= '0' && *format <= '9') {
        if (precision > 1000)
          goto invalid;
        precision = precision * 10 + (unsigned)(*format++ - '0');
      }
    }
    int wide = *format == 'l';
    if (wide)
      ++format;
    char kind = *format++;
    if (kind == 's' && !wide) {
      const char* value = va_arg(ap, const char*);
      if (!value)
        value = "(null)";
      for (size_t n = 0; value[n] && n < precision; ++n)
        emit(&s, value[n]);
    } else if (kind == 'c' && !wide) {
      emit(&s, (char)va_arg(ap, int));
    } else if (kind == 'd' || kind == 'i' || kind == 'u') {
      uint64_t value;
      if (kind == 'u')
        value = wide ? va_arg(ap, unsigned long) : va_arg(ap, unsigned);
      else {
        int64_t signed_value = wide ? va_arg(ap, long) : va_arg(ap, int);
        value = signed_value < 0 ? (uint64_t)0 - (uint64_t)signed_value : (uint64_t)signed_value;
        if (signed_value < 0) {
          emit(&s, '-');
          if (width)
            --width;
        }
      }
      unsigned_decimal(&s, value, width, padding);
    } else
      goto invalid;
  }
  va_end(ap);
  return finish(&s);
invalid:
  va_end(ap);
  if (cap)
    out[0] = 0;
  return -1;
}
/* The largest integer is 5^1074 times a 53-bit significand: fewer than
 * 768 decimal digits. 96 base-10^9 limbs leave a checked margin. */
static int multiply(uint32_t limbs[96], unsigned* used, unsigned factor) {
  uint64_t carry = 0;
  for (unsigned i = 0; i < *used; ++i) {
    uint64_t product = (uint64_t)limbs[i] * factor + carry;
    limbs[i] = (uint32_t)(product % 1000000000u);
    carry = product / 1000000000u;
  }
  if (carry) {
    if (*used == 96)
      return -1;
    limbs[(*used)++] = (uint32_t)carry;
  }
  return 0;
}
int eigen_format_double(char* out, size_t cap, double value, unsigned precision) {
  if ((!out && cap) || precision < 1 || precision > 17 || sizeof(value) != 8)
    return -1;
  uint64_t bits;
  memcpy(&bits, &value, 8);
  struct sink s = {out, cap, 0};
  if (bits >> 63)
    emit(&s, '-');
  unsigned exponent = (unsigned)(bits >> 52) & 2047u;
  uint64_t significand = bits & UINT64_C(0x000fffffffffffff);
  if (exponent == 2047) {
    const char* special = significand ? "nan" : "inf";
    for (unsigned i = 0; i < 3; ++i)
      emit(&s, special[i]);
    return finish(&s);
  }
  if (!exponent && !significand) {
    emit(&s, '0');
    return finish(&s);
  }
  int binary_exponent = exponent ? (int)exponent - 1075 : -1074;
  if (exponent)
    significand |= UINT64_C(0x0010000000000000);
  uint32_t limbs[96] = {0};
  unsigned used = 0;
  do {
    limbs[used++] = (uint32_t)(significand % 1000000000u);
    significand /= 1000000000u;
  } while (significand);
  unsigned scale = binary_exponent < 0 ? (unsigned)-binary_exponent : 0;
  unsigned steps = binary_exponent < 0 ? scale : (unsigned)binary_exponent;
  for (unsigned i = 0; i < steps; ++i)
    if (multiply(limbs, &used, binary_exponent < 0 ? 5u : 2u))
      return -1;
  char significant[18];
  unsigned digits = 0;
  int sticky = 0;
  for (unsigned index = used; index--;) {
    uint32_t divisor = 100000000u;
    if (index == used - 1)
      while (limbs[index] < divisor)
        divisor /= 10;
    while (divisor) {
      unsigned digit = limbs[index] / divisor % 10;
      if (digits < sizeof(significant))
        significant[digits] = (char)('0' + digit);
      else if (digit)
        sticky = 1;
      ++digits;
      divisor /= 10;
    }
  }
  int decimal_exponent = (int)digits - (int)scale - 1;
  unsigned count = digits < precision ? digits : precision;
  if (digits > precision) {
    for (unsigned i = precision + 1; i < digits && i < sizeof(significant); ++i)
      if (significant[i] != '0')
        sticky = 1;
    int round_up =
        significant[precision] > '5' ||
        (significant[precision] == '5' && (sticky || ((significant[precision - 1] - '0') & 1)));
    if (round_up) {
      unsigned i = count;
      while (i && significant[i - 1] == '9')
        significant[--i] = '0';
      if (i)
        ++significant[i - 1];
      else {
        significant[0] = '1';
        ++decimal_exponent;
      }
    }
  }
  while (count > 1 && significant[count - 1] == '0')
    --count;
  if (decimal_exponent < -4 || decimal_exponent >= (int)precision) {
    emit(&s, significant[0]);
    if (count > 1) {
      emit(&s, '.');
      for (unsigned i = 1; i < count; ++i)
        emit(&s, significant[i]);
    }
    emit(&s, 'e');
    emit(&s, decimal_exponent < 0 ? '-' : '+');
    unsigned_decimal(&s, (unsigned)(decimal_exponent < 0 ? -decimal_exponent : decimal_exponent), 2,
                     '0');
  } else if (decimal_exponent < 0) {
    emit(&s, '0');
    emit(&s, '.');
    for (int i = -1; i > decimal_exponent; --i)
      emit(&s, '0');
    for (unsigned i = 0; i < count; ++i)
      emit(&s, significant[i]);
  } else {
    unsigned point = (unsigned)decimal_exponent + 1;
    for (unsigned i = 0; i < point || i < count; ++i) {
      if (i == point)
        emit(&s, '.');
      emit(&s, i < count ? significant[i] : '0');
    }
  }
  return finish(&s);
}
