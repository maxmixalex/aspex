/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "defs.h"
#include "phase.h"
#include "math_ops.h"
#include "eigensym_api.h"
#include "nroots_api.h"
extern "C" {
#include "runtime.h"
}
static const struct cas_host* host;
extern "C" void cas_set_host(const struct cas_host* value) {
  host = value;
}
extern "C" int32_t cas_eigensym_calculate(struct cas_eigensym_request* request) {
  if (!host || !host->eigensym)
    return AX_E_UNAVAILABLE;
  int32_t status;
  do {
    status = host->eigensym(host->context, request);
  } while (status == CAS_LEAF_ALLOCATION_FAILED && cas_runtime_pressure_tick());
  return status == CAS_LEAF_ALLOCATION_FAILED ? AX_E_RESOURCE : status;
}
extern "C" int32_t cas_nroots_calculate(struct cas_nroots_request* request) {
  if (!host || !host->nroots)
    return AX_E_UNAVAILABLE;
  int32_t status;
  do {
    status = host->nroots(host->context, request);
  } while (status == CAS_LEAF_ALLOCATION_FAILED && cas_runtime_pressure_tick());
  return status == CAS_LEAF_ALLOCATION_FAILED ? AX_E_RESOURCE : status;
}
static double calculate(unsigned operation, double a, double b) {
  double result;
  if (!host || !host->math)
    stop((char*)"numeric resource unavailable");
  int32_t status;
  do {
    status = host->math(host->context, operation, a, b, &result);
  } while (status == CAS_LEAF_ALLOCATION_FAILED && cas_runtime_pressure_tick());
  if (status)
    stop((char*)"numeric resource unavailable");
  return result;
}
#define UNARY(name, code)                                                                          \
  extern "C" double name(double a) {                                                               \
    return calculate(code, a, 0);                                                                  \
  }
#define BINARY(name, code)                                                                         \
  extern "C" double name(double a, double b) {                                                     \
    return calculate(code, a, b);                                                                  \
  }
UNARY(acos, CAS_MATH_ACOS)
UNARY(asin, CAS_MATH_ASIN)
UNARY(atan, CAS_MATH_ATAN)
UNARY(cos, CAS_MATH_COS)
UNARY(cosh, CAS_MATH_COSH)
UNARY(sin, CAS_MATH_SIN)
UNARY(sinh, CAS_MATH_SINH)
UNARY(tan, CAS_MATH_TAN)
UNARY(tanh, CAS_MATH_TANH)
UNARY(exp, CAS_MATH_EXP)
UNARY(log, CAS_MATH_LOG)
UNARY(sqrt, CAS_MATH_SQRT)
UNARY(ceil, CAS_MATH_CEIL)
UNARY(floor, CAS_MATH_FLOOR)
UNARY(fabs, CAS_MATH_FABS)
BINARY(pow, CAS_MATH_POW)
BINARY(fmod, CAS_MATH_FMOD)
BINARY(atan2, CAS_MATH_ATAN2)
UNARY(erf, CAS_MATH_ERF)
UNARY(erfc, CAS_MATH_ERFC)
UNARY(tgamma, CAS_MATH_TGAMMA)
static double integer_order(unsigned operation, int n, double x) {
  /* newlib's complete closure is synchronous and has no cooperative poll.
   * Bound the order-dependent loop before entering that optional module. */
  if (n < -4096 || n > 4096)
    stop((char*)"Bessel numeric order exceeds 4096");
  double value = calculate(operation, x, (double)n);
  if (!isfinite(value))
    stop((char*)"Bessel result is not finite");
  return value;
}
extern "C" double jn(int n, double x) {
  return integer_order(CAS_MATH_JN, n, x);
}
extern "C" double yn(int n, double x) {
  return integer_order(CAS_MATH_YN, n, x);
}
int eigen_read_rule(unsigned index, char* output, unsigned capacity) {
  int result = !host || !host->rule ? -1 : host->rule(host->context, index, output, capacity);
  if (result < 0)
    stop((char*)"integral resource unavailable");
  return result;
}
