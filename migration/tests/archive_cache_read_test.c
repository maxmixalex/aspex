#include "ax_archive_cache_read.h"
#include "stock_profile.h"
#include "ax_archive_binding.h"
#include <stdio.h>

static struct ax_archive_directory_state scope;
static struct ax_archive_cache_state cache;
static uint32_t fault, acquired, released, copied, selected = 1, sector_seen;
static uint8_t payload[32];
static uint32_t failures;
#define CHECK(x)                                                                                   \
  do {                                                                                             \
    if (!(x)) {                                                                                    \
      fputs("cache check failed: " #x "\n", stderr);                                               \
      ++failures;                                                                                  \
    }                                                                                              \
  } while (0)

int32_t ax_archive_directory_native_state(struct ax_archive_directory_state* s) {
  *s = scope;
  return 0;
}
int32_t ax_archive_directory_native_cwd(const char* path) {
  (void)path;
  return -1;
}
int32_t ax_archive_directory_native_first(void* entry) {
  (void)entry;
  return -1;
}
int32_t ax_archive_directory_native_close(int32_t descriptor) {
  (void)descriptor;
  return -1;
}
int32_t ax_archive_directory_native_slot(int32_t descriptor, uint32_t index,
                                         struct ax_archive_v2_slot* out) {
  (void)descriptor;
  (void)index;
  (void)out;
  return -1;
}
int32_t ax_archive_cache_native_state(struct ax_archive_cache_state* s) {
  *s = cache;
  return 0;
}
uint32_t ax_archive_cache_native_next(uint32_t cluster) {
  (void)cluster;
  return 0xf0305008u;
}
const uint8_t* ax_archive_cache_native_acquire(uint32_t sector, uint32_t* token) {
  ++acquired;
  sector_seen = sector;
  *token = 0x5a000000u | selected;
  if (fault == 1)
    return 0;
  if (fault == 2)
    *token ^= 0x01000000u;
  if (fault == 3)
    *token = 0x5a000000u | cache.count;
  cache.entries[selected].flags = 0x00050101u;
  cache.entries[selected].sector = (sector + cache.logical_base) >> cache.block_shift;
  if (fault == 5)
    cache.entries[selected].flags += 0x100u;
  if (fault == 6)
    ++cache.entries[selected].sector;
  if (fault == 7)
    cache.entries[0].flags += 0x100u;
  if (fault == 11)
    scope.handles[0][4] ^= 1u;
  if (fault == 12)
    cache.table += 4u;
  uint32_t offset =
      ((sector + cache.logical_base) & ((1u << cache.block_shift) - 1u)) * cache.logical_bytes;
  const uint8_t* base = (const uint8_t*)0x50000u;
  return base + selected * 2048u + offset + (fault == 4);
}
int32_t ax_archive_cache_native_release(uint32_t token) {
  ++released;
  CHECK(token == (0x5a000000u | selected));
  if (fault == 8)
    return -81;
  if (fault != 9)
    cache.entries[selected].flags &= ~0xff00u;
  if (fault == 10)
    ++cache.entries[selected].sector;
  return 0;
}
void ax_archive_cache_native_copy(const uint8_t* p, uint32_t offset, uint8_t out[32]) {
  ++copied;
  CHECK((uintptr_t)p == cache.entries[selected].buffer +
                            ((sector_seen + cache.logical_base) & 3u) * cache.logical_bytes);
  CHECK(offset == 64u);
  for (uint32_t i = 0; i < 32; ++i)
    out[i] = payload[i];
  if (fault == 16)
    cache.entries[selected].flags += 0x100u;
}
static void setup(uint32_t which) {
  fault = which;
  acquired = released = copied = 0;
  scope = (struct ax_archive_directory_state){0};
  scope.fs.thread = scope.fs.fs_owner = AX_STOCK(MAIN_THREAD);
  scope.fs.thread_magic = 0x54485244u;
  scope.fs.fs_pointer = AX_STOCK(FS_MUTEX);
  scope.fs.fs_magic = scope.fs.nand_magic = 0x4d555445u;
  scope.fs.fs_count = 1;
  scope.table = AX_ARCHIVE_BINDING_TABLE;
  scope.count = 8;
  scope.handles[0][0] = 1;
  scope.handles[0][2] = 0x13;
  scope.handles[0][4] = 111;
  cache = (struct ax_archive_cache_state){.revision = ASPEX_STOCK_REVISION,
                                          .initialized = 1,
                                          .mutex_magic = 0x4d555445u,
                                          .table = 0x40000,
                                          .count = 4,
                                          .stride = 2048,
                                          .media_pointer = 0x1b000,
                                          .media_total = 10000,
                                          .logical_bytes = 512,
                                          .physical_bytes = 2048,
                                          .block_shift = 2,
                                          .logical_base = 1,
                                          .fat_pointer = 0x1a6b4,
                                          .fat_count = 1,
                                          .fat_active = 1,
                                          .fat_kind = 2,
                                          .fat_sector = 1,
                                          .cluster_sectors = 8,
                                          .total_sectors = 10000,
                                          .data_sector = 100};
  for (uint32_t i = 0; i < cache.count; ++i) {
    cache.entries[i] = (struct ax_archive_cache_entry){0x00050001u, 30u + i, 0x50000u + i * 2048u};
  }
  for (uint32_t i = 0; i < 32; ++i)
    payload[i] = (uint8_t)i;
  if (which == 13)
    cache.entries[0].flags |= 2u;
  if (which == 14)
    cache.entries[0].flags |= 0x100u;
  if (which == 15)
    cache.table = 0x80000000u;
  if (which == 17)
    cache.media_total = 1;
  if (which == 18)
    cache.mutex_count = 1;
  if (which == 19)
    cache.entries[2].buffer += 4u;
  if (which == 20)
    cache.revision = ASPEX_STOCK_REVISION == 17818 ? 19148 : 17818;
}
static int untouched(const struct ax_archive_v2_slot* out) {
  const uint8_t* p = (const uint8_t*)out;
  for (uint32_t i = 0; i < sizeof *out; ++i)
    if (p[i] != 0xa5)
      return 0;
  return 1;
}
static void fill(struct ax_archive_v2_slot* out) {
  uint8_t* p = (uint8_t*)out;
  for (uint32_t i = 0; i < sizeof *out; ++i)
    p[i] = 0xa5;
}
int main(void) {
  for (uint32_t which = 0; which <= 20; ++which) {
    setup(which);
    struct ax_archive_directory_state bound = scope;
    struct ax_archive_cache_owner owner = {0};
    struct ax_archive_v2_slot out;
    fill(&out);
    int32_t status = ax_archive_cache_slot_locked(&owner, &bound, 111, 2, 2, &out);
    if (!which) {
      CHECK(!status && owner.attempted && !owner.live && owner.release_attempted &&
            !owner.poisoned);
      CHECK(acquired == 1 && released == 1 && copied == 1);
      CHECK(out.index == 2 && out.token_low == 972 && out.token_high == 64);
      /* Zero EOF is delivered only as actual bytes; this layer does not call
       * it an empty directory or an inventory proof. */
      CHECK(out.raw[0] == 0 && out.raw[31] == 31);
    } else {
      CHECK(status && owner.poisoned && untouched(&out));
      CHECK(acquired <= 1 && released <= 1);
      if (acquired)
        CHECK(owner.live == 1);
      if (which >= 13 && which != 16)
        CHECK(!acquired && !released && !copied);
      uint32_t old_acquired = acquired, old_released = released;
      CHECK(ax_archive_cache_slot_locked(&owner, &bound, 111, 2, 2, &out));
      CHECK(acquired == old_acquired && released == old_released);
    }
  }
  setup(0);
  struct ax_archive_cache_owner owner = {0};
  struct ax_archive_v2_slot out;
  fill(&out);
  CHECK(ax_archive_cache_slot_locked(&owner, &scope, 1, 2, 2, &out));
  CHECK(!acquired && untouched(&out));
  owner = (struct ax_archive_cache_owner){0};
  CHECK(ax_archive_cache_slot_locked(&owner, &scope, 111, 128, 2, &out));
  CHECK(!acquired && untouched(&out));
  owner = (struct ax_archive_cache_owner){0};
  CHECK(
      ax_archive_cache_slot_locked(&owner, &scope, 111, 2, 2, (struct ax_archive_v2_slot*)&owner));
  CHECK(!acquired && !owner.poisoned);
  if (failures)
    return 1;
  puts("original cache reference: success + 20 faults + bounds/alias/retry PASS");
  return 0;
}
