#ifndef ASPEX_STOCK_PRODUCER_FENCE_H
#define ASPEX_STOCK_PRODUCER_FENCE_H
#include "ax_stock_worker_continuity.h"

/* Separate model candidate. Not linked into a release/helper or purge path.
 * Only the original IRQ enable API changes hardware. No pending interrupt,
 * timer deadline, queue, TCB, controller reset or DMA descriptor is rewritten.
 * An admitted pending vector is limited to NAND13/ECC21/tick28; a masked but
 * already latched foreign vector is a conflict, never acknowledged away. */
struct ax_stock_producer_snapshot {
  struct ax_stock_continuity_snapshot workers;
  uint32_t control, debug, vector, raw[2], priority[16];
  uint32_t irq_flags[16], irq_handlers[128], lcd_callbacks[2];
  uint32_t timer_globals[43], timers[3][11];
  uint32_t dma[2][8][4]; /* NEXT, SEMA, DEBUG1, DEBUG2 for every APBH/APBX channel */
  uint32_t dma_config[2], dma_control[2], usb[18], gpmi, gpmi_debug, ecc, lcd[2], dcp_sema[4],
      dcp_csc;
  /* Observation only until the complete original protection path is bound.
   * SCTLR, translation table base, domain access control, banked FIQ SP.
   * Capturing these does not admit any FIQ route in the current assessor. */
  uint32_t protection_cpu[4];
};
struct ax_stock_producer_fence {
  uint32_t initialized, busy, ready, poisoned, sequence, anchored, released, delivered_seen;
  uint32_t attempted[2], owned[2], restore_attempted[2], restored[2];
  int32_t first_status;
  const struct ax_stock_worker_continuity* worker;
  struct ax_stock_producer_snapshot anchor, snapshot;
};

/* Acquire before the same fresh worker owner. This ready flag means only the
 * IRQ producer stage is held. Complete that worker's original acquisition and
 * call producer_check before any filesystem work under the combined fence. */
int32_t ax_stock_producer_acquire(struct ax_stock_producer_fence*,
                                  const struct ax_stock_worker_continuity*);
/* Requires the same worker's completed acquisition. A fresh native capture
 * under an original IRQ critical section validates both held components. */
int32_t ax_stock_producer_check(struct ax_stock_producer_fence*);
/* This rollback is confined to an unchanged, read-only model trial, after
 * actual FS release and the complete worker/collector lifecycle. A future
 * destructive transaction needs its separate reviewed original handoff. */
int32_t ax_stock_producer_release_readonly(struct ax_stock_producer_fence*,
                                           const struct ax_stock_journal*);
int32_t ax_stock_producer_assess(const struct ax_stock_producer_fence*,
                                 const struct ax_stock_producer_snapshot*, uint32_t closed);
#endif
