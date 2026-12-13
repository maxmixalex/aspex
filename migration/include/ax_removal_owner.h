#ifndef ASPEX_REMOVAL_OWNER_H
#define ASPEX_REMOVAL_OWNER_H
#include "ax_removal_journal.h"

/* One synchronous physical backend, one logical handle. This wrapper does not
 * acquire an OS lease, identify a filename, grant writes or establish global
 * exclusion. The original adapter must separately prove all of those facts.
 * Callbacks must not modify this object. It is not a cross-thread lock.
 *
 * A read-open ABSENT must already prove both exact absence and no internal
 * descriptor owner. Every other negative open leaves ownership unknown and
 * poisons the wrapper. A failed close consumes the logical handle once, but
 * retains the physical handle. Failed I/O still permits its one final close.
 * No public operation clears poison or retries an uncertain physical close.
 */
enum ax_removal_owner_failure {
  AX_REMOVAL_OWNER_OPEN = 1,
  AX_REMOVAL_OWNER_READ = 2,
  AX_REMOVAL_OWNER_WRITE = 3,
  AX_REMOVAL_OWNER_CLOSE = 4,
  AX_REMOVAL_OWNER_SYNC = 5
};
struct ax_removal_owner {
  struct ax_removal_backend physical;
  uint32_t initialized, busy, poisoned, unknown_open_owner;
  uint32_t logical_live, physical_live, writable, close_attempted;
  int32_t physical_handle, first_status, close_status;
  uint32_t first_stage;
};
/* Initialize a fresh zeroed object only. Reinitialization is rejected even
 * after a successful close; never zero or discard a poisoned/live owner. */
int32_t ax_removal_owner_init(struct ax_removal_owner*, const struct ax_removal_backend*);
struct ax_removal_backend ax_removal_owner_backend(struct ax_removal_owner*);
/* This predicate covers only this adapter's callbacks and retained handles.
 * It is a necessary condition, not authority to release an arena or OS lease. */
uint32_t ax_removal_owner_quiescent(const struct ax_removal_owner*);
#endif
