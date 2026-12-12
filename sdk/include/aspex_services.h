#ifndef ASPEX_SDK_SYSTEM_SERVICES_H
#define ASPEX_SDK_SYSTEM_SERVICES_H
#include "aspex.h"

/* An ABI 1.7 application may use this helper for optional discovery without
 * raising its minimum ABI. Always handle AX_E_UNAVAILABLE, and inspect the
 * returned service version, table_bytes and flags before calling its table. */
static inline ax_status aspex_query_service(const struct ax_api* api, ax_u32 id, ax_u32 version,
                                            struct ax_service* result) {
  if (!api || api->magic != AX_API_MAGIC || api->major != 1 || api->minor < 8 ||
      api->size < AX_API_V1_8_BYTES || !(api->capabilities & AX_CAP_SYSTEM_SERVICES) ||
      !api->query_service)
    return AX_E_UNAVAILABLE;
  return api->query_service(api->context, id, version, result);
}
#endif
