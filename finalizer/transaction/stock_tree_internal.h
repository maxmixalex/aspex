#ifndef ASPEX_STOCK_TREE_INTERNAL_H
#define ASPEX_STOCK_TREE_INTERNAL_H
#include "ax_stock_tree.h"
int32_t ax_stock_tree_verify_native(struct ax_stock_inventory*,
                                    const struct ax_stock_inventory_member*, uint32_t,
                                    const uint8_t*, const struct ax_stock_tree_member*, uint32_t,
                                    struct ax_stock_producer_fence*,
                                    struct ax_stock_worker_continuity*, uint32_t);
#endif
