#ifndef ASPEX_ARCHIVE_FS_OWNER_H
#define ASPEX_ARCHIVE_FS_OWNER_H
#include "ax_archive_binding.h"

enum ax_archive_fs_status {
  AX_ARCHIVE_FS_E_OWNER = -5,
  AX_ARCHIVE_FS_E_NATIVE = -6,
  AX_ARCHIVE_FS_E_BUSY = -7
};
struct ax_archive_fs_state {
  uint32_t thread, thread_magic, fs_pointer, fs_magic, fs_count, fs_owner;
  uint32_t nand_magic, nand_count, nand_owner;
};
struct ax_archive_fs_owner {
  uint32_t initialized, busy, take_attempted, owned, give_attempted, released, uncertain;
  uint32_t thread, sequence;
  int32_t first_status, capture_status;
  struct ax_archive_fs_state snapshot;
};

/* Fresh zero object for each file. Call before the original read-only open.
 * The existing quiet/transport lease remains the caller's responsibility.
 * Original IRQ delivery is never masked across these original FS calls. */
int32_t ax_archive_fs_acquire(struct ax_archive_fs_owner*);
/* The actual native handle sampler, with FS-owner validation before and after.
 * An identity/slot rejection with a healthy owner still permits release.
 * Output stays unchanged on every failure. Neither descriptor is closed. */
int32_t ax_archive_fs_capture(struct ax_archive_fs_owner*, int32_t directory, uint32_t slot,
                              int32_t descriptor, struct ax_archive_binding_snapshot*);
/* Give exactly the owned outer level once. A nonzero original return or an
 * unexpected post-state retains owned+uncertain, and cannot be retried. */
int32_t ax_archive_fs_release(struct ax_archive_fs_owner*);
/* Nonzero forbids close/emit/finish/transfer/UI/managed-return cleanup. The
 * caller must retain resident state and follow its explicit recovery path.
 * Zero does not authorize emit while owned; release must have succeeded. */
uint32_t ax_archive_fs_uncertain(const struct ax_archive_fs_owner*);
#endif
