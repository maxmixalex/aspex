/* SPDX-License-Identifier: GPL-2.0-or-later
 * Numeric secant/deflation extracted from pinned Eigenmath nroots.cpp. The
 * arithmetic order, tolerances, degree and iteration bounds are retained.
 * The optional leaf owns this temporary state and returns all errors normally. */
#include "nroots_api.h"
#include "numeric_random.h"
#include <math.h>
#include <stddef.h>
#include <stdint.h>
#define DELTA 1.0e-6
#define EPSILON 1.0e-9
#define ABS(z) sqrt((z).r*(z).r + (z).i * (z).i)
static struct complex_pair {
  volatile double r, i;
} a, b, x, y, fa, fb, dx, df, c[CAS_NROOTS_MAX_COEFFICIENTS];
static uint64_t random_state;
/* The pinned newlib rand generator, with one private seed for each solve.
 * No newlib reentrancy object or allocation is retained by this leaf. */
static double random_value(void) {
  return 4.0 * (double)cas_numeric_random(&random_state) / 2147483647.0 - 2.0;
}
static int32_t poll(struct cas_nroots_request* request) {
  int32_t status = request->poll ? request->poll(request->context) : CAS_NR_OK;
  return status == CAS_NR_OK || status == CAS_NR_CANCELLED || status == CAS_NR_WORK_LIMIT
             ? status
             : CAS_NR_CALLBACK;
}
static void compute_fa(uint32_t n) {
  x.r = a.r;
  x.i = a.i;
  fa.r = c[0].r + c[1].r * x.r - c[1].i * x.i;
  fa.i = c[0].i + c[1].r * x.i + c[1].i * x.r;
  for (uint32_t k = 2; k < n; ++k) {
    volatile double t = a.r * x.r - a.i * x.i;
    x.i = a.r * x.i + a.i * x.r;
    x.r = t;
    fa.r += c[k].r * x.r - c[k].i * x.i;
    fa.i += c[k].r * x.i + c[k].i * x.r;
  }
}
static int32_t findroot(struct cas_nroots_request* request, uint32_t n) {
  if (ABS(c[0]) < DELTA) {
    a.r = 0.0;
    a.i = 0.0;
    return CAS_NR_OK;
  }
  for (uint32_t j = 0; j < 100; ++j) {
    a.r = random_value();
    a.i = random_value();
    compute_fa(n);
    b = a;
    fb = fa;
    a.r = random_value();
    a.i = random_value();
    for (uint32_t k = 0; k < 1000; ++k) {
      int32_t status = poll(request);
      if (status != CAS_NR_OK)
        return status;
      compute_fa(n);
      if (ABS(fa) < EPSILON)
        return CAS_NR_OK;
      if (ABS(fa) < ABS(fb)) {
        x = a;
        a = b;
        b = x;
        x = fa;
        fa = fb;
        fb = x;
      }
      dx.r = b.r - a.r;
      dx.i = b.i - a.i;
      df.r = fb.r - fa.r;
      df.i = fb.i - fa.i;
      volatile double t = df.r * df.r + df.i * df.i;
      if (t == 0.0)
        break;
      y.r = (dx.r * df.r + dx.i * df.i) / t;
      y.i = (dx.i * df.r - dx.r * df.i) / t;
      a.r = b.r - (y.r * fb.r - y.i * fb.i);
      a.i = b.i - (y.r * fb.i + y.i * fb.r);
    }
  }
  return CAS_NR_CONVERGENCE;
}
static int32_t divpoly(uint32_t n) {
  for (uint32_t k = n - 1; k > 0; --k) {
    c[k - 1].r += c[k].r * a.r - c[k].i * a.i;
    c[k - 1].i += c[k].i * a.r + c[k].r * a.i;
  }
  if (!isfinite(c[0].r) || !isfinite(c[0].i) || ABS(c[0]) > DELTA)
    return CAS_NR_RESIDUAL;
  for (uint32_t k = 0; k < n - 1; ++k)
    c[k] = c[k + 1];
  return CAS_NR_OK;
}
int32_t cas_nroots_entry(struct cas_nroots_request* request) {
  if (!request || request->version != CAS_NROOTS_VERSION || request->bytes != sizeof(*request) ||
      !request->count || request->count > CAS_NROOTS_MAX_COEFFICIENTS ||
      request->capacity < request->count || !request->coefficients ||
      (uintptr_t)request->coefficients % _Alignof(double))
    return CAS_NR_ARGUMENT;
  uintptr_t begin = (uintptr_t)request->coefficients;
  uintptr_t bytes = (uintptr_t)request->count * 2 * sizeof(double);
  if (bytes > UINTPTR_MAX - begin || sizeof(*request) > UINTPTR_MAX - (uintptr_t)request ||
      (begin < (uintptr_t)request + sizeof(*request) && (uintptr_t)request < begin + bytes))
    return CAS_NR_ARGUMENT;
  uint32_t n = request->count;
  for (uint32_t k = 0; k < n; ++k) {
    double real = request->coefficients[2 * k], imaginary = request->coefficients[2 * k + 1];
    if (!isfinite(real) || !isfinite(imaginary))
      return CAS_NR_NONFINITE;
    c[k].r = real;
    c[k].i = imaginary;
  }
  int32_t status = poll(request);
  if (status != CAS_NR_OK)
    return status;
  random_state = 1;
  y = c[n - 1];
  volatile double t = y.r * y.r + y.i * y.i;
  if (n > 1 && (!isfinite(t) || t == 0.0))
    return CAS_NR_NONFINITE;
  for (uint32_t k = 0; k < n - 1; ++k) {
    /* Retain the pinned upstream's in-place coefficient normalization. */
    c[k].r = (c[k].r * y.r + c[k].i * y.i) / t;
    c[k].i = (c[k].i * y.r - c[k].r * y.i) / t;
  }
  c[n - 1].r = 1.0;
  c[n - 1].i = 0.0;
  for (uint32_t k = n; k > 1; --k) {
    status = findroot(request, k);
    if (status != CAS_NR_OK)
      return status;
    if (fabs(a.r) < DELTA)
      a.r = 0.0;
    if (fabs(a.i) < DELTA)
      a.i = 0.0;
    if (!isfinite(a.r) || !isfinite(a.i))
      return CAS_NR_NONFINITE;
    request->coefficients[2 * (n - k)] = a.r;
    request->coefficients[2 * (n - k) + 1] = a.i;
    status = divpoly(k);
    if (status != CAS_NR_OK)
      return status;
  }
  return CAS_NR_OK;
}
static int error_number;
int* __errno(void) {
  return &error_number;
}
