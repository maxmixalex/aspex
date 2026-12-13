#ifndef ASPEX_REMOVAL_JOURNAL_H
#define ASPEX_REMOVAL_JOURNAL_H
#include "ax_removal_protocol.h"

/* Abstract slots only. The future adapter must prove exact slot ownership,
 * provide one exclusive storage lease, and fence all ordinary OS activity.
 * None of these functions performs or authorizes any removal action.
 *
 * open(write=1) creates/truncates exactly one owned slot. A nonnegative result
 * is a handle. Only AX_REMOVAL_E_ABSENT from a read open means exact absence.
 * read/write return byte counts, close/sync return zero on success. This core
 * rejects short transfers (rather than retrying unbounded backend behavior).
 * close consumes its handle even on an error; it is attempted exactly once for
 * every successful open, including failed I/O. An adapter unable to establish
 * that contract must retain its own recovery-only lease after a close error.
 */
struct ax_removal_backend {
  void* user;
  int32_t (*open)(void*, uint32_t slot, uint32_t write);
  int32_t (*read)(void*, int32_t handle, void*, uint32_t);
  int32_t (*write)(void*, int32_t handle, const void*, uint32_t);
  int32_t (*close)(void*, int32_t handle);
  int32_t (*sync)(void*);
};
enum ax_removal_slot_state {
  AX_REMOVAL_SLOT_ABSENT = 1,
  AX_REMOVAL_SLOT_VALID = 2,
  AX_REMOVAL_SLOT_CORRUPT = 3
};
enum ax_removal_pair_state {
  AX_REMOVAL_PAIR_EMPTY = 1,
  AX_REMOVAL_PAIR_CHAIN = 2,
  AX_REMOVAL_PAIR_TERMINAL_MIRROR = 3,
  AX_REMOVAL_PAIR_SINGLE = 4, /* Inspection only, including initial generation. */
  AX_REMOVAL_PAIR_CORRUPT = 5,
  AX_REMOVAL_PAIR_CONFLICT = 6
};
struct ax_removal_slot {
  uint32_t state, bytes, trailing;
  uint8_t wire[AX_REMOVAL_RECORD_BYTES];
};
struct ax_removal_snapshot {
  struct ax_removal_slot slot[2];
  uint32_t state, selected; /* selected==UINT32_MAX if there is no unique record. */
};
/* Initialize with { .backend = ... }; busy must initially be zero. Do not
 * modify this object or backend state from callbacks. The busy guard rejects
 * reentry on this object; it is not memory isolation or a cross-object lock. */
struct ax_removal_journal {
  struct ax_removal_backend backend;
  uint32_t busy;
};
/* Pure classification; no readback/durability or apply permission. */
int32_t ax_removal_classify(struct ax_removal_snapshot*);
/* Each successful observation does read -> sync -> independent reopened read
 * and compares BOTH slots, including absence. Outputs are unchanged on error.
 * Present corrupt/single/conflicting pairs return OK plus that classification;
 * these are explicitly not eligible for publication. */
int32_t ax_removal_inspect(struct ax_removal_journal*, struct ax_removal_snapshot*);
/* Starts only from two freshly verified absent slots, then writes generation
 * 1 PREPARING and its generation 2 checkpoint. An interrupted single-slot start
 * requires separately reviewed recovery; start will never overwrite it. */
int32_t ax_removal_start(struct ax_removal_journal*, const struct ax_removal_record*,
                         struct ax_removal_snapshot*);
/* Narrow interrupted-start continuation only: the exact generation-one initial
 * record must be the sole valid slot zero, with slot one freshly absent. The
 * trusted native caller must first prove its entire retained inventory and
 * immutable admission. This function reopens/syncs both slots, compares the
 * complete expected snapshot, and creates only generation two in absent slot
 * one. It never repairs corrupt bytes or overwrites an existing peer. */
int32_t ax_removal_finish_initial(struct ax_removal_journal*, const struct ax_removal_snapshot*,
                                  const struct ax_removal_record*, struct ax_removal_snapshot*);
/* Requires a fresh healthy pair exactly equal to expected. Copies all caller
 * input before callbacks. New records must satisfy the pure transition rules
 * and supplied trusted-verifier evidence. Backend failure leaves the previous
 * slot intact; no successful return occurs before complete-pair sync/readback. */
int32_t ax_removal_publish(struct ax_removal_journal*, const struct ax_removal_snapshot*,
                           const struct ax_removal_record*, const struct ax_removal_evidence*,
                           struct ax_removal_snapshot*);
/* The sole same-generation duplication: exact TERMINAL_SEALED bytes. */
int32_t ax_removal_mirror_terminal(struct ax_removal_journal*, const struct ax_removal_snapshot*,
                                   struct ax_removal_snapshot*);
#endif
