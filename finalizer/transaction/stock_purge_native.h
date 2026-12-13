#ifndef ASPEX_STOCK_PURGE_NATIVE_H
#define ASPEX_STOCK_PURGE_NATIVE_H
#include <stdint.h>
/* One synchronous original API. Zero alone is success; any other return can
 * already have changed storage and retains the complete recovery owner. */
int32_t ax_sp_unlink(const uint16_t* exact_name);
#endif
