#ifndef ASPEX_STOCK_PURGE_H
#define ASPEX_STOCK_PURGE_H
#include "ax_removal_purge.h"
#include "ax_stock_inventory.h"
#include "ax_stock_tree.h"
#include "ax_stock_producer_fence.h"
struct ax_finalizer_admission;

/* Resident finalizer component, not an application or host command. The
 * caller must independently admit the external complete backup, initial user
 * authorization and terminal entry, then freeze the manifest and capsule in
 * this same resident owner. This adapter does not implement those admissions.
 * It accepts no callback table, permission flag or arbitrary unlink address.
 *
 * The parent holds its one original FS level for the ENTIRE finalizer. The
 * purge engine's per-action lease is logical: leave checks the durable cursor
 * but never gives the FS mutex or restores workers/IRQs. No instance that has
 * failed or owns an uncertain native call may be zeroed, retried or unloaded.
 */
struct ax_stock_purge {
  /* Private core state for resident allocation/recovery inspection. Callers
   * must not mutate its callback table or invoke it outside stock_purge_step. */
  struct ax_removal_purge engine;
  struct ax_stock_journal* parent;
  struct ax_stock_producer_fence* producer;
  struct ax_stock_worker_continuity* worker;
  const struct ax_stock_inventory_member* members;
  uint32_t member_count;
  const struct ax_stock_tree_member* tree;
  uint32_t tree_count;
  uint8_t* absent; /* resident scratch, derived afresh; never caller authority */
  uint32_t absent_bytes;
  struct ax_stock_inventory inventory;
  struct ax_stock_fs_borrow operation;
  struct ax_removal_snapshot observed;
  struct ax_removal_record entry, record;
  struct ax_removal_purge_action action;
  uint32_t member_for_action[AX_REMOVAL_MAX_PURGES];
  uint16_t unlink_name[33];
  uint8_t capsule_digest[32], action_digest[32];
  uint32_t initialized, busy, poisoned, active, epoch, proof_sequence;
  uint32_t target, presence, unlink_attempted, unlink_inflight, unlink_completed;
  /* inflight stays latched on an uncertain return: this retains unknown
   * internal owners without asserting that original code is still running. */
  int32_t first_status, unlink_status, cache_status, media_status;
  const struct ax_finalizer_admission* terminal_admission;
  const struct ax_stock_inventory_member* terminal_controls;
  struct ax_stock_inventory_member resumed_controls[2];
  uint8_t terminal_sealed[512], terminal_control_digest[32];
  uint32_t terminal_started, terminal_complete, controls_removed;
  uint32_t control_attempted[2], control_inflight[2];
  int32_t control_status[2];
};

/* Pure binding of fresh state; no unlink or permission is obtained here.
 * absent_workspace has at least member_count bytes (bounded by the existing
 * complete-inventory limit), and is disjoint from immutable metadata and all
 * mutable owners. It avoids allocating a directory-sized array on the stack.
 * After success use ONLY ax_stock_purge_step below, exactly once per reviewed
 * action. Only the fixed native Rev19148 seam can remove a file.
 */
int32_t ax_stock_purge_init(struct ax_stock_purge*, struct ax_stock_journal*,
                            struct ax_stock_producer_fence*, struct ax_stock_worker_continuity*,
                            const struct ax_stock_inventory_member*, uint32_t member_count,
                            uint8_t* absent_workspace, uint32_t absent_bytes,
                            const uint8_t* capsule, uint32_t capsule_bytes);
/* Same root-only action table; tree entries are permanently retained. */
int32_t ax_stock_purge_init_tree(struct ax_stock_purge*, struct ax_stock_journal*,
                                 struct ax_stock_producer_fence*,
                                 struct ax_stock_worker_continuity*,
                                 const struct ax_stock_inventory_member*, uint32_t, uint8_t*,
                                 uint32_t, const uint8_t*, uint32_t,
                                 const struct ax_stock_tree_member*, uint32_t);
/* Guarded entry: fixed callbacks and owner bindings; snapshots/output cannot
 * overlap any mutable resident owner or immutable metadata. Input action may
 * refer directly to its immutable capsule item. Output never aliases input.
 * Failure leaves output unchanged and never retries an uncertain operation. */
int32_t ax_stock_purge_step(struct ax_stock_purge*, const struct ax_removal_snapshot*,
                            const struct ax_removal_purge_action*, struct ax_removal_snapshot*);
/* Read-only cold checkpoint verification for a fresh actual READY/PURGING
 * pair. Fresh complete native inspection before and after inventory must
 * match the expected snapshot;
 * completed actions must be absent with every old cluster FREE. A pending
 * current action may be present or absent only with its exact durable digest.
 * No unlink or journal publication occurs. Success ends only logical active;
 * failure retains the outer owner and cannot be retried on this instance. */
int32_t ax_stock_purge_verify_checkpoint(struct ax_stock_purge*,
                                         const struct ax_removal_snapshot* expected);
/* Stage one proves the actual identical SEALED pair and full retained inventory,
 * then retains all owners without deleting either control. The caller exports
 * exact captured metadata and parks. External fsync/reopen/wire verification
 * must precede assembly of a separate immutable continuation package. */
int32_t ax_stock_purge_prepare_controls(struct ax_stock_purge*,
                                        const struct ax_finalizer_admission*,
                                        const struct ax_stock_inventory_member controls[2]);
/* Cold continuation only: fixed admission parser supplies immutable exact
 * SEALED bytes and both control identities. No caller missing-mask, permission
 * flag or callback is accepted. Actual zero/one/two controls must match that
 * proof; every absent control's original cluster must be FREE. Each remaining
 * control is removed once, flushed and completely re-proved. Uncertain native
 * owners poison this instance, which cannot retry or be reused. Fresh recovery
 * requires another independently admitted cold continuation with fresh owners.
 * Outer FS/producer/worker owners remain held through final original handoff.
 * This separate control boundary never expands resource-purge whitelists.
 */
int32_t ax_stock_purge_resume_controls(struct ax_stock_purge*,
                                       const struct ax_finalizer_admission*);
#endif
