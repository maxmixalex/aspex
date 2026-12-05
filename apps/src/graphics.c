#include "common.h"
/* Direct native drawing derived from Phase V ASPEXGFX. G0 is borrowed for
 * this invocation. Ordinary keys switch the marker; ON/C cancels. Both the
 * deadline and cycle count are finite, and every acquired-surface path redraws. */
ax_status axf_app_entry(const struct ax_api *api, const struct ax_call *call, struct ax_result *out)
{
    ax_status rc =
        ax_check(api, call, out, AX_CAP_INTEGER | AX_CAP_TIME_KEY | AX_CAP_DIRECT_GRAPHICS);
    ax_u32 timeout, position;
    if (rc != AX_OK)
        return rc;
    if (api->read_u31(call->argv[0], &timeout) || api->read_u31(call->argv[1], &position) ||
        timeout > 30000 || timeout < 10 || position > 1)
        return AX_E_ARGUMENT;
    void *surface = api->surface();
    if (!surface)
        return AX_E_UNAVAILABLE;
    api->line(surface, 32, 28, 223, 28, 7);
    api->line(surface, 223, 28, 223, 84, 7);
    api->line(surface, 223, 84, 32, 84, 7);
    api->line(surface, 32, 84, 32, 28, 7);
    ax_u32 started = api->time_now(), moves = 0, status = 0x200;
    for (ax_u32 cycles = 0; cycles < 64; ++cycles)
    {
        ax_i32 x = position ? 176 : 64;
        api->line(surface, x, 48, x + 16, 48, 7);
        api->line(surface, x + 16, 48, x + 16, 64, 7);
        api->line(surface, x + 16, 64, x, 64, 7);
        api->line(surface, x, 64, x, 48, 7);
        api->pixel(surface, x + 8, 56, 7);
        ax_u32 key = AX_KEY_INTERNAL, elapsed = api->time_now() - started;
        while (key == AX_KEY_INTERNAL && elapsed < timeout)
        {
            key = api->key_wait(timeout - elapsed);
            elapsed = api->time_now() - started;
        }
        if (key == AX_KEY_ON_C)
        {
            status = 0x100;
            break;
        }
        if (key == AX_KEY_NONE || elapsed >= timeout)
            break;
        api->line(surface, x, 48, x + 16, 48, 0);
        api->line(surface, x + 16, 48, x + 16, 64, 0);
        api->line(surface, x + 16, 64, x, 64, 0);
        api->line(surface, x, 64, x, 48, 0);
        api->pixel(surface, x + 8, 56, 0);
        position ^= 1;
        ++moves;
    }
    api->redraw(surface);
    out->kind = AX_RESULT_U32;
    out->value.number = status + moves;
    return AX_OK;
}
