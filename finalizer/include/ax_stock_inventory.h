#ifndef ASPEX_STOCK_INVENTORY_H
#define ASPEX_STOCK_INVENTORY_H
#include "ax_stock_chain.h"
#include "ax_stock_file_proof.h"
#include "ax_stock_empty.h"
struct ax_stock_tree_member;
struct ax_stock_tree_workspace;

/* Resident decoded manifest. These are internal pointers, never a wire layout.
 * The enclosing finalizer owns and freezes all pointed-to bytes before taking
 * its filesystem lease. Members are ordered by their original SFN slot.
 * For the narrowly validated opaque U+FFFF LFN case, name is its exact safe
 * SFN alias used only for read-only open. The entire original opaque LFN chain
 * stays in slots and in the inventory digest; it is never normalized or lost.
 * slots contains the SFN followed by its nearest-first LFNs, not the mutable
 * outer boundary belonging to the preceding directory entry. All original
 * chain links, including EOC, are retained for recovery after unlink.
 */
struct ax_stock_inventory_member {
  const uint16_t* name;
  uint32_t name_units, bytes;
  const struct ax_archive_v2_slot* slots;
  uint32_t slot_count;
  const struct ax_stock_chain_link* links;
  uint32_t link_count;
  uint8_t content_sha256[32];
};
struct ax_stock_inventory {
  struct ax_stock_journal* parent;
  struct ax_stock_fs_borrow child;
  struct ax_stock_file_reader reader;
  struct ax_stock_chain chain;
  struct ax_stock_file_digest content;
  struct ax_stock_empty tree_empty;
  char tree_path[AX_ARCHIVE_DIRECTORY_PATH_BYTES];
  uint32_t initialized, busy, poisoned, sequence, current;
  int32_t first_status;
};

/* The complete census includes the two separately verified native v2 control
 * files in its live-file count but excludes their changing bytes from the
 * digest. The caller must have inspected that exact healthy journal pair.
 * Every other live file must have exactly one manifest member. absent[i] may
 * be one only for a resource already authorized by the current durable purge
 * cursor; this function proves its exact-name absence and every former
 * cluster FREE. It never treats a tombstone alone as proof.
 *
 * All present names/raw slots/content/full chains are reread through the
 * original adapter. Duplicate/extra files, renamed/relocated retained files,
 * reused clusters, partial release and uncertain handles fail closed. The
 * native writer/IRQ fence and backup/capsule bindings are separate required
 * callers; this read-only verifier itself grants no permission to unlink.
 */
int32_t ax_stock_inventory_init(struct ax_stock_inventory*, struct ax_stock_journal*);
int32_t ax_stock_inventory_digest(const struct ax_stock_inventory_member*, uint32_t count,
                                  const uint8_t* absent, uint8_t output[32]);
int32_t ax_stock_inventory_verify(struct ax_stock_inventory*,
                                  const struct ax_stock_inventory_member*, uint32_t count,
                                  const uint8_t* absent, uint8_t output[32]);
/* Resident controls census only: controls is 0..2, derived from fresh exact
 * SEALED-control proofs under the SAME outer owner. The one-control initial
 * recovery entry also uses one after proving exact generation-one slot zero
 * and an absent peer under that owner. It is not host input, an
 * authorization flag, or evidence that control files were safely removed.
 * The normal resource verifier above always includes two healthy controls.
 * This entry changes only the independently established live-control census;
 * every retained/absent manifest member still receives its complete proof. */
int32_t ax_stock_inventory_verify_controls(struct ax_stock_inventory*,
                                           const struct ax_stock_inventory_member*, uint32_t count,
                                           const uint8_t* absent, uint32_t controls,
                                           uint8_t output[32]);
int32_t ax_stock_inventory_chain_digest(const struct ax_stock_inventory_member*, uint8_t[32]);
/* Explicit immutable retained-tree path. Native proof, not a supplied count,
 * establishes the root directories admitted to the complete census. Every
 * tree member is retained; absent applies only to the ordinary root members. */
int32_t ax_stock_inventory_tree_digest(const struct ax_stock_inventory_member*, uint32_t,
                                       const uint8_t*, const struct ax_stock_tree_member*, uint32_t,
                                       struct ax_stock_tree_workspace*, uint8_t[32]);
int32_t ax_stock_inventory_verify_tree_controls(struct ax_stock_inventory*,
                                                const struct ax_stock_inventory_member*, uint32_t,
                                                const uint8_t*, const struct ax_stock_tree_member*,
                                                uint32_t, struct ax_stock_producer_fence*,
                                                struct ax_stock_worker_continuity*,
                                                uint32_t controls, uint8_t[32]);
int32_t ax_stock_inventory_verify_tree(struct ax_stock_inventory*,
                                       const struct ax_stock_inventory_member*, uint32_t,
                                       const uint8_t*, const struct ax_stock_tree_member*, uint32_t,
                                       struct ax_stock_producer_fence*,
                                       struct ax_stock_worker_continuity*, uint8_t[32]);
#endif
