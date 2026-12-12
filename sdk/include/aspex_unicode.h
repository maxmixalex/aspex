#ifndef ASPEX_SDK_UNICODE_H
#define ASPEX_SDK_UNICODE_H
#include "aspex.h"
#ifdef __cplusplus
extern "C" {
#endif

/* Pure, bounded Unicode encoding helpers. No allocation, firmware call,
 * locale, font, normalization or replacement policy is involved. UTF-16
 * means arrays of native ax_u16 code units, not a serialized byte order.
 * Embedded U+0000, BOMs, noncharacters and unassigned scalars are preserved.
 * Surrogate scalar values and values above U+10FFFF are rejected.
 *
 * All lengths exclude any implicit terminator: none is read or written.
 * The caller supplies readable/writable extents and keeps input unchanged
 * for the whole call. Input, output and result pointers must not overlap.
 * These helpers do not validate arbitrary pointers or original OS objects.
 *
 * On any error, output and result values remain unchanged. AX_E_ARGUMENT
 * means an invalid argument or malformed/incomplete encoding; AX_E_RANGE
 * means insufficient output capacity or a length not representable in u32.
 */

/* Decode exactly one scalar from the start of a nonempty bounded input.
 * Success sets scalar and the consumed byte/code-unit count. A suffix is
 * not examined. Errors consume nothing; the caller chooses recovery. */
ax_status aspex_utf8_decode(const char* input, ax_u32 bytes, ax_u32* scalar, ax_u32* consumed);
ax_status aspex_utf16_decode(const ax_u16* input, ax_u32 units, ax_u32* scalar, ax_u32* consumed);

/* Encode one scalar. output=NULL with capacity=0 is a sizing query.
 * Otherwise capacity is measured in bytes or UTF-16 code units. */
ax_status aspex_utf8_encode(ax_u32 scalar, char* output, ax_u32 capacity, ax_u32* written);
ax_status aspex_utf16_encode(ax_u32 scalar, ax_u16* output, ax_u32 capacity, ax_u32* written);

/* Convert the complete bounded input. The first pass validates and sizes
 * everything before any write, so a malformed suffix or short output does
 * not publish a partial conversion. output=NULL with capacity=0 validates
 * and measures. Empty input succeeds; input=NULL is allowed only then.
 * written is required and reports bytes/code units, never glyph count. */
ax_status aspex_utf8_to_utf16(const char* input, ax_u32 bytes, ax_u16* output, ax_u32 capacity,
                              ax_u32* written);
ax_status aspex_utf16_to_utf8(const ax_u16* input, ax_u32 units, char* output, ax_u32 capacity,
                              ax_u32* written);

#ifdef __cplusplus
}
#endif
#endif
