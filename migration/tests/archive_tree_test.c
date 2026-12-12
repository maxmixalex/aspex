#include "ax_archive_tree.h"
#include "aspex_boot.h"
#include <assert.h>
#include <stdio.h>

static void put(uint8_t* p, uint32_t v) {
  for (uint32_t i = 0; i < 4; ++i)
    p[i] = (uint8_t)(v >> (8u * i));
}
static void copy(void* out, const void* in, uint32_t n) {
  uint8_t* a = out;
  const uint8_t* b = in;
  for (uint32_t i = 0; i < n; ++i)
    a[i] = b[i];
}
static void print_hex(const char* name, const void* data, uint32_t n) {
  const uint8_t* p = data;
  printf("%s ", name);
  for (uint32_t i = 0; i < n; ++i)
    printf("%02x", p[i]);
  puts("");
}
static struct ax_archive_directory_snapshot snapshot(uint32_t first, uint32_t parent) {
  struct ax_archive_directory_snapshot s = {.phase = 4,
                                            .revision = AX_BOOT_REVISION,
                                            .thread = 0xa3c4,
                                            .fs_owner = 0xa3c4,
                                            .first_cluster = first,
                                            .parent_cluster = parent};
  s.handle[0] = 1;
  put(s.handle + 4, first);
  if (first)
    for (uint32_t i = 0; i < 2; ++i) {
      struct ax_archive_v2_slot* d = s.dots + i;
      d->index = i;
      d->role = 1;
      d->token_low = 16 + i;
      d->token_high = 64;
      for (uint32_t j = 0; j < 11; ++j)
        d->raw[j] = ' ';
      d->raw[0] = '.';
      if (i)
        d->raw[1] = '.';
      d->raw[11] = 0x10;
      uint32_t c = i ? parent : first;
      d->raw[26] = (uint8_t)c;
      d->raw[27] = (uint8_t)(c >> 8);
    }
  return s;
}
int main(void) {
  uint8_t root_wire[320], child_wire[320], identity_wire[1152], end_wire[144], raw[4][44] = {{0}};
  uint32_t written = 0, identity_bytes = 0;
  struct ax_archive_tree_scope root, child, rejected;
  struct ax_archive_directory_snapshot root_snapshot = snapshot(0, 0),
                                       child_snapshot = snapshot(111, 0);
  uint8_t handle[44] = {1, 0, 0x11};
  assert(!ax_archive_tree_scope_encode(0, 0, 0, &root_snapshot, 2, handle, root_wire,
                                       sizeof root_wire, &written));
  assert(written == 320);
  assert(!ax_archive_tree_scope_decode(root_wire, 320, 0, 0, 0, &root));
  uint8_t entry[40] = {0x10};
  put(entry + 12, 3);
  copy(entry + 16, "RECYCLER", 8);
  put(entry + 32, 22);
  put(entry + 36, 64);
  struct ax_archive_v2_slot slots[2] = {{.index = 2, .role = 1, .token_low = 22, .token_high = 64},
                                        {.index = 1, .role = 3, .token_low = 21, .token_high = 64}};
  copy(slots[0].raw, "RECYCLER   ", 11);
  slots[0].raw[11] = 0x10;
  slots[0].raw[26] = 111;
  assert(!ax_archive_directory_identity_encode(0, entry, slots, 2, 2, identity_wire,
                                               sizeof identity_wire, &identity_bytes));
  put(handle + 4, 111);
  assert(!ax_archive_tree_scope_encode(&root, identity_wire, identity_bytes, &child_snapshot, 3,
                                       handle, child_wire, sizeof child_wire, &written));
  assert(
      !ax_archive_tree_scope_decode(child_wire, 320, &root, identity_wire, identity_bytes, &child));
  for (uint32_t i = 0; i < 4; ++i) {
    put(raw[i], i);
    put(raw[i] + 4, 16 + i);
    put(raw[i] + 8, 64);
    if (i < 2)
      copy(raw[i] + 12, child_snapshot.dots[i].raw, 32);
  }
  copy(raw[2] + 12, "DESKTOP INI", 11);
  raw[2][23] = 0x20;
  raw[2][38] = 112;
  put(raw[2] + 40, 7);
  struct ax_archive_tree_digest before, after, unfinished;
  ax_archive_tree_digest_begin(&before, &child);
  ax_archive_tree_digest_begin(&after, &child);
  for (uint32_t i = 0; i < 4; ++i) {
    assert(!ax_archive_tree_digest_add(&before, &child, raw[i], 44));
    assert(!ax_archive_tree_digest_add(&after, &child, raw[i], 44));
  }
  uint8_t digest[32];
  assert(!ax_archive_tree_digest_end(&before, digest));
  assert(before.members == 1 && before.count == 4 && before.ended);
  assert(ax_archive_tree_digest_add(&before, &child, raw[3], 44));
  assert(!ax_archive_tree_end_encode(&child, 1, 2, &before, &after, end_wire, sizeof end_wire,
                                     &written));
  assert(!ax_archive_tree_end_decode(end_wire, 144, &child, 1, 2, &before, &after));
  assert(ax_archive_tree_end_decode(end_wire, 144, &child, 2, 2, &before, &after));
  ax_archive_tree_digest_begin(&unfinished, &child);
  assert(ax_archive_tree_digest_end(&unfinished, digest));
  assert(ax_archive_tree_digest_add(&unfinished, &child, raw[1], 44));
  uint8_t saved[320];
  copy(saved, child_wire, 320);
  const uint32_t offsets[] = {0,   8,   12,  16,  20,  24,  28,  32,  36,  40,  72,  104, 108, 112,
                              116, 120, 124, 128, 132, 172, 188, 220, 236, 268, 272, 312, 316};
  for (uint32_t i = 0; i < sizeof offsets / sizeof offsets[0]; ++i) {
    child_wire[offsets[i]] ^= 0x80;
    assert(ax_archive_tree_scope_decode(child_wire, 320, &root, identity_wire, identity_bytes,
                                        &rejected));
    copy(child_wire, saved, 320);
  }
  /* A matching scope self-claim cannot substitute a different raw directory cluster. */
  identity_wire[112 + 26] ^= 1;
  assert(ax_archive_tree_scope_decode(child_wire, 320, &root, identity_wire, identity_bytes,
                                      &rejected));
  identity_wire[112 + 26] ^= 1;
  raw[3][12] = 0xE5;
  ax_archive_tree_digest_begin(&after, &child);
  for (uint32_t i = 0; i < 4; ++i)
    assert(!ax_archive_tree_digest_add(&after, &child, raw[i], 44));
  assert(ax_archive_tree_end_decode(end_wire, 144, &child, 1, 2, &before, &after));
  raw[3][12] = 0;
  print_hex("root", root_wire, 320);
  print_hex("identity", identity_wire, identity_bytes);
  print_hex("child", child_wire, 320);
  print_hex("end", end_wire, 144);
  for (uint32_t i = 0; i < 4; ++i)
    print_hex("raw", raw[i], 44);
  return 0;
}
