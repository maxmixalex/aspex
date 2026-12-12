/* SPDX-License-Identifier: GPL-2.0-or-later
 * Keep Eigen objects and nonlocal errors on the engine side of the leaf. */
#include "defs.h"
#include "eigen_cas.h"
#include "nroots_api.h"
extern int eigen_poll_status(void);
extern "C" int32_t cas_nroots_calculate(struct cas_nroots_request*);
static int32_t poll(void*) {
  int status = eigen_poll_status();
  return status == EIGEN_CANCELLED ? CAS_NR_CANCELLED
         : status == EIGEN_LIMIT   ? CAS_NR_WORK_LIMIT
                                   : CAS_NR_OK;
}
static const char* failure(int32_t status) {
  switch (status) {
  case CAS_NR_NONFINITE:
    return "nroots: coefficients must be finite";
  case CAS_NR_CONVERGENCE:
    return "nroots: convergence error";
  case CAS_NR_RESIDUAL:
    return "nroots: residual error";
  case CAS_NR_CANCELLED:
    return "cancelled";
  case CAS_NR_WORK_LIMIT:
    return "work limit reached";
  default:
    return "nroots: numeric resource unavailable";
  }
}
void eval_nroots(void) {
  push(cadr(p1));
  eval();
  push(caddr(p1));
  eval();
  p2 = pop();
  if (p2 == symbol(NIL))
    guess();
  else
    push(p2);
  p2 = pop();
  p1 = pop();
  if (!ispoly(p1, p2))
    stop((char*)"nroots: polynomial?");
  int h = tos;
  push(p1);
  push(p2);
  int n = coeff();
  if (n < 1 || n > (int)CAS_NROOTS_MAX_COEFFICIENTS)
    stop((char*)"nroots: degree?");
  double* values = (double*)malloc((unsigned)n * 2 * sizeof(double));
  for (int i = 0; i < n; ++i) {
    push(stack[h + i]);
    real();
    yyfloat();
    eval();
    p1 = pop();
    push(stack[h + i]);
    imag();
    yyfloat();
    eval();
    p2 = pop();
    if (!isdouble(p1) || !isdouble(p2))
      stop((char*)"nroots: coefficients?");
    values[2 * i] = p1->u.d;
    values[2 * i + 1] = p2->u.d;
  }
  tos = h;
  struct cas_nroots_request request = {};
  request.version = CAS_NROOTS_VERSION;
  request.bytes = sizeof(request);
  request.count = request.capacity = (unsigned)n;
  request.coefficients = values;
  request.poll = poll;
  int32_t status = cas_nroots_calculate(&request);
  if (status != CAS_NR_OK) {
    free(values);
    stop((char*)failure(status));
  }
  for (int i = 0; i < n - 1; ++i) {
    push_double(values[2 * i]);
    push_double(values[2 * i + 1]);
    push(imaginaryunit);
    multiply();
    add();
  }
  free(values);
  n = tos - h;
  if (n > 1) {
    sort_stack(n);
    p1 = alloc_tensor(n);
    p1->u.tensor->ndim = 1;
    p1->u.tensor->dim[0] = n;
    for (int i = 0; i < n; ++i)
      p1->u.tensor->elem[i] = stack[h + i];
    tos = h;
    push(p1);
  }
}
