/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "defs.h"
#include "compact_display.h"

int eigen_display_active;

/* Only normalize ordinary numeric expressions. Unknown functions and syntax
 * such as quote(a=2) remain data; neither user code nor a new binding is run.
 * yyfloat has already converted the literals in these unevaluated subtrees. */
int eigen_display_pure(U* expression) {
  if (!issymbol(car(expression)))
    return 0;
  switch (symnum(car(expression))) {
  case ABS:
  case ADD:
  case MULTIPLY:
  case POWER:
  case EXP:
  case SQRT:
  case LOG:
  case SIN:
  case COS:
  case TAN:
  case SINH:
  case COSH:
  case TANH:
  case ARCSIN:
  case ARCCOS:
  case ARCTAN:
  case ARCSINH:
  case ARCCOSH:
  case ARCTANH:
  case ERF:
  case ERFC:
  case BESSELJ:
  case BESSELY:
  case GAMMA:
    return 1;
  default:
    return 0;
  }
}

void eigen_display_finite(U* value, unsigned depth) {
  eigen_poll();
  if (depth > 64)
    stop((char*)"approximation unavailable: expression depth");
  if (isdouble(value) && !isfinite(value->u.d))
    stop((char*)"approximation unavailable: nonfinite numeric result");
  if (istensor(value)) {
    for (int i = 0; i < value->u.tensor->nelem; ++i)
      eigen_display_finite(value->u.tensor->elem[i], depth + 1);
  } else if (iscons(value)) {
    for (; iscons(value); value = cdr(value))
      eigen_display_finite(car(value), depth + 1);
  }
}
