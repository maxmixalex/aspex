#include "stock_profile.h"
#include "internal.h"
#include "aspex_boot.h"

/* Keep the bootstrap entry and direct original-OS calls in an opaque ARM
 * unit. The synchronous session owns all lifetimes in portable Thumb/LTO
 * code; neither a firmware call nor its return crosses an optimized tail call.
 */
uintptr_t ax_runtime_dispatch(const struct ax_boot_api* boot,
                              const struct ax_boot_request* request) {
  return ax_runtime_session(boot, request);
}

void ax_runtime_dispose_object(void* object) {
  ((void (*)(void*))AX_STOCK(OBJECT_DISPOSE))(object);
}
