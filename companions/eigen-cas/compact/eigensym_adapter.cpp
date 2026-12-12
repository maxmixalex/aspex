/* SPDX-License-Identifier: GPL-2.0-or-later
 * Eigen objects remain in the engine. Only owned binary64 buffers cross the
 * synchronous optional-leaf boundary, which has already returned/unloaded
 * before any error here can longjmp. */
#include "defs.h"
#include "eigen_cas.h"
#include "eigensym_api.h"
extern int eigen_poll_status(void);
extern "C" int32_t cas_eigensym_calculate(struct cas_eigensym_request*);

static int32_t poll(void*) {
  int status = eigen_poll_status();
  return status == EIGEN_CANCELLED ? CAS_ES_CANCELLED
         : status == EIGEN_LIMIT   ? CAS_ES_WORK_LIMIT
                                   : CAS_ES_OK;
}
static const char* failure(int32_t status) {
  switch (status) {
  case CAS_ES_NONFINITE:
    return "eigen: matrix is not finite";
  case CAS_ES_NONSYMMETRIC:
    return "eigen: matrix is not symmetric";
  case CAS_ES_CONVERGENCE:
    return "eigen: convergence limit reached";
  case CAS_ES_ACCURACY:
    return "eigen: accuracy could not be certified";
  case CAS_ES_RANGE:
    return "eigen: result is outside finite precision range";
  case CAS_ES_CANCELLED:
    return "cancelled";
  case CAS_ES_WORK_LIMIT:
    return "work limit reached";
  default:
    return "eigen: numeric resource unavailable";
  }
}
static void fill(U* tensor, const double* values, unsigned n) {
  tensor->u.tensor->ndim = 2;
  tensor->u.tensor->dim[0] = tensor->u.tensor->dim[1] = (int)n;
  for (unsigned i = 0; i < n * n; ++i) {
    push_double(values[i]);
    tensor->u.tensor->elem[i] = pop();
  }
}
static void calculate(int operation) {
  if (length(p1) != 2)
    stop((char*)"eigen: expected one matrix");
  push(cadr(p1));
  eval();
  yyfloat();
  eval();
  p1 = pop();
  if (!istensor(p1)) {
    if (operation == EIGEN)
      stop((char*)"eigen: argument is not a square matrix");
    push_symbol(operation);
    push(p1);
    list(2);
    return;
  }
  if (p1->u.tensor->ndim != 2 || p1->u.tensor->dim[0] != p1->u.tensor->dim[1])
    stop((char*)"eigen: argument is not a square matrix");
  int dimension = p1->u.tensor->dim[0];
  if (dimension < 1 || (unsigned)dimension > CAS_EIGENSYM_MAX_ORDER)
    stop((char*)"eigen: order must be 1 through 64");
  unsigned n = (unsigned)dimension, cells = n * n;
  if ((unsigned)p1->u.tensor->nelem != cells)
    stop((char*)"eigen: invalid matrix extent");
  for (unsigned i = 0; i < cells; ++i) {
    U* value = p1->u.tensor->elem[i];
    if (!isdouble(value))
      stop((char*)"eigen: matrix is not real numerical");
    if (!isfinite(value->u.d))
      stop((char*)"eigen: matrix is not finite");
  }
  double* input = (double*)malloc(cells * sizeof(double));
  double* work = (double*)malloc((2 * cells + n) * sizeof(double));
  for (unsigned i = 0; i < cells; ++i)
    input[i] = p1->u.tensor->elem[i]->u.d;
  struct cas_eigensym_request request = {};
  request.version = CAS_EIGENSYM_VERSION;
  request.bytes = sizeof(request);
  request.order = n;
  request.work_doubles = 2 * cells + n;
  request.max_sweeps = CAS_EIGENSYM_MAX_SWEEPS;
  request.input = input;
  request.work = work;
  request.poll = poll;
  int32_t status = cas_eigensym_calculate(&request);
  /* The optional module is no longer callable. Release these owners before
   * stop; the outer session transaction alone decides whether to commit. */
  free(input);
  if (status != CAS_ES_OK) {
    free(work);
    stop((char*)failure(status));
  }
  p1 = symbol(NIL);
  if (operation != EIGENVEC) {
    p2 = alloc_tensor((int)cells);
    fill(p2, work, n);
  }
  if (operation != EIGENVAL) {
    p3 = alloc_tensor((int)cells);
    fill(p3, work + cells, n);
  }
  free(work);
  if (operation == EIGEN) {
    /* Both rooted tensors are complete before either binding is changed. */
    set_binding(usr_symbol((char*)"D"), p2);
    set_binding(usr_symbol((char*)"Q"), p3);
    push(symbol(NIL));
  } else
    push(operation == EIGENVAL ? p2 : p3);
}
void eval_eigen(void) {
  calculate(EIGEN);
}
void eval_eigenval(void) {
  calculate(EIGENVAL);
}
void eval_eigenvec(void) {
  calculate(EIGENVEC);
}
