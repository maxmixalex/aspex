/* SPDX-License-Identifier: MIT. Optional application-side ID6 synchronization. */
#ifndef AX_SYNC_H
#define AX_SYNC_H
#include "aspex_threads.h"
#ifdef __cplusplus
extern "C" {
#endif

/* Caller-owned state, immutable from init until all objects are destroyed.
 * Discover on the foreground. No heap, task or mutex is created by init. */
struct ax_sync {
  const struct ax_threads_api* threads;
  void* context;
};
struct ax_sync_gate {
  const struct ax_sync* sync;
  ax_i32 mutex;
  ax_u32 closed;
};
struct ax_sync_semaphore {
  struct ax_sync_gate gate;
  ax_u32 count, limit;
};
struct ax_sync_queue {
  struct ax_sync_gate gate;
  ax_u8* storage;
  ax_u32 item_bytes, capacity, head, count;
};
struct ax_sync_events {
  struct ax_sync_gate gate;
  ax_u32 bits;
};
struct ax_sync_timer {
  struct ax_sync_events stop;
  struct ax_sync_events* destination;
  ax_i32 worker;
  ax_u32 bits, first_ticks, period_ticks;
};

/* All storage belongs to the application. Initialize objects on the foreground
 * before creating ANY worker, and destroy only after ALL workers are joined.
 * Native mutex/task storage is owned by ID6; the library allocates none itself.
 * A live object and its backing buffer must not move, overlap another object,
 * or be copied/reinitialized. Retain them and this library's code until join.
 *
 * wait_ticks=0 tries once. UINT32_MAX is rejected. A finite wait budgets the
 * TOTAL requested sleep ticks across mutex contention and condition retries;
 * it never resets that budget. Locks are tried without blocking, and a retry
 * sleeps one original scheduler tick. ID6 has no worker clock or wake signal:
 * this is not an absolute deadline, milliseconds, immediate notification or
 * a guarantee about elapsed time under preemption. Close/stop is observed at
 * the next retry; blocked callers never spin. Runtime stop also cancels waits.
 *
 * BUSY means the finite budget expired. Close is idempotent, makes every later
 * operation CANCELLED, and cancels pending waits; queues do not drain on close.
 * Timeout/close leaves outputs and payload unchanged. Native service failures
 * are returned; an unlock failure may follow an already committed operation.
 * No fairness among waiters is promised. Workers use only the permitted ID6
 * stop/sleep/mutex operations: no allocation, newlib, file or UI access. */
ax_status ax_sync_init(struct ax_sync*, const struct ax_api*);

ax_status ax_sync_semaphore_init(struct ax_sync_semaphore*, const struct ax_sync*, ax_u32 initial,
                                 ax_u32 limit);
ax_status ax_sync_semaphore_take(struct ax_sync_semaphore*, ax_u32 amount, ax_u32 wait_ticks);
ax_status ax_sync_semaphore_give(struct ax_sync_semaphore*, ax_u32 amount, ax_u32 wait_ticks);
ax_status ax_sync_semaphore_close(struct ax_sync_semaphore*, ax_u32 wait_ticks);
ax_status ax_sync_semaphore_destroy(struct ax_sync_semaphore*);

/* Fixed-size FIFO items. storage_bytes must cover capacity * item_bytes;
 * put/get buffers contain one complete item and are disjoint from storage. */
ax_status ax_sync_queue_init(struct ax_sync_queue*, const struct ax_sync*, void* storage,
                             ax_u32 storage_bytes, ax_u32 capacity, ax_u32 item_bytes);
ax_status ax_sync_queue_put(struct ax_sync_queue*, const void* item, ax_u32 wait_ticks);
ax_status ax_sync_queue_get(struct ax_sync_queue*, void* item, ax_u32 wait_ticks);
ax_status ax_sync_queue_close(struct ax_sync_queue*, ax_u32 wait_ticks);
ax_status ax_sync_queue_destroy(struct ax_sync_queue*);

ax_status ax_sync_events_init(struct ax_sync_events*, const struct ax_sync*, ax_u32 initial);
ax_status ax_sync_events_set(struct ax_sync_events*, ax_u32 bits, ax_u32 wait_ticks);
ax_status ax_sync_events_clear(struct ax_sync_events*, ax_u32 bits, ax_u32 wait_ticks);
/* all/consume are 0 or 1. Success returns matching bits; consume clears exactly
 * those bits atomically. Repeated sets coalesce, so this is not a counter. */
ax_status ax_sync_events_wait(struct ax_sync_events*, ax_u32 mask, ax_u32 all, ax_u32 consume,
                              ax_u32 wait_ticks, ax_u32* observed);
ax_status ax_sync_events_close(struct ax_sync_events*, ax_u32 wait_ticks);
ax_status ax_sync_events_destroy(struct ax_sync_events*);

/* init creates only a control mutex. start explicitly creates one native task
 * with the requested stack (>=AX_THREAD_MIN_STACK, aligned to 8). It sets bits
 * on destination after first_ticks (>0); period_ticks=0 is one-shot, otherwise
 * each subsequent delay starts AFTER notification (no catch-up or clock phase).
 * Notifications coalesce; a closed destination or service error ends the task.
 * Posting allows one retry tick. A contended destination can therefore end the
 * worker with BUSY; join exposes the result rather than silently dropping it.
 * Only foreground calls start/stop/join/destroy. stop requests cooperative
 * exit; an already in-flight notification can finish before join. join consumes
 * the task handle only on success. A timer can restart after successful join.
 * Failed create may retain a native task without a public handle: retain both
 * timer and destination, and require successful destroy/reinit before retrying.
 * BUSY destroy leaves ownership intact for retry or invocation cleanup. */
ax_status ax_sync_timer_init(struct ax_sync_timer*, const struct ax_sync*);
ax_status ax_sync_timer_start(struct ax_sync_timer*, struct ax_sync_events* destination,
                              ax_u32 bits, ax_u32 first_ticks, ax_u32 period_ticks,
                              ax_u32 stack_bytes);
ax_status ax_sync_timer_stop(struct ax_sync_timer*, ax_u32 wait_ticks);
ax_status ax_sync_timer_join(struct ax_sync_timer*, ax_u32 wait_ticks, ax_i32* result);
ax_status ax_sync_timer_destroy(struct ax_sync_timer*);

#ifdef __cplusplus
}
#endif
#endif
