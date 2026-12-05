#ifndef ASPEX_STOCK_STORAGE_H
#define ASPEX_STOCK_STORAGE_H
#include <stdint.h>

/* Non-destructive Rev19148 storage barrier. Close each file whose completed
 * writes must be included first; this does not close other open handles.
 * First flush the original filesystem/cache, then
 * the original NAND NSSM/mapper state. Return the first nonzero original
 * status unchanged; do not invoke the media phase after a cache failure.
 *
 * The original media helper serializes access and leaves drives initialized.
 * Its NSSM loop does not propagate each internal merge status. A zero return
 * is therefore not a guarantee against every possible media failure; actual
 * cold-restart evidence is required separately. This is never shutdown. */
int32_t ax_stock_storage_sync(void);
#endif
