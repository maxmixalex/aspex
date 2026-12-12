#include "stock_profile.h"
#include "stock_worker_native.h"
#include "stock_boot_quiet_native.h"

int32_t ax_swl_enter(uint32_t* saved) {
  if (!saved)
    return -1;
  *saved = ((uint32_t (*)(void))AX_STOCK(CRITICAL_ENTER))();
  __asm__ volatile("" ::: "memory");
  if ((*saved & 31u) == 19u && !(*saved & 128u))
    return 0;
  ((void (*)(uint32_t))AX_STOCK(CRITICAL_LEAVE))(*saved);
  return -1;
}
void ax_swl_leave(uint32_t saved) {
  __asm__ volatile("" ::: "memory");
  ((void (*)(uint32_t))AX_STOCK(CRITICAL_LEAVE))(saved);
}
int32_t ax_swl_capture(struct ax_stock_boot_snapshot* s) {
  return ax_sbq_capture_locked(s);
}
int32_t ax_swl_suspend(uint32_t task) {
  /* State 5 -> state 5, delayed suspension +56 = 1, return 0. */
  return ((int32_t (*)(uint32_t))AX_STOCK(TASK_SUSPEND))(task);
}
int32_t ax_swl_resume(uint32_t task) {
  /* Still state 5 -> clear delayed suspension +56, return TX_SUSPEND_LIFTED
   * (25). Return 0 would mean a different ready/suspended lifecycle. */
  return ((int32_t (*)(uint32_t))AX_STOCK(TASK_RESUME))(task);
}
