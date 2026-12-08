#ifndef ASPEX_SDK_TEXT_SERVICE_H
#define ASPEX_SDK_TEXT_SERVICE_H
#include "aspex.h"

/* Optional text service version 1. A single-line call accepts at
 * most 255 Unicode scalars, 1020 UTF-8 bytes and 510 UTF-16 units. Longer text
 * requires explicit caller layout/chunking. Nothing is silently discarded.
 * C0/C1 controls (including NUL, CR, LF and TAB) are rejected. No normalization,
 * shaping or bidi algorithm is supplied. All pointers denote valid, disjoint
 * extents and input/backend data stay immutable throughout the synchronous call.
 * Invalid input/arguments never paint; an unexpected backend failure can leave
 * a painted prefix, but every successful begin is paired with end. */
#define AX_TEXT_VERSION 1u
#define AX_TEXT_FONT_SMALL 1u
#define AX_TEXT_FONT_LARGE 2u
#define AX_TEXT_MAX_SCALARS 255u
#define AX_TEXT_MAX_BYTES (AX_TEXT_MAX_SCALARS * 4u)
#define AX_TEXT_MAX_UTF16 (AX_TEXT_MAX_SCALARS * 2u)
#define AX_TEXT_MISSING_ERROR 0u
#define AX_TEXT_MISSING_QUESTION 1u
#define AX_TEXT_ELLIPSIS 1u
#define AX_TEXT_TRUNCATED 1u
#define AX_TEXT_USED_ELLIPSIS 2u

struct ax_text_style {
  /* Logical 0-white..7-black; the Rev19148 output adapter quantizes to the
   * current packed LCD mode's four levels. This is not raw panel encoding. */
  ax_u32 size, font, shade, missing, flags;
};
struct ax_text_rect {
  ax_u32 size;
  ax_i32 x, y;
  ax_u32 width, height;
};
struct ax_text_font_info {
  ax_u32 size, font, line_height, baseline;
};
struct ax_text_language_info {
  ax_u32 size;
  /* Copied BCP 47 tag, including NUL: en, zh-Hans, fr, de, es, nl or it.
   * Reports the verified original OS setting, not an app/Shell preference.
   * Unknown or unreadable settings return unavailable; output is unchanged. */
  char tag[8];
};
struct ax_text_metrics {
  ax_u32 size, scalar_count, utf16_units, missing_count;
  /* Full advance and half-open ink bounds are relative to the text origin. */
  ax_u32 advance;
  ax_i32 ink_left, ink_top, ink_right, ink_bottom;
  /* fit_* describe the retained input prefix. draw_advance includes ellipsis.
   * fit_bytes is an original UTF-8 boundary. missing_count covers ALL input. */
  ax_u32 fit_scalars, fit_bytes, fit_advance, draw_advance, flags;
};

/* query_service payload. The Runtime supplies invocation-owned context;
 * no function accepts a caller-chosen original surface or a stock pointer. */
struct ax_text_service {
  ax_u32 size, version;
  ax_status (*font_info)(void*, ax_u32, struct ax_text_font_info*);
  ax_status (*measure)(void*, const char*, ax_u32, const struct ax_text_style*, ax_u32,
                       struct ax_text_metrics*);
  ax_status (*draw)(void*, const char*, ax_u32, const struct ax_text_style*,
                    const struct ax_text_rect*, struct ax_text_metrics*);
  ax_status (*current_language)(void*, struct ax_text_language_info*);
};
#if defined(__SIZEOF_POINTER__) && __SIZEOF_POINTER__ == 4
#ifdef __cplusplus
#define AX_TEXT_ASSERT static_assert
#else
#define AX_TEXT_ASSERT _Static_assert
#endif
AX_TEXT_ASSERT(sizeof(struct ax_text_style) == 20 && sizeof(struct ax_text_rect) == 20,
               "text request ABI");
AX_TEXT_ASSERT(sizeof(struct ax_text_font_info) == 16 &&
                   sizeof(struct ax_text_language_info) == 12 &&
                   sizeof(struct ax_text_metrics) == 56,
               "text result ABI");
AX_TEXT_ASSERT(sizeof(struct ax_text_service) == 24, "text table ABI");
#undef AX_TEXT_ASSERT
#endif

#endif
