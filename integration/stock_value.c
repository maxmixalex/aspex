#include "stock_value.h"

static int digit(ax_u16 c)
{
    if (c >= '0' && c <= '9')
        return c - '0';
    if (c >= 'A' && c <= 'F')
        return c - 'A' + 10;
    if (c >= 'a' && c <= 'f')
        return c - 'a' + 10;
    return -1;
}

ax_i32 ax_stock_hex(const ax_value *value, ax_u8 *out, ax_u32 capacity)
{
    const ax_u8 *object = (const ax_u8 *)value;
    if (!object || object[0] != AX_VALUE_STRING || !out)
        return -1;
    ax_u32 units = *(const ax_u16 *)(object + 4);
    if ((units & 1u) || units / 2u > capacity)
        return -1;
    const ax_u16 *text = (const ax_u16 *)(object + 6);
    for (ax_u32 i = 0; i < units; i += 2)
    {
        int a = digit(text[i]), b = digit(text[i + 1]);
        if (a < 0 || b < 0)
            return -1;
        out[i / 2u] = (ax_u8)((a << 4) | b);
    }
    return (ax_i32)(units / 2u);
}
