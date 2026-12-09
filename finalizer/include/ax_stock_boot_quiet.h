#ifndef ASPEX_STOCK_BOOT_QUIET_H
#define ASPEX_STOCK_BOOT_QUIET_H
#include "ax_removal_protocol.h"

/* A source-bound pre-manager boot prerequisite, not a global writer lease.
 * Natural DPC cleanup of the SDK init task must finish before its empty queue
 * counts as idle. Seven exact created tasks and five original queue receive
 * suspensions are checked together with inactive USB bindings. No timer or
 * controller is created and this component does not terminate any task.
 * A later transaction still needs continuous IRQ/DMA/event exclusion and
 * separately verified ownership of any read-only export transport.
 */
#define AX_STOCK_BOOT_TASKS 8u
#define AX_STOCK_BOOT_QUEUES 5u
#define AX_STOCK_BOOT_WAIT_TICKS 32u
struct ax_stock_boot_task {
  uint32_t address, words[39];
};
struct ax_stock_boot_snapshot {
  uint32_t head, count, current, execute;
  uint32_t manager, worker_count, worker_queue, msc_ready, mode, msc_pointer;
  uint32_t irq_flags, irq_slots[4];
  uint32_t flags[5], timers[22], msc_task[39], completion[27], power[4], event[13];
  uint32_t queues[AX_STOCK_BOOT_QUEUES][14];
  struct ax_stock_boot_task tasks[AX_STOCK_BOOT_TASKS];
};
struct ax_stock_boot_quiet {
  uint32_t initialized, busy, poisoned, ready, waits, sequence;
  int32_t first_status;
  struct ax_stock_boot_snapshot snapshot;
};

/* Fresh zero state only. While the sole recognized SDK cleanup is outstanding,
 * wait at most 32 original one-tick sleeps. Every other mismatch is immediate
 * fail-stop. IRQs are masked only for each bounded RAM snapshot, never across
 * a sleep or original I/O. A failure retains its exact snapshot and poison.
 */
int32_t ax_stock_boot_quiet_begin(struct ax_stock_boot_quiet*);
/* Revalidate without sleeping; this cannot become a continuous lease. */
int32_t ax_stock_boot_quiet_check(struct ax_stock_boot_quiet*);
/* Pure validation. BUSY is reserved for the recognized SDK cleanup shape. */
int32_t ax_stock_boot_quiet_assess(const struct ax_stock_boot_snapshot*);
#endif
