#ifndef ASPEX_NATIVE_APP_COMMON_H
#define ASPEX_NATIVE_APP_COMMON_H
#include "aspex.h"
/* An explicit internal call also preserves link relocation provenance even
 * for the smallest app, which otherwise contains only indirect API calls. */
static __attribute__((noinline)) ax_status ax_check(const struct ax_api *api,
                                                    const struct ax_call *call,
                                                    struct ax_result *out, ax_u32 required)
{
    if (!api || !call || !out || call->argc != 2 || !call->argv)
        return AX_E_ARGUMENT;
    if (api->magic != AX_API_MAGIC || api->major != AX_ABI_MAJOR || api->minor < 2u ||
        api->size < 68u || !api->negotiate)
        return AX_E_ABI;
    return api->negotiate(AX_ABI_MAJOR, 2u, AX_REV19148, required);
}
#endif
