#include "ax_exchange.h"

/* The original FSInit receives the static drive-table buffer at 0x1A6B4.
 * Its cached count is updated by the original FAT allocation/deletion paths.
 * Checking the lock instructions and table identity avoids calling an
 * unchecked service or the allocating/throwing full FAT rescan. */
static ax_u32 stock_word(ax_u32 address) {
  // NOLINTNEXTLINE(clang-analyzer-core.FixedAddressDereference,performance-no-int-to-ptr)
  return *(const volatile ax_u32*)address;
}
static ax_u8 stock_byte(ax_u32 address) {
  // NOLINTNEXTLINE(clang-analyzer-core.FixedAddressDereference,performance-no-int-to-ptr)
  return *(const volatile ax_u8*)address;
}
ax_status ax_exchange_stock_space(struct ax_exchange_stock_space* output) {
  if (!output)
    return AX_E_ARGUMENT;
  *output = (struct ax_exchange_stock_space){0};
  if (stock_word(0x29038) != 0x4c06b510 || stock_word(0x29078) != 0x4903b500 ||
      stock_word(0x1f884) != 0x1a6b4 || stock_word(0x24064) != 1 || stock_word(0x1f878) != 0x1f84c)
    return AX_E_FIRMWARE;
  ((void (*)(void))0x29039)();
  ax_u32 initialized = stock_byte(0x1a6b4 + 68);
  ax_u32 kind = stock_byte(0x1a6b4 + 44);
  struct ax_exchange_stock_space space = {stock_word(0x1a6b4), stock_byte(0x1a6b4 + 4),
                                          stock_word(0x1a6b4 + 16), stock_word(0x1a6b4 + 32), 0};
  ((void (*)(void))0x29079)();
  if (!initialized || kind < 1 || kind > 3 || space.bytes_per_sector < 512 ||
      space.bytes_per_sector > 4096 || (space.bytes_per_sector & (space.bytes_per_sector - 1u)) ||
      !space.sectors_per_cluster || space.sectors_per_cluster > 128 ||
      (space.sectors_per_cluster & (space.sectors_per_cluster - 1u)) ||
      space.free_clusters > space.total_sectors / space.sectors_per_cluster)
    return AX_E_IO;
  ax_u32 cluster_bytes = space.bytes_per_sector * space.sectors_per_cluster;
  if (space.free_clusters > 0xffffffffu / cluster_bytes)
    return AX_E_RANGE;
  space.free_bytes = space.free_clusters * cluster_bytes;
  *output = space;
  return AX_OK;
}
