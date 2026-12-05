#include "stock_storage.h"
#include "stock19148_profile.h"

__attribute__((noinline)) int32_t ax_stock_storage_sync(void)
{
    int32_t status = ((int32_t (*)(void))AX19148_STORAGE_CACHE_FLUSH)();
    if (status)
        return status;
    return ((int32_t (*)(void))AX19148_STORAGE_MEDIA_FLUSH)();
}
