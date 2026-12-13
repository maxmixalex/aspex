#ifndef ASPEX_STOCK_FS_BORROW_INTERNAL_H
#define ASPEX_STOCK_FS_BORROW_INTERNAL_H
#include "ax_stock_fs_borrow.h"

/* Resident transaction components only, never an application interface.
 * A fresh scope retains the original authority while the child busy guard
 * covers one synchronous native callback. Publish acquired handles before
 * ending that scope; end performs another real lease check. */
struct ax_stock_fs_io {
  struct ax_stock_fs_borrow* child;
  struct ax_stock_journal* parent;
  uint32_t epoch, active;
};
int32_t ax_stock_fs_io_begin(struct ax_stock_fs_borrow*, struct ax_stock_fs_io*);
int32_t ax_stock_fs_io_end(struct ax_stock_fs_io*, int32_t status);
/* Error authority was captured by the resident owner before callbacks. A
 * substituted child parent never redirects this retained responsibility. */
int32_t ax_stock_fs_retain_error(struct ax_stock_fs_borrow*, struct ax_stock_journal*, int32_t);
#endif
