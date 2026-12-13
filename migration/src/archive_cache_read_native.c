#include "ax_archive_cache_read_native.h"
#include "ax_archive_cache17818.h"
#include "ax_archive_v2.h"
#include "aspex_boot.h"
#include "stock_profile.h"

#if AX_BOOT_REVISION == 17818u || AX_BOOT_REVISION == 19148u
static int range(uint32_t address, uint32_t bytes) {
  return address >= 0x1000u && bytes <= 0x7f000u && address <= 0x80000u - bytes && !(address & 3u);
}
static uint32_t word(uint32_t address) {
  // NOLINTNEXTLINE(clang-analyzer-core.FixedAddressDereference,performance-no-int-to-ptr)
  return *(volatile const uint32_t*)(uintptr_t)address;
}
static uint32_t byte(uint32_t address) {
  // NOLINTNEXTLINE(clang-analyzer-core.FixedAddressDereference,performance-no-int-to-ptr)
  return *(volatile const uint8_t*)(uintptr_t)address;
}
#endif

int32_t ax_archive_cache_native_state(struct ax_archive_cache_state* s) {
  if (!s)
    return AX_ARCHIVE_V2_E_ARGUMENT;
#if AX_BOOT_REVISION == 17818u || AX_BOOT_REVISION == 19148u
  *s = (struct ax_archive_cache_state){0};
  const uint32_t cache = AX_ARCHIVE_CACHE17818_GLOBAL;
  s->revision = AX_BOOT_REVISION;
  s->initialized = byte(cache);
  s->mutex_magic = word(cache + 4u);
  s->mutex_count = word(cache + 12u);
  s->stride = word(cache + 48u);
  s->count = word(cache + 52u);
  s->table = word(cache + 56u);
  if (!s->count || s->count > AX_ARCHIVE_CACHE_LIMIT || !range(s->table, s->count * 44u))
    return AX_ARCHIVE_V2_E_BINDING;
  for (uint32_t i = 0; i < s->count; ++i) {
    uint32_t entry = s->table + i * 44u;
    s->entries[i] =
        (struct ax_archive_cache_entry){word(entry + 32u), word(entry + 36u), word(entry + 40u)};
  }
  s->media_pointer = ((uint32_t (*)(uint32_t))AX_ARCHIVE_CACHE17818_DRIVE)(0);
  if (!range(s->media_pointer, 68u) || !word(s->media_pointer) || byte(s->media_pointer + 20u))
    return AX_ARCHIVE_V2_E_BINDING;
  s->media_total = word(s->media_pointer + 12u);
  s->logical_bytes = word(s->media_pointer + 32u);
  s->physical_bytes = word(s->media_pointer + 36u);
  s->block_shift = word(s->media_pointer + 44u);
  s->logical_base = word(s->media_pointer + 64u);
  s->fat_pointer = word(AX_ARCHIVE_CACHE17818_FAT_POINTER);
  s->fat_count = word(AX_ARCHIVE_CACHE17818_FAT_COUNT);
  if (s->fat_pointer != AX_ARCHIVE_CACHE17818_FAT_TABLE || s->fat_count != 1u)
    return AX_ARCHIVE_V2_E_BINDING;
  s->fat_active = byte(s->fat_pointer + 68u);
  s->fat_kind = byte(s->fat_pointer + 44u);
  /* Original FAT resolver 0x108834 reads the reserved-sector base with
   * LDRH [table, #6] in both profiles; bytes 10..11 are padding. */
  s->fat_sector = byte(s->fat_pointer + 6u) | byte(s->fat_pointer + 7u) << 8;
  s->cluster_sectors = byte(s->fat_pointer + 4u);
  s->total_sectors = word(s->fat_pointer + 16u);
  s->data_sector = word(s->fat_pointer + 40u);
  if (s->logical_bytes != word(s->fat_pointer) ||
      word(s->fat_pointer + 64u) != s->logical_bytes - 1u || word(s->fat_pointer + 60u) > 12u ||
      (1u << word(s->fat_pointer + 60u)) != s->logical_bytes)
    return AX_ARCHIVE_V2_E_BINDING;
  return 0;
#else
  /* No unverified cross-revision address fallback. */
  return AX_ARCHIVE_V2_E_BINDING;
#endif
}

const uint8_t* ax_archive_cache_native_acquire(uint32_t sector, uint32_t* token) {
#if AX_BOOT_REVISION == 17818u || AX_BOOT_REVISION == 19148u
  return ((const uint8_t* (*)(uint32_t, uint32_t, uint32_t,
                              uint32_t*))AX_ARCHIVE_CACHE17818_ACQUIRE)(0, sector, 0, token);
#else
  (void)sector;
  (void)token;
  return 0;
#endif
}
int32_t ax_archive_cache_native_release(uint32_t token) {
#if AX_BOOT_REVISION == 17818u || AX_BOOT_REVISION == 19148u
  return ((int32_t (*)(uint32_t))AX_ARCHIVE_CACHE17818_RELEASE)(token);
#else
  (void)token;
  return AX_ARCHIVE_V2_E_BINDING;
#endif
}
void ax_archive_cache_native_copy(const uint8_t* p, uint32_t offset, uint8_t output[32]) {
  for (uint32_t i = 0; i < 32u; ++i)
    output[i] = p[offset + i];
}
uint32_t ax_archive_cache_native_next(uint32_t cluster) {
#if AX_BOOT_REVISION == 17818u || AX_BOOT_REVISION == 19148u
  /* Same fixed read-only reader used by original read/seek paths. It returns
   * only the format-specific exact EOC as 0xf0305008; no error is mapped here. */
  return ((uint32_t (*)(uint32_t, uint32_t))AX_STOCK(FAT_NEXT_CLUSTER))(0, cluster);
#else
  (void)cluster;
  return 0;
#endif
}
