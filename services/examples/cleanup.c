#include "aspex.h"
static __attribute__((noinline)) ax_status require_api(const struct ax_api *api)
{
    const ax_u32 caps = AX_CAP_INTEGER | AX_CAP_MEMORY | AX_CAP_APP_FILES | AX_CAP_DIRECT_GRAPHICS |
                        AX_CAP_MANAGED_GRAPHICS;
    if (!api || api->magic != AX_API_MAGIC || api->major != 1 || api->minor < 3 ||
        api->size < sizeof(*api) || !api->context || (api->capabilities & caps) != caps)
        return AX_E_ABI;
    return AX_OK;
}
/* Deliberately leaves one file, one allocation and managed graphics to Core.
 * first=0 returns normally, first=1 returns an app error after acquiring the
 * resources; second chooses the private data slot. Both paths must clean up. */
ax_status axf_app_entry(const struct ax_api *api, const struct ax_call *call, struct ax_result *out)
{
    ax_u32 fail, slot;
    if (!call || !out)
        return AX_E_ARGUMENT;
    ax_status rc = require_api(api);
    if (rc)
        return rc;
    if (call->argc != 2 || api->read_u31(call->argv[0], &fail) ||
        api->read_u31(call->argv[1], &slot) || fail > 1 || slot > 255)
        return AX_E_ARGUMENT;
    ax_u8 *buffer = api->mem_alloc(api->context, 32);
    if (!buffer)
        return AX_E_RESOURCE;
    for (ax_u32 i = 0; i < 32; ++i)
        buffer[i] = (ax_u8)(i + 1);
    ax_i32 h = api->file_open(api->context, slot, AX_FILE_WRITE);
    if (h < 0)
        return h;
    if (api->file_write(api->context, h, buffer, 32) != 32)
        return AX_E_IO;
    void *surface = api->managed_surface(api->context);
    if (!surface)
        return AX_E_UNAVAILABLE;
    api->line(surface, 40, 40, 200, 40, 7);
    api->pixel(surface, 120, 60, 7);
    if (fail)
        return AX_E_CANCELLED;
    out->kind = AX_RESULT_U32;
    out->value.number = 528;
    return AX_OK;
}
