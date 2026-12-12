#ifndef ASPEX_STOCK_WORKER_NATIVE_H
#define ASPEX_STOCK_WORKER_NATIVE_H
#include "ax_stock_boot_quiet.h"
int32_t ax_swl_enter(uint32_t* saved);
void ax_swl_leave(uint32_t saved);
int32_t ax_swl_capture(struct ax_stock_boot_snapshot*);
int32_t ax_swl_suspend(uint32_t task);
int32_t ax_swl_resume(uint32_t task);
#endif
