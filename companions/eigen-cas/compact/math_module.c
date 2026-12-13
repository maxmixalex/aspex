/* SPDX-License-Identifier: GPL-2.0-or-later
 * Each build links one complete newlib math closure. It owns no heap and
 * returns the binary64 value before its code or constants are unloaded. */
#include <math.h>
#include <stdint.h>
#ifdef CAS_MATH_INTERNAL_UNARY
extern double CAS_MATH_FUNCTION(double);
#endif
static int error_number;
int* __errno(void) {
  return &error_number;
}
int32_t cas_math_entry(double a, double b, double* result) {
  if (!result)
    return -1;
#ifdef CAS_MATH_FINITE_INPUT
  if (!isfinite(a))
    return -1;
#endif
#if defined(CAS_MATH_INTEGER_ORDER)
  if (!(b >= -4096 && b <= 4096) || b != (int)b)
    return -1;
  *result = CAS_MATH_FUNCTION((int)b, a);
#elif defined(CAS_MATH_BINARY)
  *result = CAS_MATH_FUNCTION(a, b);
#else
  (void)b;
  *result = CAS_MATH_FUNCTION(a);
#endif
  return 0;
}
