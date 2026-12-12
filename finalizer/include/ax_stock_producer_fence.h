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
  /* SCTLR, translation table base, domain access control, banked FIQ SP.
   * The explicit power-live trial binds these with the original vectors,
   * event dispatch state and power registers; legacy admission is unchanged. */
  uint32_t protection_cpu[4];
  uint32_t protection_vectors[20];
  /* Event initialization flag, 20 subscriber records and 10 pending events. */
  uint32_t protection_events[61], protection_mutexes[22];
  /* Original POWER CTRL, STS, RESET; none is an acknowledgement read. */
  uint32_t protection_power[3];
};
struct ax_stock_producer_fence {
  uint32_t initialized, busy, ready, poisoned, sequence, anchored, released, delivered_seen;
  uint32_t attempted[2], owned[2], restore_attempted[2], restored[2];
  int32_t first_status;
  uint32_t power_live;
  const struct ax_stock_worker_continuity* worker;
  struct ax_stock_producer_snapshot anchor, snapshot;
};

/* Acquire before the same fresh worker owner. This ready flag means only the
 * IRQ producer stage is held. Complete that worker's original acquisition and
 * call producer_check before any filesystem work under the combined fence. */
int32_t ax_stock_producer_acquire(struct ax_stock_producer_fence*,
                                  const struct ax_stock_worker_continuity*);
int32_t ax_stock_producer_acquire_power_live(struct ax_stock_producer_fence*,
                                             const struct ax_stock_worker_continuity*);
/* A true result means only that a failed fresh acquisition restored every
 * known IRQ enable before leaving its original critical section. The failed
 * object remains poisoned. No pending request was acknowledged; an external
 * caller may retire this closed object and let the original ISR run before
 * one bounded retry with a fresh owner. All other failures retain ownership. */
uint32_t ax_stock_producer_acquisition_cancelled(const struct ax_stock_producer_fence*);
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
#if defined(ASPEX_FINALIZER_OUTPUT)
/* A distinct post-terminal output role. No FS/NAND operation may follow it.
 * The deletion/readonly assessors retain their exact original USB/power gate. */
int32_t ax_stock_producer_output_check(struct ax_stock_producer_fence*);
int32_t ax_stock_producer_output_assess(const struct ax_stock_producer_fence*,
                                        const struct ax_stock_producer_snapshot*);
#endif
#endif
