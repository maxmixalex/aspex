#ifndef ASPEX_STOCK_JOURNAL_H
#define ASPEX_STOCK_JOURNAL_H
#include "ax_removal_owner.h"

struct ax_stock_fs_borrow;

/* Rev19148 original-filesystem adapter. This object, every callback and the
 * caller's stack must reside in the immutable finalizer's resident owner.
 * It never returns to manager restoration and never releases an uncertain
 * original handle. Its FS lease excludes other users of that original mutex;
 * it does not claim to drain USB, IRQs, DMA, or direct NAND writers.
 *
 * Only AXUR0.DAT and AXUR1.DAT are addressed. Complete raw-directory traversal
 * proves absence without issuing an ambiguous failing open. A present control
 * must be one exact uppercase SFN, optionally preceded by the original Unicode
 * creator's exact single, same-name LFN (including checksum and padding).
 * LFN aliases, multiple fragments and protected attributes remain conflicts.
 * Read-only inspection may expose damaged records. Updating requires a valid
 * record for the bound transaction and uses r+ (never truncate). Creation is
 * confined to a freshly absent slot and one PREPARING record of generation
 * slot+1. The journal still supplies all transition and durability checks.
 */
struct ax_stock_journal {
  struct ax_removal_owner owner;
  struct ax_removal_journal journal;
  uint8_t transaction[16];
  uint32_t initialized, busy, poisoned, lease_owned, thread;
  uint32_t directory_live, directory_close_attempted, unknown_open_owner;
  int32_t directory_handle, file_handle, first_status;
  uint32_t file_live, file_close_attempted, slot, writing, created, written;
  int32_t cache_status, media_status;
  /* One synchronous sub-owner may reserve all three busy guards while using
   * this same FS level. The epoch is monotonic and remains after return. */
  struct ax_stock_fs_borrow* borrower;
  uint32_t borrow_epoch;
};

/* A fresh zeroed object only. A successful acquire owns one original FS mutex
 * level, sets A:/, and returns the real journal through state->journal. The
 * native binding also requires an early, pre-manager foreground and no NAND
 * mutex held by that thread. No arbitrary function-address/filename option.
 * This is a component of a model candidate, not permission to deploy it. */
int32_t ax_stock_journal_acquire(struct ax_stock_journal*, const uint8_t transaction[16]);
/* Release only an entirely healthy adapter after a final cache/media barrier.
 * Any error keeps the lease/arena recoverable and forbids zero/reinitialization.
 * A closed or absent journal is not evidence that uninstall completed. */
int32_t ax_stock_journal_release(struct ax_stock_journal*);
uint32_t ax_stock_journal_quiescent(const struct ax_stock_journal*);
#endif
