#include "ax_archive_binding.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static void put32(uint8_t* p, uint32_t value) {
  for (uint32_t i = 0; i < 4; ++i)
    p[i] = (uint8_t)(value >> (i * 8u));
}
static void copy(void* output, const void* input, uint32_t bytes) {
  uint8_t* out = output;
  const uint8_t* in = input;
  for (uint32_t i = 0; i < bytes; ++i)
    out[i] = in[i];
}
static uint8_t identity[1152], opened[1130], encoded[224];
static uint32_t identity_bytes, open_bytes;
static struct ax_archive_binding_snapshot fixture(uint32_t drive, uint32_t size) {
  struct ax_archive_binding_snapshot s = {
      .thread = 0xa3c4,
      .fs_pointer = 0x1f84c,
      .fs_magic = 0x4d555445,
      .fs_count = 1,
      .fs_owner = 0xa3c4,
      .table = AX_ARCHIVE_BINDING_TABLE,
      .count = AX_ARCHIVE_BINDING_HANDLES,
      .address = AX_ARCHIVE_BINDING_TABLE + 44,
      .directory = 0,
      .descriptor = 1,
      .slot = {.index = 0, .role = 1, .token_low = 0x1234, .token_high = drive << 12}};
  copy(s.slot.raw, "EXAMPLE DAT", 11);
  s.slot.raw[11] = 0x20;
  s.slot.raw[26] = size ? 2 : 0;
  put32(s.slot.raw + 28, size);
  uint8_t entry[40] = {0};
  entry[0] = 0x20;
  put32(entry + 4, size);
  put32(entry + 12, 1);
  copy(entry + 16, "EXAMPLE.DAT", 11);
  put32(entry + 32, s.slot.token_low);
  put32(entry + 36, s.slot.token_high);
  assert(ax_archive_v2_identity_encode(7, entry, &s.slot, 1, 1, identity, sizeof identity,
                                       &identity_bytes) == 0);
  struct ax_archive_v2_identity id;
  assert(ax_archive_v2_identity_decode(identity, identity_bytes, &id) == 0);
  struct ax_archive_v2_open o = {.alias_attempted = 1, .alias_result = 1, .selected_kind = 2};
  assert(ax_archive_v2_open_encode(&id, &o, opened, sizeof opened, &open_bytes) == 0);
  s.handle[0] = s.handle[2] = 1;
  s.handle[1] = (uint8_t)drive;
  put32(s.handle + 4, size ? 2 : 0);
  put32(s.handle + 12, size ? 2 : 0);
  put32(s.handle + 28, s.slot.token_low);
  put32(s.handle + 40, size);
  return s;
}
static void rejected(const struct ax_archive_binding_snapshot* s) {
  uint8_t before[224];
  copy(before, encoded, sizeof before);
  uint32_t written = 123;
  assert(ax_archive_binding_encode(identity, identity_bytes, opened, open_bytes, s, encoded,
                                   sizeof encoded, &written) < 0);
  assert(!written && !memcmp(encoded, before, sizeof before));
}
static void valid_and_adversarial(void) {
  for (uint32_t drive = 0; drive < 2; ++drive)
    for (uint32_t size = 0; size < 2; ++size) {
      struct ax_archive_binding_snapshot s = fixture(drive, size), decoded = {0};
      uint32_t written;
      assert(ax_archive_binding_encode(identity, identity_bytes, opened, open_bytes, &s, encoded,
                                       sizeof encoded, &written) == 0 &&
             written == 224);
      assert(ax_archive_binding_decode(encoded, 224, identity, identity_bytes, opened, open_bytes,
                                       0, &decoded) == 0);
      assert(!memcmp(&s, &decoded, sizeof s));
      const uint32_t handle_fields[] = {0, 1, 2, 4, 8, 12, 20, 28, 32, 40};
      for (uint32_t i = 0; i < sizeof handle_fields / sizeof handle_fields[0]; ++i) {
        struct ax_archive_binding_snapshot other = s;
        other.handle[handle_fields[i]] ^= 1;
        rejected(&other);
      }
      struct ax_archive_binding_snapshot other = s;
      other.handle[1] = 128;
      rejected(&other);
      other = s;
      put32(other.handle + 32, 4096);
      rejected(&other);
      other = s;
      other.descriptor = 0;
      rejected(&other);
      other = s;
      other.directory = AX_ARCHIVE_BINDING_HANDLES;
      rejected(&other);
      other = s;
      other.count = 4097;
      rejected(&other);
      other = s;
      other.table = 0x3fffffcu;
      rejected(&other);
      other = s;
      other.table = 0xfffffffcu;
      rejected(&other);
      other = s;
      other.table += 4;
      other.address += 4;
      rejected(&other);
      other = s;
      other.count -= 1;
      rejected(&other);
      other = s;
      other.address += 44;
      rejected(&other);
      other = s;
      other.fs_count = 2;
      rejected(&other);
      other = s;
      other.fs_owner += 4;
      rejected(&other);
      other = s;
      other.slot.token_low += 1;
      rejected(&other);
      other = s;
      other.slot.raw[12] ^= 1;
      rejected(&other);
      other = s;
      other.slot.index += 1;
      rejected(&other);
      other = s;
      other.handle[2] = 3;
      rejected(&other);
      /* A different slot with equal size/cluster is still rejected. */
      other = s;
      put32(other.handle + 28, s.slot.token_low + 1);
      rejected(&other);
      const uint32_t wire_fields[] = {0,  8,  12, 16, 20, 24, 28, 32,  40,  44,  48, 52,
                                      56, 60, 64, 68, 72, 76, 80, 112, 156, 160, 192};
      for (uint32_t i = 0; i < sizeof wire_fields / sizeof wire_fields[0]; ++i) {
        encoded[wire_fields[i]] ^= 1;
        decoded = s;
        assert(ax_archive_binding_decode(encoded, 224, identity, identity_bytes, opened, open_bytes,
                                         0, &decoded) < 0);
        assert(!memcmp(&s, &decoded, sizeof s));
        encoded[wire_fields[i]] ^= 1;
      }
      assert(ax_archive_binding_decode(encoded, 223, identity, identity_bytes, opened, open_bytes,
                                       0, &decoded) < 0);
      opened[open_bytes - 2] ^= 1;
      rejected(&s);
    }
}
int main(void) {
  valid_and_adversarial();
  puts("Original read-only handle binding rejects redirected and stale identities");
  return 0;
}
