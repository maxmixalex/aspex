#ifndef ASPEX_STOCK_VALUE_H
#define ASPEX_STOCK_VALUE_H
#include "aspex.h"
/* Rev 19148 type-2 strings: uint16 length at +4, UTF-16 contents at +6.
 * Decode a bounded hexadecimal transport block without retaining the value.
 * A negative result means invalid type, length or character. */
ax_i32 ax_stock_hex(const ax_value *, ax_u8 *, ax_u32 capacity);
#endif
