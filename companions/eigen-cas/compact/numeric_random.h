/* SPDX-License-Identifier: GPL-2.0-or-later
 * Pinned newlib rand's 64-bit generator, without the unrelated _reent state.
 * This is a numerical search generator, never a security primitive. */
#ifndef EIGEN_COMPACT_NUMERIC_RANDOM_H
#define EIGEN_COMPACT_NUMERIC_RANDOM_H
#include <stdint.h>
static inline uint32_t cas_numeric_random(uint64_t* state) {
  *state = *state * UINT64_C(6364136223846793005) + 1;
  return (uint32_t)(*state >> 32) & UINT32_C(0x7fffffff);
}
#endif
