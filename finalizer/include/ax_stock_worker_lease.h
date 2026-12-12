#ifndef ASPEX_STOCK_WORKER_LEASE_H
#define ASPEX_STOCK_WORKER_LEASE_H
#include "ax_stock_boot_quiet.h"

/* Original DPC and PMI task exclusion. This is only one part of the global
 * writer fence: it does not disable hardware IRQs/DMA or admit a transport.
 * The existing quiet prerequisite must first retire SDK initialization. */
struct ax_stock_worker_lease {
  uint32_t initialized, busy, ready, poisoned, owned, attempted, sequence;
  int32_t first_status;
  struct ax_stock_boot_snapshot snapshot;
};

/* Fresh zero state. Under one bounded IRQ critical section, revalidate the
 * exact idle boot profile and use original delayed suspension for the two
 * queue-waiting tasks. Never terminate/delete a task or write its TCB. */
int32_t ax_stock_worker_acquire(struct ax_stock_worker_lease*);
/* Atomic revalidation: both delayed-suspend flags and empty queues must still
 * belong to this lease. Any dequeued work, ready task or ownership change is
 * a permanent failure. This never asserts global writer exclusion by itself. */
int32_t ax_stock_worker_check(struct ax_stock_worker_lease*);
/* Only a clean still-idle lease can release. An earlier partial acquisition
 * or failed check retains its ownership for explicit recovery, never resumes
 * possibly queued callbacks. The transaction owner must additionally require
 * its journal/FS lifecycle to be clean before calling this function. */
int32_t ax_stock_worker_release(struct ax_stock_worker_lease*);
#endif
