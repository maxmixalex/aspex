#include "aspex_unicode.h"

static int scalar_valid(ax_u32 scalar) {
  return scalar <= 0x10FFFFu && (scalar < 0xD800u || scalar > 0xDFFFu);
}

static ax_u32 utf8_size(ax_u32 scalar) {
  return scalar < 0x80u ? 1u : scalar < 0x800u ? 2u : scalar < 0x10000u ? 3u : 4u;
}

ax_status aspex_utf8_decode(const char* input, ax_u32 bytes, ax_u32* scalar, ax_u32* consumed) {
  if (!input || !bytes || !scalar || !consumed)
    return AX_E_ARGUMENT;
  const ax_u8* p = (const ax_u8*)input;
  ax_u32 c = p[0], count = 1, minimum = 0;
  if (c >= 0xC2u && c <= 0xDFu) {
    c &= 0x1Fu;
    count = 2;
    minimum = 0x80u;
  } else if (c >= 0xE0u && c <= 0xEFu) {
    c &= 0x0Fu;
    count = 3;
    minimum = 0x800u;
  } else if (c >= 0xF0u && c <= 0xF4u) {
    c &= 7u;
    count = 4;
    minimum = 0x10000u;
  } else if (c >= 0x80u)
    return AX_E_ARGUMENT;
  if (bytes < count)
    return AX_E_ARGUMENT;
  for (ax_u32 i = 1; i < count; ++i) {
    if ((p[i] & 0xC0u) != 0x80u)
      return AX_E_ARGUMENT;
    c = (c << 6) | (p[i] & 0x3Fu);
  }
  if (c < minimum || !scalar_valid(c))
    return AX_E_ARGUMENT;
  *scalar = c;
  *consumed = count;
  return AX_OK;
}

ax_status aspex_utf16_decode(const ax_u16* input, ax_u32 units, ax_u32* scalar, ax_u32* consumed) {
  if (!input || !units || !scalar || !consumed)
    return AX_E_ARGUMENT;
  ax_u32 c = input[0], count = 1;
  if (c >= 0xD800u && c <= 0xDBFFu) {
    if (units < 2 || input[1] < 0xDC00u || input[1] > 0xDFFFu)
      return AX_E_ARGUMENT;
    c = 0x10000u + ((c - 0xD800u) << 10) + (input[1] - 0xDC00u);
    count = 2;
  } else if (c >= 0xDC00u && c <= 0xDFFFu)
    return AX_E_ARGUMENT;
  *scalar = c;
  *consumed = count;
  return AX_OK;
}

ax_status aspex_utf8_encode(ax_u32 scalar, char* output, ax_u32 capacity, ax_u32* written) {
  if (!written || !scalar_valid(scalar) || (!output && capacity))
    return AX_E_ARGUMENT;
  ax_u32 count = utf8_size(scalar);
  if (output) {
    if (capacity < count)
      return AX_E_RANGE;
    ax_u8* p = (ax_u8*)output;
    if (count == 1)
      p[0] = (ax_u8)scalar;
    else {
      ax_u32 c = scalar;
      for (ax_u32 i = count - 1; i; --i) {
        p[i] = (ax_u8)(0x80u | (c & 0x3Fu));
        c >>= 6;
      }
      p[0] = (ax_u8)((count == 2 ? 0xC0u : count == 3 ? 0xE0u : 0xF0u) | c);
    }
  }
  *written = count;
  return AX_OK;
}

ax_status aspex_utf16_encode(ax_u32 scalar, ax_u16* output, ax_u32 capacity, ax_u32* written) {
  if (!written || !scalar_valid(scalar) || (!output && capacity))
    return AX_E_ARGUMENT;
  ax_u32 count = scalar >= 0x10000u ? 2u : 1u;
  if (output) {
    if (capacity < count)
      return AX_E_RANGE;
    if (count == 1)
      output[0] = (ax_u16)scalar;
    else {
      ax_u32 c = scalar - 0x10000u;
      output[0] = (ax_u16)(0xD800u | (c >> 10));
      output[1] = (ax_u16)(0xDC00u | (c & 0x3FFu));
    }
  }
  *written = count;
  return AX_OK;
}

ax_status aspex_utf8_to_utf16(const char* input, ax_u32 bytes, ax_u16* output, ax_u32 capacity,
                              ax_u32* written) {
  if ((!input && bytes) || (!output && capacity) || !written)
    return AX_E_ARGUMENT;
  ax_u32 total = 0;
  for (ax_u32 i = 0; i < bytes;) {
    ax_u32 c, consumed;
    ax_status status = aspex_utf8_decode(input + i, bytes - i, &c, &consumed);
    if (status)
      return status;
    ax_u32 count = c >= 0x10000u ? 2u : 1u;
    if (total > 0xFFFFFFFFu - count)
      return AX_E_RANGE;
    total += count;
    i += consumed;
  }
  if (output) {
    if (capacity < total)
      return AX_E_RANGE;
    ax_u32 position = 0;
    for (ax_u32 i = 0; i < bytes;) {
      ax_u32 c, consumed, count;
      /* The unchanged input was completely validated above. */
      ax_status status = aspex_utf8_decode(input + i, bytes - i, &c, &consumed);
      if (status)
        return status;
      status = aspex_utf16_encode(c, output + position, capacity - position, &count);
      if (status)
        return status;
      position += count;
      i += consumed;
    }
  }
  *written = total;
  return AX_OK;
}

ax_status aspex_utf16_to_utf8(const ax_u16* input, ax_u32 units, char* output, ax_u32 capacity,
                              ax_u32* written) {
  if ((!input && units) || (!output && capacity) || !written)
    return AX_E_ARGUMENT;
  ax_u32 total = 0;
  for (ax_u32 i = 0; i < units;) {
    ax_u32 c, consumed;
    ax_status status = aspex_utf16_decode(input + i, units - i, &c, &consumed);
    if (status)
      return status;
    ax_u32 count = utf8_size(c);
    if (total > 0xFFFFFFFFu - count)
      return AX_E_RANGE;
    total += count;
    i += consumed;
  }
  if (output) {
    if (capacity < total)
      return AX_E_RANGE;
    ax_u32 position = 0;
    for (ax_u32 i = 0; i < units;) {
      ax_u32 c, consumed, count;
      ax_status status = aspex_utf16_decode(input + i, units - i, &c, &consumed);
      if (status)
        return status;
      status = aspex_utf8_encode(c, output + position, capacity - position, &count);
      if (status)
        return status;
      position += count;
      i += consumed;
    }
  }
  *written = total;
  return AX_OK;
}
