#ifndef ASPEX_STOCK_EMPTY_H
#define ASPEX_STOCK_EMPTY_H
#include "ax_stock_chain.h"
#include "ax_stock_fs_borrow.h"
#include "ax_stock_producer_fence.h"
#include "ax_archive_empty.h"
#include "ax_archive_directory.h"

struct ax_stock_empty {
  struct ax_stock_journal* parent;
  struct ax_stock_chain* chain;
  struct ax_stock_producer_fence* producer;
  struct ax_stock_worker_continuity* worker;
  struct ax_stock_fs_borrow child;
  struct ax_archive_empty empty;
  uint32_t initialized, busy, poisoned;
  int32_t first_status;
};

/* path is derived from the resident manifest's exact SFN ancestry. The caller
 * has separately proved that directory's original parent raw slot/token/name.
 * This entry itself proves real CWD, dot/dotdot, complete supplied FAT chain,
 * actual zero live children through EOF, two identical scope digests, and
 * exact A:/ and handle-pool restoration. All owners are actual typed objects;
 * no caller boolean or callback can substitute for the FS/worker/IRQ proofs.
 * A failed native operation poisons and retains the outer owner. No retry,
 * mutation, allocation, manufactured descriptor, or direct NAND I/O exists.
 * Both qualified revisions retain their exact live native checks.
 */
int32_t ax_stock_empty_verify(struct ax_stock_empty*, struct ax_stock_journal*,
                              struct ax_stock_chain*, struct ax_stock_producer_fence*,
                              struct ax_stock_worker_continuity*, const char* absolute_sfn_path,
                              const struct ax_stock_chain_link*, uint32_t count,
                              uint32_t parent_cluster, struct ax_archive_empty_proof* output);
#endif
