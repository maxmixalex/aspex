#ifndef ASPEX_STOCK_FS_BORROW_H
#define ASPEX_STOCK_FS_BORROW_H
#include "ax_stock_journal.h"

/* A synchronous sub-owner of the journal's ONE existing native FS level.
 * This object never takes/gives that mutex. Its parent publishes its exact
 * address and monotonic epoch before any borrowed original call. All code,
 * state, stack and I/O buffers remain in the same resident transaction arena.
 * It is not a cross-thread lock or permission to write/unlink a filename. */
struct ax_stock_fs_borrow {
  struct ax_stock_journal* parent;
  uint32_t initialized, active, busy, poisoned, epoch;
  uint32_t directory_live, directory_open_attempted, directory_close_attempted;
  uint32_t file_live, file_open_attempted, file_close_attempted;
  uint32_t unknown_open_owner, close_uncertain;
  /* Published by the internal scoped reader before attempting original CWD.
   * Clear only after certain A:/ restoration and the complete handle-pool
   * check. It is ownership state, never caller authorization for a scope. */
  uint32_t scope_live;
  int32_t directory_handle, file_handle, first_status;
};

/* Fresh zero child only; healthy quiescent parent already owns depth 1.
 * Parent fields required by this contract:
 *   struct ax_stock_fs_borrow* borrower;
 *   uint32_t borrow_epoch;
 * The next epoch must not wrap/reuse UINT32_MAX. The child exclusively owns
 * parent->busy, parent->journal.busy and parent->owner.busy, all exactly 1.
 * They prevent reentry before the journal/owner wrappers reach physical I/O.
 * A conflicting begin before publication returns BUSY without poisoning an
 * existing borrower. No native acquire occurs. */
int32_t ax_stock_fs_borrow_begin(struct ax_stock_fs_borrow*, struct ax_stock_journal*);
/* Fresh physical owner check plus exact parent/child/epoch and healthy state.
 * Every failure poisons both objects and preserves all responsibility. */
int32_t ax_stock_fs_borrow_check(struct ax_stock_fs_borrow*);
/* Record the first error in BOTH child and parent; never clears ownership. */
int32_t ax_stock_fs_borrow_poison(struct ax_stock_fs_borrow*, int32_t status);
/* No handles, retained directory scope, unknown opens, uncertain closes, busy operation or poison.
 * A fresh native depth-1 check is required before clearing parent->borrower
 * and the three reserved busy fields. The epoch remains consumed.
 * Does not sync, give, unload or authorize ordinary manager restoration. */
int32_t ax_stock_fs_borrow_end(struct ax_stock_fs_borrow*);
/* One final native close is allowed after an I/O/identity error only if that
 * handle's ownership remains certain and the exact native lease is healthy.
 * Mark attempted before calling. Any failed close remains live+uncertain and
 * can never be repeated. An unknown open prevents BOTH cleanup operations. */
int32_t ax_stock_fs_borrow_close_file(struct ax_stock_fs_borrow*);
int32_t ax_stock_fs_borrow_close_directory(struct ax_stock_fs_borrow*);

/* Shared parent primitive, implemented by stock_journal.c. It validates only
 * the exact native lease and expected borrower identity/epoch/three busy
 * fields, not permission
 * for ordinary I/O. A NULL borrower requires no published borrower. It must
 * remain usable for the one certain close after an I/O error has poisoned the
 * parent. Journal open/read/write/sync/inspect/publish/release still reject
 * poison or any borrower before invoking their ordinary callbacks. */
int32_t ax_stock_journal_check_lease(struct ax_stock_journal*,
                                     const struct ax_stock_fs_borrow* expected_borrower);
#endif
