#ifndef ASPEX_OBJECT_ENCODING_H
#define ASPEX_OBJECT_ENCODING_H
/* Internal copied-format decoder shared by the live provider and optional
 * backing reader. No original pointer, allocator, getter or arithmetic call. */
#include "aspex_objects.h"
static inline ax_u32 ax_object_encoding_u16(const ax_u8* p) {
  return (ax_u32)p[0] | (ax_u32)p[1] << 8;
}
static inline ax_u32 ax_object_encoding_u32(const ax_u8* p) {
  return ax_object_encoding_u16(p) | ax_object_encoding_u16(p + 2) << 16;
}
static inline ax_status ax_object_decode_decimal(const ax_u8* data, int packed,
                                                 struct ax_decimal* output) {
  ax_u8 coefficient[8];
  *output = (struct ax_decimal){0};
  if (packed) {
    ax_u32 sign = data[7] >> 4;
    if (sign != 0 && sign != 9)
      return AX_E_TYPE;
    output->sign = sign ? -1 : 1;
    ax_u32 exponent = ax_object_encoding_u16(data) & 0xfffu;
    output->exponent = exponent & 0x800u ? (ax_i32)exponent - 4096 : (ax_i32)exponent;
    for (ax_u32 i = 0; i < 8; ++i)
      coefficient[i] = data[i];
    coefficient[0] = 0;
    coefficient[1] &= 0xf0u;
    coefficient[7] &= 15u;
  } else {
    if (data[3] != 1 && data[3] != 255)
      return AX_E_TYPE;
    output->sign = data[3] == 1 ? 1 : -1;
    output->exponent = (ax_i32)ax_object_encoding_u32(data + 4);
    for (ax_u32 i = 0; i < 8; ++i)
      coefficient[i] = data[i + 8];
    if (coefficient[7] & 0xf0u)
      return AX_E_TYPE;
  }
  ax_u32 nonzero = 0;
  for (ax_u32 i = 0; i < 15; ++i) {
    ax_u32 nibble = 14u - i;
    ax_u8 digit = (ax_u8)((coefficient[nibble / 2] >> ((nibble & 1u) * 4u)) & 15u);
    if (digit > 9)
      return AX_E_TYPE;
    output->digits[i] = digit;
    nonzero |= digit;
  }
  if (!nonzero) {
    output->sign = 0;
    output->exponent = 0;
  }
  return AX_OK;
}
static inline void ax_object_decode_integer(const ax_u8* data, struct ax_decimal* output) {
  ax_u8 magnitude[5];
  ax_u32 carry = data[7] >> 7;
  *output = (struct ax_decimal){0};
  output->sign = carry ? -1 : 1;
  for (ax_u32 i = 0; i < 5; ++i) {
    ax_u32 value = data[i + 3];
    if (output->sign < 0) {
      value = (value ^ 255u) + carry;
      carry = value >> 8;
    }
    magnitude[i] = (ax_u8)value;
  }
  for (ax_u32 bit = 40; bit--;) {
    carry = (magnitude[bit / 8] >> (bit & 7u)) & 1u;
    for (ax_u32 i = 15; i--;) {
      ax_u32 value = 2u * output->digits[i] + carry;
      carry = value >= 10;
      output->digits[i] = (ax_u8)(value - 10u * carry);
    }
  }
  ax_u32 first = 0;
  while (first < 15 && !output->digits[first])
    ++first;
  if (first == 15) {
    output->sign = 0;
    return;
  }
  output->exponent = 14 - (ax_i32)first;
  for (ax_u32 i = 0; i < 15; ++i)
    output->digits[i] = i + first < 15 ? output->digits[i + first] : 0;
}
#endif
