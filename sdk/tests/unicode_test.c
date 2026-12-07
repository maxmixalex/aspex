#include "aspex_unicode.h"
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define MARKER 0xA5A5A5A5u
struct vector {
  ax_u32 scalar, bytes;
  ax_u8 utf8[4];
  ax_u32 units;
  ax_u16 utf16[2];
};
/* Independent boundary vectors from the encoding definitions in RFC 3629
 * section 4 and Unicode 17.0 chapter 3, D91/D92; no upstream code copied. */
static const struct vector vectors[] = {
    {0, 1, {0}, 1, {0}},
    {0x7F, 1, {0x7F}, 1, {0x7F}},
    {0x80, 2, {0xC2, 0x80}, 1, {0x80}},
    {0xE9, 2, {0xC3, 0xA9}, 1, {0xE9}},
    {0x7FF, 2, {0xDF, 0xBF}, 1, {0x7FF}},
    {0x800, 3, {0xE0, 0xA0, 0x80}, 1, {0x800}},
    {0x4E2D, 3, {0xE4, 0xB8, 0xAD}, 1, {0x4E2D}},
    {0xD7FF, 3, {0xED, 0x9F, 0xBF}, 1, {0xD7FF}},
    {0xE000, 3, {0xEE, 0x80, 0x80}, 1, {0xE000}},
    {0xFEFF, 3, {0xEF, 0xBB, 0xBF}, 1, {0xFEFF}},
    {0xFFFE, 3, {0xEF, 0xBF, 0xBE}, 1, {0xFFFE}},
    {0xFFFF, 3, {0xEF, 0xBF, 0xBF}, 1, {0xFFFF}},
    {0x10000, 4, {0xF0, 0x90, 0x80, 0x80}, 2, {0xD800, 0xDC00}},
    {0x10302, 4, {0xF0, 0x90, 0x8C, 0x82}, 2, {0xD800, 0xDF02}},
    {0x1F600, 4, {0xF0, 0x9F, 0x98, 0x80}, 2, {0xD83D, 0xDE00}},
    {0x10FFFF, 4, {0xF4, 0x8F, 0xBF, 0xBF}, 2, {0xDBFF, 0xDFFF}}};

/* The callers use complete array sizes or the exact malloc extent. The
 * host libc does not provide the optional Annex K functions. */
static void fill_marker(void* buffer, size_t bytes) {
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(buffer, 0xA5, bytes);
}
static void copy_bytes(void* output, const void* input, size_t bytes) {
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(output, input, bytes);
}

static void marked(const void* buffer, size_t bytes) {
  const ax_u8* p = buffer;
  for (size_t i = 0; i < bytes; ++i)
    assert(p[i] == 0xA5);
}

static void check_vectors(void) {
  for (size_t i = 0; i < sizeof(vectors) / sizeof(*vectors); ++i) {
    const struct vector* v = vectors + i;
    char u8[5];
    ax_u16 u16[3];
    ax_u32 scalar = MARKER, consumed = MARKER, count = MARKER;
    assert(aspex_utf8_decode((const char*)v->utf8, v->bytes, &scalar, &consumed) == AX_OK);
    assert(scalar == v->scalar && consumed == v->bytes);
    scalar = consumed = MARKER;
    assert(aspex_utf16_decode(v->utf16, v->units, &scalar, &consumed) == AX_OK);
    assert(scalar == v->scalar && consumed == v->units);
    assert(aspex_utf8_encode(v->scalar, NULL, 0, &count) == AX_OK && count == v->bytes);
    assert(aspex_utf16_encode(v->scalar, NULL, 0, &count) == AX_OK && count == v->units);
    fill_marker(u8, sizeof(u8));
    fill_marker(u16, sizeof(u16));
    assert(aspex_utf8_encode(v->scalar, u8, v->bytes, &count) == AX_OK && count == v->bytes);
    assert(!memcmp(u8, v->utf8, count));
    marked(u8 + count, sizeof(u8) - count);
    assert(aspex_utf16_encode(v->scalar, u16, v->units, &count) == AX_OK && count == v->units);
    assert(!memcmp(u16, v->utf16, count * sizeof(*u16)));
    marked(u16 + count, sizeof(u16) - count * sizeof(*u16));
    for (ax_u32 cap = 0; cap < v->bytes; ++cap) {
      fill_marker(u8, sizeof(u8));
      count = MARKER;
      assert(aspex_utf8_encode(v->scalar, u8, cap, &count) == AX_E_RANGE);
      assert(count == MARKER);
      marked(u8, sizeof(u8));
    }
    for (ax_u32 cap = 0; cap < v->units; ++cap) {
      fill_marker(u16, sizeof(u16));
      count = MARKER;
      assert(aspex_utf16_encode(v->scalar, u16, cap, &count) == AX_E_RANGE);
      assert(count == MARKER);
      marked(u16, sizeof(u16));
    }
    /* Exact allocations make any read beyond each supplied prefix visible
     * to ASan; the byte/code unit after a valid scalar is never required. */
    for (ax_u32 n = 0; n <= v->bytes; ++n) {
      char* prefix = malloc(n ? n : 1u);
      assert(prefix);
      copy_bytes(prefix, v->utf8, n);
      scalar = consumed = MARKER;
      ax_status status = aspex_utf8_decode(prefix, n, &scalar, &consumed);
      assert(status == (n == v->bytes ? AX_OK : AX_E_ARGUMENT));
      if (status)
        assert(scalar == MARKER && consumed == MARKER);
      free(prefix);
    }
    for (ax_u32 n = 0; n <= v->units; ++n) {
      ax_u16* prefix = malloc((n ? n : 1u) * sizeof(*prefix));
      assert(prefix);
      copy_bytes(prefix, v->utf16, n * sizeof(*prefix));
      scalar = consumed = MARKER;
      ax_status status = aspex_utf16_decode(prefix, n, &scalar, &consumed);
      assert(status == (n == v->units ? AX_OK : AX_E_ARGUMENT));
      if (status)
        assert(scalar == MARKER && consumed == MARKER);
      free(prefix);
    }
  }
}

static void bad_utf8(const ax_u8* input, ax_u32 bytes) {
  char* exact = malloc(bytes);
  assert(exact);
  copy_bytes(exact, input, bytes);
  ax_u32 scalar = MARKER, consumed = MARKER, written = MARKER;
  ax_u16 output[8];
  fill_marker(output, sizeof(output));
  assert(aspex_utf8_decode(exact, bytes, &scalar, &consumed) == AX_E_ARGUMENT);
  assert(scalar == MARKER && consumed == MARKER);
  assert(aspex_utf8_to_utf16(exact, bytes, output, 8, &written) == AX_E_ARGUMENT);
  assert(written == MARKER);
  marked(output, sizeof(output));
  assert(aspex_utf8_to_utf16(exact, bytes, NULL, 0, &written) == AX_E_ARGUMENT);
  assert(written == MARKER);
  free(exact);
}

static void check_malformed(void) {
  static const struct {
    ax_u32 bytes;
    ax_u8 data[6];
  } bad[] = {{2, {0xC0, 0x80}},
             {2, {0xC1, 0xBF}},
             {2, {0xC2, 0x7F}},
             {3, {0xE0, 0x9F, 0xBF}},
             {3, {0xE1, 0x80, 0x7F}},
             {3, {0xED, 0xA0, 0x80}},
             {3, {0xED, 0xBF, 0xBF}},
             {4, {0xF0, 0x8F, 0xBF, 0xBF}},
             {4, {0xF1, 0x80, 0x80, 0xC0}},
             {4, {0xF4, 0x90, 0x80, 0x80}},
             {4, {0xF5, 0x80, 0x80, 0x80}},
             {5, {0xF8, 0x88, 0x80, 0x80, 0x80}},
             {6, {0xFC, 0x84, 0x80, 0x80, 0x80, 0x80}},
             {6, {0xED, 0xA0, 0x80, 0xED, 0xB0, 0x80}}};
  for (size_t i = 0; i < sizeof(bad) / sizeof(*bad); ++i)
    bad_utf8(bad[i].data, bad[i].bytes);
  for (ax_u32 byte = 0x80; byte <= 0xFF; ++byte) {
    ax_u8 single = (ax_u8)byte;
    bad_utf8(&single, 1);
  }
  for (ax_u32 surrogate = 0xD800; surrogate <= 0xDFFF; ++surrogate) {
    ax_u16* exact = malloc(sizeof(*exact));
    assert(exact);
    *exact = (ax_u16)surrogate;
    ax_u32 scalar = MARKER, consumed = MARKER, written = MARKER;
    char output[8];
    fill_marker(output, sizeof(output));
    assert(aspex_utf16_decode(exact, 1, &scalar, &consumed) == AX_E_ARGUMENT);
    assert(scalar == MARKER && consumed == MARKER);
    assert(aspex_utf16_to_utf8(exact, 1, output, sizeof(output), &written) == AX_E_ARGUMENT);
    assert(written == MARKER);
    marked(output, sizeof(output));
    assert(aspex_utf16_to_utf8(exact, 1, NULL, 0, &written) == AX_E_ARGUMENT);
    assert(written == MARKER);
    free(exact);
  }
  const ax_u16 bad_pairs[][2] = {{0xD800, 0},      {0xDBFF, 0xD7FF}, {0xD800, 0xD800},
                                 {0xDBFF, 0xE000}, {0xDC00, 0xD800}, {0xDFFF, 0xDFFF}};
  for (size_t i = 0; i < sizeof(bad_pairs) / sizeof(*bad_pairs); ++i) {
    ax_u32 scalar = MARKER, consumed = MARKER;
    assert(aspex_utf16_decode(bad_pairs[i], 2, &scalar, &consumed) == AX_E_ARGUMENT);
    assert(scalar == MARKER && consumed == MARKER);
  }
}

static void check_conversion(void) {
  const ax_u8 text8[] = {0,    0xEF, 0xBB, 0xBF, 'A',  0xC3, 0xA9, 0xE4, 0xB8,
                         0xAD, 0xF0, 0x9F, 0x98, 0x80, 0xEF, 0xBF, 0xBF};
  const ax_u16 text16[] = {0, 0xFEFF, 'A', 0xE9, 0x4E2D, 0xD83D, 0xDE00, 0xFFFF};
  char output8[20];
  ax_u16 output16[10];
  ax_u32 written = MARKER;
  const ax_u32 bytes = sizeof(text8), units = sizeof(text16) / sizeof(*text16);
  assert(aspex_utf8_to_utf16((const char*)text8, bytes, NULL, 0, &written) == AX_OK);
  assert(written == units);
  assert(aspex_utf16_to_utf8(text16, units, NULL, 0, &written) == AX_OK && written == bytes);
  for (ax_u32 cap = 0; cap <= units; ++cap) {
    fill_marker(output16, sizeof(output16));
    written = MARKER;
    ax_status status = aspex_utf8_to_utf16((const char*)text8, bytes, output16, cap, &written);
    assert(status == (cap == units ? AX_OK : AX_E_RANGE));
    if (status) {
      assert(written == MARKER);
      marked(output16, sizeof(output16));
    } else {
      assert(written == units && !memcmp(output16, text16, sizeof(text16)));
      marked(output16 + units, sizeof(output16) - sizeof(text16));
    }
  }
  for (ax_u32 cap = 0; cap <= bytes; ++cap) {
    fill_marker(output8, sizeof(output8));
    written = MARKER;
    ax_status status = aspex_utf16_to_utf8(text16, units, output8, cap, &written);
    assert(status == (cap == bytes ? AX_OK : AX_E_RANGE));
    if (status) {
      assert(written == MARKER);
      marked(output8, sizeof(output8));
    } else {
      assert(written == bytes && !memcmp(output8, text8, bytes));
      marked(output8 + bytes, sizeof(output8) - bytes);
    }
  }
  /* Valid prefix, invalid suffix: scalar decode succeeds, whole-string
   * conversion rejects without exposing a partially converted prefix. */
  const char suffix8[] = {'A', (char)0x80};
  const ax_u16 suffix16[] = {'A', 0xD800};
  ax_u32 scalar, consumed;
  assert(aspex_utf8_decode(suffix8, 2, &scalar, &consumed) == AX_OK);
  assert(scalar == 'A' && consumed == 1);
  assert(aspex_utf16_decode(suffix16, 2, &scalar, &consumed) == AX_OK);
  assert(scalar == 'A' && consumed == 1);
  fill_marker(output8, sizeof(output8));
  fill_marker(output16, sizeof(output16));
  written = MARKER;
  assert(aspex_utf8_to_utf16(suffix8, 2, output16, 10, &written) == AX_E_ARGUMENT);
  assert(written == MARKER);
  marked(output16, sizeof(output16));
  assert(aspex_utf16_to_utf8(suffix16, 2, output8, 20, &written) == AX_E_ARGUMENT);
  assert(written == MARKER);
  marked(output8, sizeof(output8));
}

static void check_arguments(void) {
  char u8[4];
  ax_u16 u16[2];
  ax_u32 scalar = MARKER, count = MARKER;
  const ax_u16 zero = 0;
  assert(aspex_utf8_decode(NULL, 1, &scalar, &count) == AX_E_ARGUMENT);
  assert(aspex_utf8_decode("", 0, &scalar, &count) == AX_E_ARGUMENT);
  assert(aspex_utf8_decode("A", 1, NULL, &count) == AX_E_ARGUMENT);
  assert(aspex_utf8_decode("A", 1, &scalar, NULL) == AX_E_ARGUMENT);
  assert(aspex_utf16_decode(NULL, 1, &scalar, &count) == AX_E_ARGUMENT);
  assert(aspex_utf16_decode(&zero, 0, &scalar, &count) == AX_E_ARGUMENT);
  assert(aspex_utf16_decode(&zero, 1, NULL, &count) == AX_E_ARGUMENT);
  assert(aspex_utf16_decode(&zero, 1, &scalar, NULL) == AX_E_ARGUMENT);
  assert(scalar == MARKER && count == MARKER);
  fill_marker(u8, sizeof(u8));
  fill_marker(u16, sizeof(u16));
  const ax_u32 invalid[] = {0xD800, 0xDBFF, 0xDC00, 0xDFFF, 0x110000, 0xFFFFFFFF};
  for (size_t i = 0; i < sizeof(invalid) / sizeof(*invalid); ++i) {
    assert(aspex_utf8_encode(invalid[i], u8, 4, &count) == AX_E_ARGUMENT);
    assert(aspex_utf16_encode(invalid[i], u16, 2, &count) == AX_E_ARGUMENT);
    assert(count == MARKER);
  }
  assert(aspex_utf8_encode(0, u8, 4, NULL) == AX_E_ARGUMENT);
  assert(aspex_utf16_encode(0, u16, 2, NULL) == AX_E_ARGUMENT);
  assert(aspex_utf8_encode(0, NULL, 1, &count) == AX_E_ARGUMENT);
  assert(aspex_utf16_encode(0, NULL, 1, &count) == AX_E_ARGUMENT);
  assert(aspex_utf8_to_utf16(NULL, 1, u16, 2, &count) == AX_E_ARGUMENT);
  assert(aspex_utf16_to_utf8(NULL, 1, u8, 4, &count) == AX_E_ARGUMENT);
  assert(aspex_utf8_to_utf16("A", 1, NULL, 1, &count) == AX_E_ARGUMENT);
  assert(aspex_utf16_to_utf8(&zero, 1, NULL, 1, &count) == AX_E_ARGUMENT);
  assert(aspex_utf8_to_utf16("A", 1, u16, 2, NULL) == AX_E_ARGUMENT);
  assert(aspex_utf16_to_utf8(&zero, 1, u8, 4, NULL) == AX_E_ARGUMENT);
  assert(count == MARKER);
  marked(u8, sizeof(u8));
  marked(u16, sizeof(u16));
  assert(aspex_utf8_to_utf16(NULL, 0, NULL, 0, &count) == AX_OK && count == 0);
  assert(aspex_utf16_to_utf8(NULL, 0, NULL, 0, &count) == AX_OK && count == 0);
  assert(aspex_utf8_to_utf16(NULL, 0, u16, 0, &count) == AX_OK && count == 0);
  assert(aspex_utf16_to_utf8(NULL, 0, u8, 0, &count) == AX_OK && count == 0);
  marked(u8, sizeof(u8));
  marked(u16, sizeof(u16));
}

static uint64_t hash_byte(uint64_t hash, ax_u8 byte) {
  return (hash ^ byte) * UINT64_C(0x100000001B3);
}

static void check_all_scalars(void) {
  uint64_t hash8 = UINT64_C(0xCBF29CE484222325), hash16 = hash8;
  ax_u32 scalars = 0;
  for (ax_u32 scalar = 0; scalar <= 0x10FFFF; ++scalar) {
    char u8[4], back8[4];
    ax_u16 u16[2], back16[2];
    ax_u32 bytes = MARKER, units = MARKER, decoded = MARKER, consumed = MARKER, count;
    if (scalar >= 0xD800 && scalar <= 0xDFFF) {
      assert(aspex_utf8_encode(scalar, u8, 4, &bytes) == AX_E_ARGUMENT && bytes == MARKER);
      assert(aspex_utf16_encode(scalar, u16, 2, &units) == AX_E_ARGUMENT && units == MARKER);
      continue;
    }
    assert(aspex_utf8_encode(scalar, u8, 4, &bytes) == AX_OK);
    assert(aspex_utf16_encode(scalar, u16, 2, &units) == AX_OK);
    assert(bytes >= 1 && bytes <= sizeof(u8));
    assert(units >= 1 && units <= sizeof(u16) / sizeof(*u16));
    assert(aspex_utf8_decode(u8, bytes, &decoded, &consumed) == AX_OK);
    assert(decoded == scalar && consumed == bytes);
    assert(aspex_utf16_decode(u16, units, &decoded, &consumed) == AX_OK);
    assert(decoded == scalar && consumed == units);
    assert(aspex_utf8_to_utf16(u8, bytes, back16, 2, &count) == AX_OK && count == units);
    assert(!memcmp(u16, back16, units * sizeof(*u16)));
    assert(aspex_utf16_to_utf8(u16, units, back8, 4, &count) == AX_OK && count == bytes);
    assert(!memcmp(u8, back8, bytes));
    for (ax_u32 i = 0; i < bytes; ++i)
      hash8 = hash_byte(hash8, (ax_u8)u8[i]);
    for (ax_u32 i = 0; i < units; ++i) {
      hash16 = hash_byte(hash16, (ax_u8)u16[i]);
      hash16 = hash_byte(hash16, (ax_u8)(u16[i] >> 8));
    }
    ++scalars;
  }
  /* Independent oracle: Python's strict str.encode('utf-8'/'utf-16le')
   * for chr(0)..chr(0x10ffff), excluding surrogate scalar values; apply
   * FNV-1a-64 to the concatenated bytes. These are test checksums only. */
  assert(scalars == 1112064u);
  assert(hash8 == UINT64_C(0x957CC0987E6013E5));
  assert(hash16 == UINT64_C(0x6A25A430597EC325));
}

int main(void) {
  check_vectors();
  check_malformed();
  check_conversion();
  check_arguments();
  check_all_scalars();
  puts("Unicode contracts passed: 1112064 scalars and bounded error cases");
  return 0;
}
