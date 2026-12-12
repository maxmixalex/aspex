/* SPDX-License-Identifier: MIT. Private, bounded display formatting. */
#ifndef ASPEX_DECIMAL_H
#define ASPEX_DECIMAL_H
#include "aspex.h"

/* Avoid importing integer-division helpers into small optional modules.
 * At most 90 subtractions, eleven caller-owned bytes, no allocation. */
static inline ax_u32 ax_decimal_u32(char output[11], ax_u32 value) {
  static const ax_u32 places[] = {1000000000u, 100000000u, 10000000u, 1000000u, 100000u,
                                  10000u,      1000u,      100u,      10u,      1u};
  ax_u32 at = 0;
  for (ax_u32 i = 0; i < 10u; ++i) {
    char digit = '0';
    while (value >= places[i]) {
      value -= places[i];
      ++digit;
    }
    if (digit != '0' || at || i == 9u)
      output[at++] = digit;
  }
  output[at] = 0;
  return at;
}
#endif
