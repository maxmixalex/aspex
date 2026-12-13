/* SPDX-License-Identifier: GPL-2.0-or-later
 * Bounded cyclic Jacobi for finite real symmetric matrices. This optional
 * leaf has no Eigen objects, allocation, global state or nonlocal exits. */
#include "eigensym_api.h"
#include <float.h>
#include <math.h>
#include <stddef.h>
#include <stdint.h>

static double absolute(double a) {
  return a < 0 ? -a : a;
}

static int extent(const void* p, uintptr_t bytes, uintptr_t* end) {
  uintptr_t begin = (uintptr_t)p;
  if (!begin || bytes > UINTPTR_MAX - begin)
    return 0;
  *end = begin + bytes;
  return 1;
}

static int overlap(uintptr_t a, uintptr_t end_a, uintptr_t b, uintptr_t end_b) {
  return a < end_b && b < end_a;
}

static int32_t poll(struct cas_eigensym_request* r) {
  ++r->polls;
  int32_t result = r->poll ? r->poll(r->context) : CAS_ES_OK;
  if (result != CAS_ES_OK && result != CAS_ES_CANCELLED && result != CAS_ES_WORK_LIMIT)
    return CAS_ES_CALLBACK;
  return result;
}

/* Compensated dot sums also make the separately recomputed certificates
 * sensitive to rotation mistakes instead of their own summation noise. */
static void add(double value, double* sum, double* correction) {
  double adjusted = value - *correction;
  double next = *sum + adjusted;
  *correction = (next - *sum) - adjusted;
  *sum = next;
}

static double off_norm(const double* d, uint32_t n) {
  double sum = 0, correction = 0;
  for (uint32_t i = 0; i < n; ++i)
    for (uint32_t j = i + 1; j < n; ++j)
      add(2 * d[i * n + j] * d[i * n + j], &sum, &correction);
  return sqrt(sum);
}

static int32_t certify(struct cas_eigensym_request* r, const double* q, const double* values) {
  uint32_t n = r->order;
  double residual = 0, residual_c = 0, orthogonal = 0, orthogonal_c = 0;
  for (uint32_t i = 0; i < n; ++i) {
    for (uint32_t j = 0; j < n; ++j) {
      int32_t result = poll(r);
      if (result)
        return result;
      double aq = 0, aq_c = 0, qq = 0, qq_c = 0;
      for (uint32_t k = 0; k < n; ++k) {
        add((r->input[i * n + k] / r->scale) * q[j * n + k], &aq, &aq_c);
        add(q[i * n + k] * q[j * n + k], &qq, &qq_c);
      }
      double error = aq - values[j] * q[j * n + i];
      add(error * error, &residual, &residual_c);
      error = qq - (i == j ? 1 : 0);
      add(error * error, &orthogonal, &orthogonal_c);
    }
  }
  r->residual = sqrt(residual) / r->norm;
  r->orthogonality = sqrt(orthogonal);
  return isfinite(r->residual) && isfinite(r->orthogonality) && r->residual <= r->tolerance &&
                 r->orthogonality <= r->tolerance
             ? CAS_ES_OK
             : CAS_ES_ACCURACY;
}

int32_t cas_eigensym_entry(struct cas_eigensym_request* r) {
  if (!r || (uintptr_t)r % _Alignof(struct cas_eigensym_request) ||
      r->version != CAS_EIGENSYM_VERSION || r->bytes != sizeof(*r) || r->flags || !r->order ||
      r->order > CAS_EIGENSYM_MAX_ORDER || !r->max_sweeps ||
      r->max_sweeps > CAS_EIGENSYM_MAX_SWEEPS)
    return CAS_ES_ARGUMENT;
  /* The order bound is checked before every n*n or byte product. */
  uint32_t n = r->order, cells = n * n, required = 2 * cells + n;
  if (r->work_doubles < required)
    return CAS_ES_STORAGE;
  uintptr_t input_end, work_end, request_end;
  if ((uintptr_t)r->input % _Alignof(double) || (uintptr_t)r->work % _Alignof(double) ||
      !extent(r->input, cells * sizeof(double), &input_end) ||
      !extent(r->work, required * sizeof(double), &work_end) ||
      !extent(r, sizeof(*r), &request_end) ||
      overlap((uintptr_t)r->input, input_end, (uintptr_t)r->work, work_end) ||
      overlap((uintptr_t)r->input, input_end, (uintptr_t)r, request_end) ||
      overlap((uintptr_t)r->work, work_end, (uintptr_t)r, request_end))
    return CAS_ES_ARGUMENT;
  r->sweeps = r->rotations = r->polls = 0;
  r->scale = r->norm = r->residual = r->orthogonality = 0;
  r->tolerance = 64 * n * DBL_EPSILON;
  int32_t result = poll(r);
  if (result)
    return result;
  for (uint32_t i = 0; i < n; ++i) {
    for (uint32_t j = 0; j < n; ++j) {
      double a = r->input[i * n + j];
      if (!isfinite(a))
        return CAS_ES_NONFINITE;
      if (absolute(a) > r->scale)
        r->scale = absolute(a);
    }
    result = poll(r);
    if (result)
      return result;
  }
  /* Exactly equal binary64 entries, including equal signed zeros. Never
   * average the triangles or hide asymmetry behind an absolute tolerance. */
  for (uint32_t i = 0; i < n; ++i)
    for (uint32_t j = i + 1; j < n; ++j)
      if (r->input[i * n + j] != r->input[j * n + i])
        return CAS_ES_NONSYMMETRIC;
  double* d = r->work;
  double* q = d + cells;
  double* values = q + cells;
  double norm = 0, correction = 0;
  for (uint32_t i = 0; i < n; ++i)
    for (uint32_t j = 0; j < n; ++j) {
      double a = r->scale ? r->input[i * n + j] / r->scale : 0;
      d[i * n + j] = a;
      q[i * n + j] = i == j ? 1 : 0;
      add(a * a, &norm, &correction);
    }
  r->norm = sqrt(norm);
  double target = 8 * DBL_EPSILON * r->norm;
  while (off_norm(d, n) > target) {
    if (r->sweeps == r->max_sweeps)
      return CAS_ES_CONVERGENCE;
    ++r->sweeps;
    for (uint32_t p = 0; p < n; ++p)
      for (uint32_t s = p + 1; s < n; ++s) {
        result = poll(r);
        if (result)
          return result;
        double b = d[p * n + s];
        if (b == 0)
          continue;
        double difference = (d[s * n + s] - d[p * n + p]) / 2;
        double magnitude = absolute(difference);
        if (absolute(b) > magnitude)
          magnitude = absolute(b);
        double x = difference / magnitude, y = b / magnitude;
        double radius = magnitude * sqrt(x * x + y * y);
        double t = difference == 0 ? (b < 0 ? -1 : 1)
                                   : b / (difference + (difference < 0 ? -radius : radius));
        double c = 1 / sqrt(1 + t * t), sn = t * c;
        d[p * n + p] -= t * b;
        d[s * n + s] += t * b;
        d[p * n + s] = d[s * n + p] = 0;
        for (uint32_t k = 0; k < n; ++k) {
          if (k != p && k != s) {
            double a = d[k * n + p], z = d[k * n + s];
            d[k * n + p] = d[p * n + k] = c * a - sn * z;
            d[k * n + s] = d[s * n + k] = sn * a + c * z;
          }
          double a = q[p * n + k], z = q[s * n + k];
          q[p * n + k] = c * a - sn * z;
          q[s * n + k] = sn * a + c * z;
        }
        ++r->rotations;
      }
  }
  for (uint32_t i = 0; i < n; ++i)
    values[i] = d[i * n + i];
  for (uint32_t i = 0; i < n; ++i) {
    uint32_t minimum = i;
    for (uint32_t j = i + 1; j < n; ++j)
      if (values[j] < values[minimum])
        minimum = j;
    if (minimum != i) {
      double t = values[i];
      values[i] = values[minimum];
      values[minimum] = t;
      for (uint32_t k = 0; k < n; ++k) {
        t = q[i * n + k];
        q[i * n + k] = q[minimum * n + k];
        q[minimum * n + k] = t;
      }
    }
  }
  /* Scaling the eigenvalues may overflow even though every entry of A is
   * finite. Such an answer is not mathematical infinity. Reject it, and
   * reject a nonzero normalized value rounded to zero during rescaling. */
  for (uint32_t i = 0; i < n; ++i) {
    double value = values[i] * r->scale;
    if (!isfinite(value) || (values[i] != 0 && value == 0))
      return CAS_ES_RANGE;
    /* Certify the actually representable result, including quantization of
     * subnormal outputs, rather than only the pre-rescale approximation. */
    values[i] = r->scale ? value / r->scale : 0;
    for (uint32_t j = 0; j < n; ++j)
      d[i * n + j] = i == j ? value : 0;
  }
  if (r->scale) {
    result = certify(r, q, values);
    if (result)
      return result;
  }
  for (uint32_t i = 0; i < n; ++i)
    values[i] = d[i * n + i];
  return poll(r);
}
