/* SPDX-License-Identifier: GPL-2.0-or-later
 * Binary64 inverse: finite partial-pivot elimination and a two-sided residual
 * certificate of the actual representable output. Exact/symbolic paths stay
 * upstream. All temporary storage belongs to the existing evaluator owner. */
#include "defs.h"
#include <float.h>
#include <stdint.h>

static double magnitude(double value) {
  return value < 0.0 ? -value : value;
}
static int finite_number(double value) {
  return value >= -DBL_MAX && value <= DBL_MAX;
}
static double checked(double value) {
  if (!finite_number(value))
    stop((char*)"inverse: numeric range unavailable");
  return value;
}

/* Both factors have entries of magnitude <= 1. The target is
 * 1/(input_scale*output_scale), calculated without forming their product.
 * Include normalization, products, compensated sums and target rounding in
 * the conservative error bound; a small computed residual alone is not proof
 * when cancellation has consumed the available precision. */
static void certify(const double* input, const double* output, int n, double target) {
  const double tiny = DBL_MIN * DBL_EPSILON;
  const double round = 16.0 * n * DBL_EPSILON;
  if (round >= 0.5 || !finite_number(target) || target <= 0.0)
    stop((char*)"inverse: accuracy unavailable");
  const double gamma = round / (1.0 - round);
  const double tolerance = 512.0 * n * DBL_EPSILON;
  for (int row = 0; row < n; ++row) {
    double row_error = 0.0;
    for (int col = 0; col < n; ++col) {
      double sum = 0.0, correction = 0.0, absolute = 0.0;
      for (int at = 0; at < n; ++at) {
        eigen_poll();
        double product = input[row * n + at] * output[at * n + col];
        double next = sum + product;
        correction +=
            magnitude(sum) >= magnitude(product) ? (sum - next) + product : (product - next) + sum;
        absolute += magnitude(product);
        sum = next;
      }
      double wanted = row == col ? target : 0.0;
      double residual = magnitude((sum + correction) - wanted);
      double uncertainty = gamma * absolute + (8.0 * n + 4.0) * tiny;
      row_error += residual / target + uncertainty / target;
      if (row == col)
        row_error += 8.0 * DBL_EPSILON;
      if (!finite_number(row_error) || row_error > tolerance)
        stop((char*)"inverse: accuracy unavailable");
    }
  }
}

int compact_numeric_inverse(void) {
  if (!istensor(p1) || p1->u.tensor->ndim != 2)
    return 0;
  int approximate = 0;
  for (int i = 0; i < p1->u.tensor->nelem; ++i) {
    if (!isnum(p1->u.tensor->elem[i]))
      return 0;
    approximate |= isdouble(p1->u.tensor->elem[i]);
  }
  if (!approximate)
    return 0;
  save();
  p9 = p1; /* Input remains an explicit GC root until output construction ends. */
  int n = p9->u.tensor->dim[0];
  if (n <= 0 || n != p9->u.tensor->dim[1] || n > INT_MAX / n || n * n != p9->u.tensor->nelem ||
      (size_t)(n * n) > SIZE_MAX / (3 * sizeof(double)))
    stop((char*)"inverse: matrix extent unavailable");
  int count = n * n;
  double* storage = (double*)malloc(3 * sizeof(double) * (size_t)count);
  double *original = storage, *work = storage + count, *result = work + count;
  double input_scale = 0.0;
  for (int i = 0; i < count; ++i) {
    eigen_poll();
    U* value = p9->u.tensor->elem[i];
    double number = isdouble(value) ? value->u.d : convert_rational_to_double(value);
    if (!finite_number(number))
      stop((char*)"inverse: numeric argument is not finite");
    if (number == 0.0 && !iszero(value))
      stop((char*)"inverse: numeric range unavailable");
    original[i] = number;
    if (magnitude(number) > input_scale)
      input_scale = magnitude(number);
  }
  if (!input_scale)
    stop((char*)"inverse of singular matrix");
  for (int i = 0; i < count; ++i) {
    eigen_poll();
    double normalized = original[i] / input_scale;
    if (normalized == 0.0 && original[i] != 0.0)
      stop((char*)"inverse: numeric range unavailable");
    original[i] = work[i] = normalized;
    result[i] = i / n == i % n ? 1.0 : 0.0;
  }
  for (int col = 0; col < n; ++col) {
    int pivot_row = col;
    for (int row = col; row < n; ++row) {
      eigen_poll();
      if (magnitude(work[row * n + col]) > magnitude(work[pivot_row * n + col]))
        pivot_row = row;
    }
    double pivot = work[pivot_row * n + col];
    if (pivot == 0.0)
      stop((char*)"inverse: singular or accuracy unavailable");
    for (int at = 0; at < n; ++at) {
      eigen_poll();
      double temp = work[col * n + at];
      work[col * n + at] = work[pivot_row * n + at];
      work[pivot_row * n + at] = temp;
      temp = result[col * n + at];
      result[col * n + at] = result[pivot_row * n + at];
      result[pivot_row * n + at] = temp;
      work[col * n + at] = checked(work[col * n + at] / pivot);
      result[col * n + at] = checked(result[col * n + at] / pivot);
    }
    for (int row = 0; row < n; ++row) {
      if (row == col)
        continue;
      double factor = work[row * n + col];
      for (int at = 0; at < n; ++at) {
        eigen_poll();
        if (at != col)
          work[row * n + at] = checked(work[row * n + at] - checked(factor * work[col * n + at]));
        result[row * n + at] =
            checked(result[row * n + at] - checked(factor * result[col * n + at]));
      }
      work[row * n + col] = 0.0;
    }
  }
  double output_scale = 0.0;
  for (int i = 0; i < count; ++i) {
    eigen_poll();
    double number = checked(result[i] / input_scale);
    if (number == 0.0 && result[i] != 0.0)
      stop((char*)"inverse: numeric range unavailable");
    result[i] = number;
    if (magnitude(number) > output_scale)
      output_scale = magnitude(number);
  }
  if (!output_scale)
    stop((char*)"inverse: accuracy unavailable");
  for (int i = 0; i < count; ++i) {
    eigen_poll();
    work[i] = result[i] / output_scale;
    if (work[i] == 0.0 && result[i] != 0.0)
      stop((char*)"inverse: numeric range unavailable");
  }
  double large = input_scale > output_scale ? input_scale : output_scale;
  double small = input_scale > output_scale ? output_scale : input_scale;
  double target = (1.0 / large) / small;
  certify(original, work, n, target);
  certify(work, original, n, target);
  p1 = alloc_tensor(count);
  p1->u.tensor->ndim = 2;
  p1->u.tensor->dim[0] = p1->u.tensor->dim[1] = n;
  for (int i = 0; i < count; ++i) {
    eigen_poll();
    push_double(result[i]);
    p1->u.tensor->elem[i] = pop();
  }
  free(storage);
  push(p1);
  restore();
  return 1;
}
