#include "stock_profile.h"
#include "stock_chain_native.h"

static uint32_t word(uint32_t address) {
  // NOLINTNEXTLINE(clang-analyzer-core.FixedAddressDereference,performance-no-int-to-ptr)
  return *(volatile const uint32_t*)address;
}
static uint32_t byte(uint32_t address) {
  // NOLINTNEXTLINE(clang-analyzer-core.FixedAddressDereference,performance-no-int-to-ptr)
  return *(volatile const uint8_t*)address;
}
int32_t ax_sc_geometry(struct ax_stock_chain_geometry* out) {
  if (word(0x1f884u) != 0x1a6b4u || word(0x24064u) != 1u || !byte(0x1a6f8u))
    return -1;
  *out = (struct ax_stock_chain_geometry){.sector_bytes = word(0x1a6b4u),
                                          .cluster_sectors = byte(0x1a6b8u),
                                          .total_sectors = word(0x1a6c4u),
                                          .kind = byte(0x1a6e0u),
                                          .fat_sector = byte(0x1a6bau) | byte(0x1a6bbu) << 8,
                                          .data_sector = word(0x1a6dcu),
                                          .sector_shift = word(0x1a6f0u),
                                          .sector_mask = word(0x1a6f4u)};
  return 0;
}
uint32_t ax_sc_next(uint32_t cluster) {
  /* Original read/seek and truncate paths call this same drive-zero FAT
   * reader. It takes/releases its own nested FS level and cache reference.
   * It maps only the exact format-specific EOC marker to 0xf0305008;
   * 0xf0305017 instead reports an invalid FAT kind. */
  return ((uint32_t (*)(uint32_t, uint32_t))AX_STOCK(FAT_NEXT_CLUSTER))(0, cluster);
}
