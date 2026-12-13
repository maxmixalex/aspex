#include "ax_archive_v2.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void fill(void* destination, uint8_t value, size_t bytes) {
  uint8_t* p = destination;
  for (size_t i = 0; i < bytes; ++i)
    p[i] = value;
}
static void copy(void* destination, const void* source, size_t bytes) {
  uint8_t* out = destination;
  const uint8_t* in = source;
  for (size_t i = 0; i < bytes; ++i)
    out[i] = in[i];
}
static void put32(uint8_t* p, uint32_t value) {
  for (uint32_t i = 0; i < 4; ++i)
    p[i] = (uint8_t)(value >> (8u * i));
}
static void put16(uint8_t* p, uint32_t value) {
  p[0] = (uint8_t)value;
  p[1] = (uint8_t)(value >> 8);
}
static const uint8_t positions[] = {1, 3, 5, 7, 9, 14, 16, 18, 20, 22, 24, 28, 30};
static struct ax_archive_v2_slot slots[22];
static uint8_t original_entry[40];

static uint32_t fixture(uint32_t units, uint32_t outer) {
  fill(slots, 0, sizeof slots);
  uint32_t lfn = (units + 12u) / 13u, count = 1u + lfn + outer;
  assert(lfn <= 20u && outer <= 1u);
  copy(slots[0].raw, "ASPEX   HPA", 11);
  slots[0].raw[11] = 0x20;
  put32(slots[0].raw + 28, 30);
  slots[0].role = 1;
  uint8_t checksum = ax_archive_v2_lfn_checksum(slots[0].raw);
  for (uint32_t i = 0; i < lfn; ++i) {
    uint8_t* raw = slots[i + 1u].raw;
    slots[i + 1u].role = 2;
    raw[0] = (uint8_t)(i + 1u + (i + 1u == lfn ? 0x40u : 0u));
    raw[11] = 15;
    raw[13] = checksum;
    for (uint32_t j = 0; j < 13; ++j) {
      uint32_t at = i * 13u + j;
      put16(raw + positions[j], at < units ? 0xeeeeu : at == units ? 0u : 0xffffu);
    }
  }
  if (outer) {
    slots[count - 1u].role = 3;
    slots[count - 1u].raw[0] = 0xe5;
  }
  for (uint32_t i = 0; i < count; ++i) {
    slots[i].index = count - 1u - i;
    slots[i].token_low = 100u + i;
    slots[i].token_high = i * 32u;
  }
  fill(original_entry, 0, sizeof original_entry);
  original_entry[0] = 0x20;
  original_entry[1] = 0xa5; /* opaque padding remains part of the identity hash */
  original_entry[8] = 0x5a; /* unassigned word is not interpreted */
  put32(original_entry + 4, 30);
  put32(original_entry + 12, slots[0].index + 1u);
  copy(original_entry + 16, "ASPEX.HPA", 9);
  put32(original_entry + 32, slots[0].token_low);
  put32(original_entry + 36, slots[0].token_high);
  return count;
}
static struct ax_archive_v2_identity identity(uint32_t units, uint32_t outer, uint8_t wire[1152],
                                              uint32_t* bytes) {
  uint32_t count = fixture(units, outer);
  assert(ax_archive_v2_identity_encode(7, original_entry, slots, count, outer ? 2u : 1u, wire, 1152,
                                       bytes) == 0);
  assert(*bytes == 96u + 48u * count);
  struct ax_archive_v2_identity id;
  assert(ax_archive_v2_identity_decode(wire, *bytes, &id) == 0);
  assert(id.ordinal == 7 && id.size == 30 && id.slot_count == count);
  assert(id.long_bytes == units * 2u && id.alias_bytes == 18u);
  assert(id.chain_status == (units ? 2u : 1u));
  assert(id.sfn_slot == count - 1u && id.token_low == 100 && !id.token_high);
  for (uint32_t i = 0; i < units * 2u; ++i)
    assert(id.long_name[i] == 0xeeu);
  return id;
}
static void names(void) {
  uint8_t wire[1152];
  uint32_t bytes;
  const uint32_t lengths[] = {0, 1, 13, 14, 26, 254, 255};
  for (uint32_t i = 0; i < sizeof lengths / sizeof lengths[0]; ++i)
    for (uint32_t outer = 0; outer <= 1; ++outer)
      (void)identity(lengths[i], outer, wire, &bytes);
  fixture(1, 1);
  const uint8_t* parts[21] = {slots[1].raw, slots[2].raw};
  struct ax_archive_v2_names n;
  assert(ax_archive_v2_classify(slots[0].raw, parts, 1, &n) == 0 && n.chain_status == 2);
  slots[1].raw[13] ^= 1;
  assert(ax_archive_v2_classify(slots[0].raw, parts, 1, &n) == 0 && n.chain_status == 3);
  assert(n.reason == AX_ARCHIVE_V2_NAME_HEADER && !n.long_bytes);
  slots[1].raw[13] ^= 1;
  put16(slots[1].raw + positions[2], 0); /* second NUL, not FFFF after terminator */
  assert(ax_archive_v2_classify(slots[0].raw, parts, 1, &n) == 0 && n.chain_status == 3);
  assert(n.reason == AX_ARCHIVE_V2_NAME_PADDING);
  fixture(14, 0);
  put16(slots[1].raw + positions[1], 0);
  for (uint32_t i = 2; i < 13; ++i)
    put16(slots[1].raw + positions[i], 0xffff);
  for (uint32_t i = 0; i < 13; ++i)
    put16(slots[2].raw + positions[i], 0xffff);
  assert(ax_archive_v2_classify(slots[0].raw, parts, 2, &n) == 0 && n.chain_status == 3);
  assert(n.reason == AX_ARCHIVE_V2_NAME_REDUNDANT);
  assert(ax_archive_v2_classify(slots[0].raw, parts, 21, &n) == AX_ARCHIVE_V2_E_RANGE);
  fixture(0, 0);
  slots[0].raw[0] = 5;
  uint8_t alias[30];
  assert(ax_archive_v2_alias(slots[0].raw, alias, &bytes) == 0 && alias[0] == 0xe5);
  slots[0].raw[0] = 0xe5;
  assert(ax_archive_v2_alias(slots[0].raw, alias, &bytes) < 0);
  const uint8_t surrogate[] = {0, 0xd8, 0xee, 0xee};
  const uint8_t forbidden[] = {0x2e, 0, 0x2e, 0};
  assert(ax_archive_v2_component(surrogate, sizeof surrogate));
  assert(!ax_archive_v2_component(forbidden, sizeof forbidden));
  assert(!ax_archive_v2_component(surrogate, 3));
  assert(!ax_archive_v2_component(surrogate, 512));
}
static void joins(void) {
  uint8_t wire[1152], encoded[1130], damaged[1130], scope_wire[67], end[80], seal[64];
  uint32_t bytes, written;
  struct ax_archive_v2_identity id = identity(14, 1, wire, &bytes);
  struct ax_archive_v2_open opened = {.long_attempted = 1, .long_result = 0, .selected_kind = 1};
  assert(ax_archive_v2_open_encode(&id, &opened, encoded, sizeof encoded, &written) == 0);
  struct ax_archive_v2_open decoded;
  assert(ax_archive_v2_open_decode(encoded, written, &id, &decoded) == 0);
  assert(decoded.selected_kind == 1 && decoded.long_result == 0 && !decoded.alias_attempted);
  opened.long_result = -265269236; /* original exact F030500C, signed */
  assert((uint32_t)opened.long_result == AX_ARCHIVE_V2_NOT_FOUND);
  opened.alias_attempted = 1;
  opened.alias_result = 8;
  opened.selected_kind = 2;
  assert(ax_archive_v2_open_encode(&id, &opened, encoded, sizeof encoded, &written) == 0);
  assert(ax_archive_v2_open_decode(encoded, written, &id, &decoded) == 0);
  for (uint32_t i = 0; i < written; ++i) {
    copy(damaged, encoded, written);
    damaged[i] ^= 0x80;
    struct ax_archive_v2_open old = {.long_attempted = 0xaaaaaaaa};
    decoded = old;
    int32_t status = ax_archive_v2_open_decode(damaged, written, &id, &decoded);
    if (status)
      assert(memcmp(&old, &decoded, sizeof old) == 0);
  }
  opened.long_result = -1;
  fill(encoded, 0xa5, sizeof encoded);
  written = 123;
  assert(ax_archive_v2_open_encode(&id, &opened, encoded, sizeof encoded, &written) < 0);
  assert(!written && encoded[0] == 0xa5 && encoded[1129] == 0xa5);
  struct ax_archive_v2_scope scope;
  assert(ax_archive_v2_scope_encode(0, scope_wire, sizeof scope_wire, &written) == 0);
  assert(written == 67 && ax_archive_v2_scope_decode(scope_wire, 67, &scope) == 0);
  assert(ax_archive_v2_end_encode(&scope, 8, id.sfn_slot, end, sizeof end, &written) == 0);
  assert(ax_archive_v2_end_decode(end, 80, &scope, 8, id.sfn_slot) == 0);
  for (uint32_t i = 0; i < 80; ++i) {
    end[i] ^= 1;
    assert(ax_archive_v2_end_decode(end, 80, &scope, 8, id.sfn_slot) < 0);
    end[i] ^= 1;
  }
  assert(ax_archive_v2_seal_encode(&id, 30, 0x12345678, 0, seal, 64, &written) == 0);
  for (uint32_t i = 0; i < 64; ++i) {
    seal[i] ^= 1;
    assert(ax_archive_v2_seal_decode(seal, 64, &id, 30, 0x12345678, 0) < 0);
    seal[i] ^= 1;
  }
  assert(ax_archive_v2_seal_encode(&id, 0, 0, 1, seal, 64, &written) == 0);
  assert(ax_archive_v2_seal_decode(seal, 64, &id, 0, 0, 1) == 0);
  assert(ax_archive_v2_seal_decode(seal, 64, &id, 0, 0, 0) < 0);
  assert(ax_archive_v2_seal_decode(seal, 64, &id, 0, 0, 2) < 0);
  assert(ax_archive_v2_seal_encode(&id, 0, 1, 1, seal, 64, &written) < 0 && !written);
}
static void bounds(void) {
  uint8_t wire[1152];
  uint32_t bytes, written;
  struct ax_archive_v2_identity valid = identity(255, 1, wire, &bytes);
  assert(bytes == sizeof wire);
  uint8_t old[1152];
  fill(old, 0xa5, sizeof old);
  for (uint32_t capacity = 0; capacity < bytes; ++capacity) {
    uint8_t out[1152];
    copy(out, old, sizeof out);
    written = 12;
    assert(ax_archive_v2_identity_encode(7, original_entry, slots, 22, 2, out, capacity,
                                         &written) == AX_ARCHIVE_V2_E_RANGE);
    assert(!written && memcmp(out, old, sizeof out) == 0);
  }
  /* Exact-size allocations let ASan catch reads beyond every truncated record;
   * odd offsets also exercise byte-based, unaligned-safe decoding. */
  uint32_t random = 0x71abc123;
  for (uint32_t n = 0; n < 1200; ++n) {
    uint8_t* allocation = malloc((size_t)n + 1u);
    assert(allocation);
    uint8_t* data = allocation + 1;
    for (uint32_t i = 0; i < n; ++i) {
      random = random * 1664525u + 1013904223u;
      data[i] = i < bytes ? wire[i] : (uint8_t)(random >> 24);
    }
    struct ax_archive_v2_identity result = valid;
    int32_t status = ax_archive_v2_identity_decode(data, n, &result);
    if (status)
      assert(memcmp(&result, &valid, sizeof valid) == 0);
    struct ax_archive_v2_open opened;
    struct ax_archive_v2_scope scope = {.descriptor = 0};
    (void)ax_archive_v2_open_decode(data, n, &valid, &opened);
    (void)ax_archive_v2_scope_decode(data, n, &scope);
    (void)ax_archive_v2_end_decode(data, n, &scope, 8, valid.sfn_slot);
    (void)ax_archive_v2_seal_decode(data, n, &valid, 30, 0, 0);
    free(allocation);
  }
  for (uint32_t at = 0; at < bytes; ++at) {
    uint8_t changed[1152];
    copy(changed, wire, bytes);
    changed[at] ^= 0x80;
    struct ax_archive_v2_identity output = valid;
    if (ax_archive_v2_identity_decode(changed, bytes, &output))
      assert(memcmp(&output, &valid, sizeof valid) == 0);
  }
  assert(ax_archive_v2_identity_decode(0, bytes, &valid) == AX_ARCHIVE_V2_E_ARGUMENT);
  assert(ax_archive_v2_identity_decode(wire, 0xffffffffu, &valid) == AX_ARCHIVE_V2_E_RANGE);
  valid.long_bytes = 0xffffffffu;
  struct ax_archive_v2_open opened;
  assert(ax_archive_v2_open_decode(wire, bytes, &valid, &opened) == AX_ARCHIVE_V2_E_ARGUMENT);
}
int main(void) {
  names();
  joins();
  bounds();
  puts("archive-v2 C codecs: names, bindings, failure atomicity and exact-extent ASan checks PASS");
  return 0;
}
