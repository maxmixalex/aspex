#include "aspex.h"
static __attribute__((noinline)) ax_status require_api(const struct ax_api *api)
{
    const ax_u32 caps = AX_CAP_INTEGER | AX_CAP_MEMORY | AX_CAP_APP_FILES;
    if (!api || api->magic != AX_API_MAGIC || api->major != 1 || api->minor < 3 ||
        api->size < sizeof(*api) || !api->context || (api->capabilities & caps) != caps)
        return AX_E_ABI;
    return AX_OK;
}
/* File slots are private to this app id and survive subsequent invocations.
 * Slot bit8 requests read-only verification; bit9 requests 8 bytes instead
 * of 16. The low8 bits select the file. Sum=n*seed+n*(n-1)/2 (seed<=240). */
ax_status axf_app_entry(const struct ax_api *api, const struct ax_call *call, struct ax_result *out)
{
    ax_u32 slot, seed;
    ax_i32 h, n;
    ax_status rc;
    if (!call || !out)
        return AX_E_ARGUMENT;
    rc = require_api(api);
    if (rc)
        return rc;
    if (call->argc != 2 || api->read_u31(call->argv[0], &slot) ||
        api->read_u31(call->argv[1], &seed) || slot > 1023 || seed > 240)
        return AX_E_ARGUMENT;
    ax_u32 count = (slot & 512u) ? 8u : 16u, readonly = slot & 256u;
    slot &= 255u;
    ax_u8 *buffer = api->mem_alloc(api->context, count);
    if (!buffer)
        return AX_E_RESOURCE;
    if (!readonly)
    {
        for (ax_u32 i = 0; i < count; ++i)
            buffer[i] = (ax_u8)(seed + i);
        h = api->file_open(api->context, slot, AX_FILE_WRITE);
        if (h < 0)
            return h;
        n = api->file_write(api->context, h, buffer, count);
        rc = api->file_close(api->context, h);
        if (n != (ax_i32)count || rc != AX_OK)
            return AX_E_IO;
        for (ax_u32 i = 0; i < count; ++i)
            buffer[i] = 0;
    }
    h = api->file_open(api->context, slot, AX_FILE_READ);
    if (h < 0)
        return h;
    n = api->file_read(api->context, h, buffer, count);
    if (n != (ax_i32)count)
        return AX_E_IO;
    ax_u8 tail;
    n = api->file_read(api->context, h, &tail, 1);
    rc = api->file_close(api->context, h);
    if (n != 0 || rc != AX_OK)
        return AX_E_IO;
    ax_u32 sum = 0;
    for (ax_u32 i = 0; i < count; ++i)
    {
        if (buffer[i] != (ax_u8)(seed + i))
            return AX_E_IO;
        sum += buffer[i];
    }
    rc = api->mem_free(api->context, buffer);
    if (rc)
        return rc;
    out->kind = AX_RESULT_U32;
    out->value.number = sum;
    return AX_OK;
}
