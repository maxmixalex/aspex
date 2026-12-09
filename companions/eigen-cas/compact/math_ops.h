/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef EIGEN_COMPACT_MATH_H
#define EIGEN_COMPACT_MATH_H
#include <stdint.h>
enum cas_math_operation {
  CAS_MATH_ACOS,
  CAS_MATH_ASIN,
  CAS_MATH_ATAN,
  CAS_MATH_COS,
  CAS_MATH_COSH,
  CAS_MATH_SIN,
  CAS_MATH_SINH,
  CAS_MATH_TAN,
  CAS_MATH_TANH,
  CAS_MATH_EXP,
  CAS_MATH_LOG,
  CAS_MATH_POW,
  CAS_MATH_SQRT,
  CAS_MATH_CEIL,
  CAS_MATH_FLOOR,
  CAS_MATH_FABS,
  CAS_MATH_FMOD,
  CAS_MATH_ATAN2,
  CAS_MATH_ERF,
  CAS_MATH_ERFC,
  CAS_MATH_JN,
  CAS_MATH_YN,
  CAS_MATH_TGAMMA,
  CAS_MATH_COUNT
};
typedef int32_t (*cas_math_fn)(double, double, double*);
#endif
