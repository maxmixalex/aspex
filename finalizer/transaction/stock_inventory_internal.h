#ifndef ASPEX_STOCK_INVENTORY_INTERNAL_H
#define ASPEX_STOCK_INVENTORY_INTERNAL_H
#include "ax_stock_inventory.h"
/* Only the explicit native tree verifier invokes this after complete tree
 * observation. Public legacy inventory entries always pass zero directories. */
int32_t ax_stock_inventory_verify_root_census(struct ax_stock_inventory*,
                                              const struct ax_stock_inventory_member*, uint32_t,
                                              const uint8_t*, uint32_t, uint8_t[32], uint32_t);
#endif
