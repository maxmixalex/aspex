#ifndef ASPEX_ARCHIVE_CACHE_READ_NATIVE_H
#define ASPEX_ARCHIVE_CACHE_READ_NATIVE_H
#include <stdint.h>

#define AX_ARCHIVE_CACHE_LIMIT 128u
struct ax_archive_cache_entry {
  uint32_t flags, sector, buffer;
};
struct ax_archive_cache_state {
  uint32_t revision, initialized, mutex_magic, mutex_count;
  uint32_t table, count, stride;
  uint32_t media_pointer, media_total, logical_bytes, physical_bytes, block_shift, logical_base;
  uint32_t fat_pointer, fat_count, fat_active, fat_kind, fat_sector, cluster_sectors, total_sectors,
      data_sector;
  struct ax_archive_cache_entry entries[AX_ARCHIVE_CACHE_LIMIT];
};
int32_t ax_archive_cache_native_state(struct ax_archive_cache_state*);
const uint8_t* ax_archive_cache_native_acquire(uint32_t logical_sector, uint32_t* token);
int32_t ax_archive_cache_native_release(uint32_t token);
void ax_archive_cache_native_copy(const uint8_t*, uint32_t offset, uint8_t output[32]);
uint32_t ax_archive_cache_native_next(uint32_t cluster);
#endif
