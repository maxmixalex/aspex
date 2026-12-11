#include "stock_storage.h"
#include "stock_profile.h"

__attribute__((noinline)) int32_t ax_stock_storage_sync(void) {
  int32_t status = ((int32_t (*)(void))AX_STOCK(STORAGE_CACHE_FLUSH))();
  if (status)
    return status;
  return ((int32_t (*)(void))AX_STOCK(STORAGE_MEDIA_FLUSH))();
}
