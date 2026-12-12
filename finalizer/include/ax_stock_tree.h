#ifndef ASPEX_STOCK_TREE_H
#define ASPEX_STOCK_TREE_H
#include "ax_stock_inventory.h"

/* Retained original entries only. No absent flag or deletion operation exists.
 * Root ordinary files remain in their existing manifest; root directories occur
 * only here. A child's parent precedes it and must be a directory. The member's
 * bytes is always the exact SFN size (zero for a directory). Directory content
 * hashes are AXDIRS01 scope digests, never hashes of an empty ordinary file.
 * dot/dotdot are exact raw slots 0/1 for directories and all zero for files. */
#define AX_STOCK_TREE_ROOT UINT32_MAX
struct ax_stock_tree_member {
  uint32_t parent_index;
  struct ax_stock_inventory_member member;
  struct ax_archive_v2_slot dot, dotdot;
};
struct ax_stock_tree_workspace {
  uint8_t visited[AX_STOCK_CHAIN_LIMIT / 8u];
};

/* Pure metadata checks, not a native observation or mutation authorization.
 * The caller owns the separate workspace. Reject topology, name/alias, logical
 * slot, physical token and global chain collisions, including with all root
 * ordinary files. Output is unchanged on any failure; no native I/O occurs. */
int32_t ax_stock_tree_digest(const struct ax_stock_inventory_member* roots, uint32_t root_count,
                             const struct ax_stock_tree_member* tree, uint32_t count,
                             struct ax_stock_tree_workspace*, uint8_t output[32]);

/* Canonical digest of an actual bounded directory scan. slots contains every
 * raw slot in ascending index order, including deleted/LFN slots and its first
 * zero EOF slot. No C padding/role is hashed. The separate native scope owner
 * must prove the observed handle, exact chain bounds, certain closes and root
 * restoration; this pure codec cannot establish any of those facts. */
int32_t ax_stock_tree_directory_digest(uint32_t revision, uint32_t first_cluster,
                                       uint32_t parent_cluster,
                                       const struct ax_archive_v2_slot* slots, uint32_t count,
                                       uint8_t output[32]);
#endif
