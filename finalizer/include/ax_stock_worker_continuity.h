#ifndef ASPEX_STOCK_WORKER_CONTINUITY_H
#define ASPEX_STOCK_WORKER_CONTINUITY_H
#include "ax_stock_boot_quiet.h"
#include "ax_stock_journal.h"

/* Separate opt-in model contract. The delayed-only lease is unchanged.
 * This component does not admit a transport, resource purge or restoration. */
#define AX_STOCK_CONTINUITY_DRAIN_TICKS 64u
struct ax_stock_cache_allocation {
  uint32_t address, words[11], pool[14], block_start, block_end, block_pool;
};
struct ax_stock_continuity_snapshot {
  struct ax_stock_boot_snapshot boot;
  uint32_t cache[80], ring[16], delivered[2], dpc_stack[256], arena[2];
  uint32_t fs_pointer, fs_mutex[4], nand_mutex[4], heap_mutex[4], heap_debug;
  struct ax_stock_cache_allocation allocations[10];
};
struct ax_stock_worker_continuity {
  uint32_t initialized, busy, ready, poisoned, owned, attempted, sequence;
  uint32_t anchored, delivered_seen, release_attempted, released, drain_waits;
  int32_t first_status;
  uint32_t power_live;
  uint32_t dpc_anchor[39], pmi_anchor[39], queue_anchor[14], stack_anchor[256];
  struct ax_stock_continuity_snapshot snapshot;
};

/* PMI is acquired first and released last. DPC remains continuously held
 * while native filesystem ownership exists. An exact original direct delivery
 * may turn delayed suspension into state 3 without running the DPC. */
int32_t ax_stock_continuity_acquire(struct ax_stock_worker_continuity*);
/* Used only with the matching original power-preserving producer profile.
 * Own DPC suspension without suspending the original power-management task. */
int32_t ax_stock_continuity_acquire_power_live(struct ax_stock_worker_continuity*);
int32_t ax_stock_continuity_check(struct ax_stock_worker_continuity*);
/* Requires the actual healthy journal to have released its native owner.
 * The state-3 resume is a distinct potentially scheduling operation outside
 * our IRQ critical section. PMI stays held through bounded natural collection.
 * An uncertain call remains attempted/owned and poisoned, with no retry. */
int32_t ax_stock_continuity_release(struct ax_stock_worker_continuity*,
                                    const struct ax_stock_journal*);
/* Pure assessment of captured original state; does not release anything. */
int32_t ax_stock_continuity_assess(const struct ax_stock_worker_continuity*,
                                   const struct ax_stock_continuity_snapshot*, uint32_t owned,
                                   uint32_t require_closed);
#endif
