#ifndef ASPEX_STOCK_CONTINUITY_NATIVE_H
#define ASPEX_STOCK_CONTINUITY_NATIVE_H
#include "ax_stock_worker_continuity.h"
/* Bounded original RAM reads only; the caller owns the IRQ critical section. */
int32_t ax_swc_capture(struct ax_stock_continuity_snapshot*);
#endif
