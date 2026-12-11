#ifndef ASPEX_STOCK_NAME_OPAQUE_H
#define ASPEX_STOCK_NAME_OPAQUE_H
#include "ax_archive_v2.h"
/* The previously captured opaque-name case is read through its exact safe SFN
 * only. This does not make U+FFFF a filename component or reinterpret the raw
 * long name. Every LFN byte remains part of the bound identity. All malformed
 * header/padding/redundancy cases are rejected, including unrelated defects in
 * a name that also happens to contain U+FFFF. */
static inline uint32_t ax_stock_opaque_sfn_only(const struct ax_archive_v2_names* names,
                                                const uint8_t* const* nearest, uint32_t count) {
  static const uint8_t positions[13] = {1, 3, 5, 7, 9, 14, 16, 18, 20, 22, 24, 28, 30};
  if (names->chain_status != AX_ARCHIVE_V2_UNRESOLVED_LFN ||
      names->reason != AX_ARCHIVE_V2_NAME_LENGTH || !count || count > 20u)
    return 0;
  uint32_t length = 0, terminated = 0, opaque = 0, last = 0;
  for (uint32_t i = 0; i < count; ++i)
    for (uint32_t j = 0; j < 13; ++j) {
      const uint8_t* p = nearest[i] + positions[j];
      uint32_t ch = (uint32_t)p[0] | (uint32_t)p[1] << 8;
      if (terminated) {
        if (ch != 0xffffu)
          return 0;
      } else if (!ch)
        terminated = 1;
      else {
        if (++length > 255u || ch < 32u || ch == '"' || ch == '*' || ch == '/' || ch == ':' ||
            ch == '<' || ch == '>' || ch == '?' || ch == '\\' || ch == '|')
          return 0;
        opaque |= ch == 0xffffu;
        last = ch;
      }
    }
  return opaque && length && (length + 12u) / 13u == count && last != ' ' && last != '.';
}
#endif
