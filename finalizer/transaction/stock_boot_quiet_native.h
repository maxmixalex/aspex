#ifndef ASPEX_STOCK_BOOT_QUIET_NATIVE_H
#define ASPEX_STOCK_BOOT_QUIET_NATIVE_H
#include "ax_stock_boot_quiet.h"
int32_t ax_sbq_capture(struct ax_stock_boot_snapshot*);
/* Internal RAM sampler. Caller owns the original interrupt critical section. */
int32_t ax_sbq_capture_locked(struct ax_stock_boot_snapshot*);
int32_t ax_sbq_wait_one_tick(void);
#endif
