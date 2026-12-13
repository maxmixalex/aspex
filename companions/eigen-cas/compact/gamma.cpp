/* SPDX-License-Identifier: GPL-2.0-or-later
 * Compact Gamma evaluator: exact integer/half-integer values and guarded
 * symbolic recurrence, plus an independently loaded numeric tgamma closure. */
#include "defs.h"
#include <limits.h>

void gamma(void);

void eval_gamma(void) {
  if (length(p1) != 2)
    stop((char*)"Gamma expects one argument");
  push(cadr(p1));
  eval();
  gamma();
}

void gamma(void) {
  save();
  p1 = pop();
  if (isdouble(p1)) {
    if (!isfinite(p1->u.d))
      stop((char*)"Gamma numeric argument must be finite");
    if (p1->u.d <= 0 && p1->u.d == floor(p1->u.d))
      stop((char*)"Gamma pole");
    double value = tgamma(p1->u.d);
    if (!isfinite(value))
      stop((char*)"Gamma pole or nonfinite result");
    push_double(value);
  } else if (isinteger(p1)) {
    if (iszero(p1) || isnegativenumber(p1))
      stop((char*)"Gamma pole");
    push(p1);
    push(one);
    subtract();
    factorial();
  } else if (isrational(p1) && MEQUAL(p1->u.q.b, 2)) {
    push(p1);
    push_integer(2);
    multiply();
    int numerator = pop_integer();
    if (numerator == INT_MIN)
      stop((char*)"Gamma half-integer order is too large");
    push_symbol(PI);
    push_rational(1, 2);
    power();
    p2 = pop();
    if (numerator > 0) {
      for (int k = 1; k < numerator; k += 2) {
        push(p2);
        push_rational(k, 2);
        multiply();
        p2 = pop();
      }
    } else {
      for (int k = -1;; k -= 2) {
        push(p2);
        push_rational(k, 2);
        divide();
        p2 = pop();
        if (k == numerator)
          break;
      }
    }
    push(p2);
  } else if (car(p1) == symbol(ADD) && equaln(cadr(p1), 1)) {
    /* Retain the whole remaining sum: Gamma(1+x+y), not Gamma(1+x). */
    push(p1);
    push(one);
    subtract();
    p2 = pop();
    push(p2);
    push(p2);
    gamma();
    multiply();
  } else if (car(p1) == symbol(ADD) && equaln(cadr(p1), -1)) {
    push(p1);
    push(one);
    add();
    gamma();
    push(p1);
    divide();
  } else if (isnegativeterm(p1)) {
    push_symbol(PI);
    negate();
    push_symbol(PI);
    push(p1);
    multiply();
    sine();
    push(p1);
    multiply();
    push(p1);
    negate();
    gamma();
    multiply();
    divide();
  } else {
    push_symbol(GAMMA);
    push(p1);
    list(2);
  }
  restore();
}
