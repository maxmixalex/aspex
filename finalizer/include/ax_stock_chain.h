#ifndef ASPEX_STOCK_CHAIN_H
#define ASPEX_STOCK_CHAIN_H
#include "ax_stock_journal.h"

/* Original FAT allocation evidence under the same resident journal owner.
 * No raw NAND, sector writer, allocator, unlink or arbitrary drive is exposed.
 * The normalized original next-cluster result is retained for every cluster;
 * an EOF status is distinct from a free entry (zero) and every other error.
 * The owner must additionally establish global writer exclusion before this
 * component can be used to authorize any mutation.
 */
#define AX_STOCK_CHAIN_LIMIT 65536u
#define AX_STOCK_CHAIN_EOF 0xf0305008u
struct ax_stock_chain_geometry {
  uint32_t sector_bytes, cluster_sectors, total_sectors, kind;
  uint32_t fat_sector, data_sector, sector_shift, sector_mask;
};
struct ax_stock_chain_link {
  uint32_t cluster, next;
};
struct ax_stock_chain {
  struct ax_stock_journal* owner;
  struct ax_stock_chain_geometry geometry;
  uint32_t initialized, busy, poisoned, count, sequence;
  int32_t first_status;
  uint8_t visited[(AX_STOCK_CHAIN_LIMIT + 7u) / 8u];
};
/* Fresh state only. The caller keeps the original FS owner throughout.
 * collect requires enough resident output space for the complete chain and
 * checks all bounds, cycles, early free entries and the file's size lower
 * bound. A nonempty file cannot have a zero first cluster. Zero-size files may
 * own a real allocation, which is also completely collected.
 */
int32_t ax_stock_chain_init(struct ax_stock_chain*, struct ax_stock_journal*);
int32_t ax_stock_chain_collect(struct ax_stock_chain*, uint32_t first, uint32_t bytes,
                               struct ax_stock_chain_link*, uint32_t capacity);
/* Check the complete previously collected list. PRESENT requires every actual
 * next value, including the exact original EOF result, to match; FREE requires
 * every listed cluster to return zero. Neither name absence nor a free-space
 * counter is accepted. A reused cluster fails even if its contents match.
 * This only proves allocation, not retained file contents or directory names.
 */
int32_t ax_stock_chain_check(struct ax_stock_chain*, const struct ax_stock_chain_link*,
                             uint32_t count, uint32_t freed);
#endif
