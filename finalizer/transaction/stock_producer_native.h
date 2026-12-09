#ifndef ASPEX_STOCK_PRODUCER_NATIVE_H
#define ASPEX_STOCK_PRODUCER_NATIVE_H
#include "ax_stock_producer_fence.h"
/* Caller already owns the original IRQ critical section. */
int32_t ax_spf_capture(struct ax_stock_producer_snapshot*);
/* Returns the original prior-enable bit. Caller validates it exactly. */
int32_t ax_spf_enable(uint32_t source, uint32_t enabled);
#endif
