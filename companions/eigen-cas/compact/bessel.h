/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef EIGEN_COMPACT_BESSEL_H
#define EIGEN_COMPACT_BESSEL_H
#include <stdint.h>
#define CAS_BESSEL_VERSION 0x00010002u
#define CAS_BESSEL_CACHE 8u
#define CAS_BESSEL_NEED_SCALAR 1
enum cas_bessel_kind {
  CAS_BESSEL_JN,
  CAS_BESSEL_YN,
  CAS_BESSEL_BASE_J0,
  CAS_BESSEL_BASE_J1,
  CAS_BESSEL_BASE_Y0,
  CAS_BESSEL_BASE_Y1,
  CAS_BESSEL_TGAMMA
};
enum cas_bessel_dependency {
  CAS_BESSEL_J0,
  CAS_BESSEL_J1,
  CAS_BESSEL_Y0,
  CAS_BESSEL_Y1,
  CAS_BESSEL_LOG,
  CAS_BESSEL_SIN,
  CAS_BESSEL_COS,
  CAS_BESSEL_SQRT,
  CAS_BESSEL_EXP,
  CAS_BESSEL_DEPENDENCIES
};
struct cas_bessel_value {
  uint32_t dependency, reserved;
  double argument, value;
};
/* Only values survive unloading. The jump frame and every code/data pointer
 * belong to one active parent entry and are retired before it returns. */
struct cas_bessel_request {
  uint32_t version, bytes, kind, cache_count;
  double argument, order, result;
  uint32_t wanted, reserved;
  double wanted_argument;
  struct cas_bessel_value cache[CAS_BESSEL_CACHE];
};
static inline int cas_bessel_same_double(double a, double b) {
  union {
    double value;
    uint32_t word[2];
  } left = {a}, right = {b};
  return left.word[0] == right.word[0] && left.word[1] == right.word[1];
}
typedef int32_t (*cas_bessel_fn)(struct cas_bessel_request*);
int32_t cas_bessel_entry(struct cas_bessel_request*);
#endif
