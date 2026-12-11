#include "stock_profile.h"
#include "threads.h"
#include <stdint.h>

#ifdef ASPEX_EXPERIMENTAL_THREADS
/* Exact revision19148 original ThreadX objects, independently verified from
 * constructors and callers. These are opaque storage, not a bundled RTOS. */
struct stock_task {
  volatile ax_u32 word[39];
};
struct stock_mutex {
  volatile ax_u32 word[11];
};
static ax_u32 enter(void) {
  return ((ax_u32 (*)(void))AX_STOCK(CRITICAL_ENTER))();
}
static void leave(ax_u32 saved) {
  ((void (*)(ax_u32))AX_STOCK(CRITICAL_LEAVE))(saved);
}
static void* current(void) {
  return ((void* (*)(void))AX_STOCK(TASK_CURRENT))();
}
static ax_status priority(void* object, ax_u32* output) {
  const struct stock_task* task = object;
  if (!task || task->word[0] != 0x54485244u || task->word[12] >= 32)
    return AX_E_FIRMWARE;
  *output = task->word[12];
  return AX_OK;
}
static ax_status create(void* control, void (*entry)(void*), void* argument, void* stack,
                        ax_u32 bytes, ax_u32 level) {
  ax_u32 status = ((ax_u32 (*)(void*, const char*, void (*)(void*), void*, void*, ax_u32, ax_u32,
                               ax_u32, ax_u32, ax_u32))AX_STOCK(TASK_CREATE))(
      control, "Aspex worker", entry, argument, stack, bytes, level, level, 1, 0);
  return status ? AX_E_IO : AX_OK;
}
static ax_status resume(void* control) {
  return ((ax_u32 (*)(void*))AX_STOCK(TASK_RESUME))(control) ? AX_E_IO : AX_OK;
}
static ax_status abort_unstarted(void* control) {
  struct stock_task* task = control;
  if (task->word[13] != 3 || task->word[1] || task == current())
    return AX_E_BUSY;
  return ((ax_u32 (*)(void*))AX_STOCK(TASK_ABORT_UNSTARTED))(control) ? AX_E_IO : AX_OK;
}
static int retired(void* control) {
  struct stock_task* task = control;
  ax_u32 saved = enter();
  /* The original scheduler's execute pointer must no longer name this task. */
  // NOLINTBEGIN(clang-analyzer-core.FixedAddressDereference)
  int done = task->word[0] == 0x54485244u && (task->word[13] == 1 || task->word[13] == 2) &&
             !task->word[15] && task != current() &&
             (uintptr_t)task != *(volatile ax_u32*)AX_STOCK(TASK_EXECUTE_POINTER);
  // NOLINTEND(clang-analyzer-core.FixedAddressDereference)
  leave(saved);
  return done;
}
static ax_status destroy(void* control) {
  if (!retired(control))
    return AX_E_BUSY;
  return ((ax_u32 (*)(void*))AX_STOCK(TASK_DESTROY))(control) ? AX_E_IO : AX_OK;
}
static ax_status sleep_ticks(ax_u32 ticks) {
  return ((ax_u32 (*)(ax_u32))AX_STOCK(SLEEP_TICKS))(ticks) ? AX_E_IO : AX_OK;
}
static ax_status mutex_create(void* control) {
  return ((ax_u32 (*)(void*, const char*, ax_u32))AX_STOCK(MUTEX_CREATE))(control, "Aspex mutex", 1)
             ? AX_E_IO
             : AX_OK;
}
static ax_status mutex_destroy(void* control) {
  return ((ax_u32 (*)(void*))AX_STOCK(MUTEX_DESTROY))(control) ? AX_E_IO : AX_OK;
}
static ax_status mutex_lock(void* control, ax_u32 wait) {
  ax_u32 result = ((ax_u32 (*)(void*, ax_u32))AX_STOCK(MUTEX_LOCK))(control, wait);
  return !result ? AX_OK : result == 29 ? AX_E_BUSY : AX_E_IO;
}
static ax_status mutex_unlock(void* control) {
  ax_u32 result = ((ax_u32 (*)(void*))AX_STOCK(MUTEX_UNLOCK))(control);
  return !result ? AX_OK : result == 30 ? AX_E_HANDLE : AX_E_IO;
}
static void* mutex_owner(void* control) {
  const struct stock_mutex* mutex = control;
  ax_u32 saved = enter();
  /* Original 32-bit mutex layout stores its owner address in word three. */
  // NOLINTNEXTLINE(performance-no-int-to-ptr)
  void* owner = mutex->word[2] ? (void*)(uintptr_t)mutex->word[3] : (void*)0;
  leave(saved);
  return owner;
}
static int mutex_idle(void* control) {
  const struct stock_mutex* mutex = control;
  ax_u32 saved = enter();
  int idle = mutex->word[0] == 0x4d555445u && !mutex->word[2] && !mutex->word[8];
  leave(saved);
  return idle;
}
const struct ax_thread_backend ax_stock_threads = {sizeof(struct stock_task),
                                                   sizeof(struct stock_mutex),
                                                   current,
                                                   priority,
                                                   create,
                                                   resume,
                                                   abort_unstarted,
                                                   retired,
                                                   destroy,
                                                   sleep_ticks,
                                                   enter,
                                                   leave,
                                                   mutex_create,
                                                   mutex_destroy,
                                                   mutex_lock,
                                                   mutex_unlock,
                                                   mutex_owner,
                                                   mutex_idle};
#endif
