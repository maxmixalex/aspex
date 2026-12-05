#include "common.h"
/* Per-load data/BSS. The pointer must be relocated by Core, and every fresh
 * invocation must receive zeroed BSS. This is not retained runtime state. */
static ax_u32 entry_visits;
static volatile struct
{
    ax_u32 cookie;
    ax_u32 *visits;
} state = {0x4e554d31u, &entry_visits};
/* The whole app is independent of Core. This is the existing C03 scalar
 * addition: two exact nonnegative integers <=INT32_MAX give a uint32 sum. */
ax_status axf_app_entry(const struct ax_api *api, const struct ax_call *call, struct ax_result *out)
{
    ax_status status = ax_check(api, call, out, AX_CAP_INTEGER);
    ax_u32 a, b;
    if (status != AX_OK)
        return status;
    if (state.cookie != 0x4e554d31u || *state.visits != 0)
        return AX_E_ABI;
    *state.visits = 1;
    if (api->read_u31(call->argv[0], &a) || api->read_u31(call->argv[1], &b))
        return AX_E_ARGUMENT;
    out->kind = AX_RESULT_U32;
    out->value.number = a + b;
    return AX_OK;
}
