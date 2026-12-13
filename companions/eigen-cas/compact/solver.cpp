/* SPDX-License-Identifier: GPL-2.0-or-later
 * Explicit equation adapters. Every live atom stays in the evaluator's
 * collector roots (registers, stack or rooted tensors), including bindings
 * temporarily hidden while the requested unknowns are evaluated. */
#include "defs.h"
#include <float.h>
#include <limits.h>

extern void roots(void);

static void solver_fail(const char* text) { stop((char*)text); }

static int solver_variable(U* value) {
  return issymbol(value) && symnum(value) >= SYMBOL_A &&
         (symnum(value) <= SYMBOL_Z || symnum(value) >= USR_SYMBOLS);
}

static void solver_pure(U* value, unsigned depth) {
  if (depth > 64)
    solver_fail("solve: equation is too deeply nested");
  if (istensor(value)) {
    for (int i = 0; i < value->u.tensor->nelem; ++i)
      solver_pure(value->u.tensor->elem[i], depth + 1);
  } else if (iscons(value)) {
    if (car(value) == symbol(SETQ))
      solver_fail("solve: assignment inside an equation");
    while (iscons(value)) {
      solver_pure(car(value), depth + 1);
      value = cdr(value);
    }
  }
}

/* Evaluate a top-level equality as a residual, never as an assignment or a
 * Boolean test. The UI emits residuals, but text callers can use either form. */
static void solver_residual(void) {
  save();
  p1 = pop();
  if (car(p1) == symbol(SETQ) || car(p1) == symbol(TESTEQ)) {
    solver_pure(cadr(p1), 0);
    solver_pure(caddr(p1), 0);
    push(cadr(p1)); eval();
    push(caddr(p1)); eval();
    subtract();
  } else {
    solver_pure(p1, 0);
    push(p1); eval();
  }
  restore();
}

/* p2 = unknown vector, p3 = saved bindings/argument lists. The one-element
 * tensors are internal roots only and are never exported as session values. */
static int solver_bindings(U* unknowns) {
  int count = istensor(unknowns) ? unknowns->u.tensor->nelem : 1;
  if (count < 1 || count > NSYM ||
      (istensor(unknowns) && unknowns->u.tensor->ndim != 1))
    solver_fail("solve: expected a variable or variable vector");
  p2 = alloc_tensor(count);
  for (int i = 0; i < count; ++i) {
    U* variable = istensor(unknowns) ? unknowns->u.tensor->elem[i] : unknowns;
    if (!solver_variable(variable))
      solver_fail("solve: unknown must be an explicit variable");
    for (int j = 0; j < i; ++j)
      if (p2->u.tensor->elem[j] == variable)
        solver_fail("solve: duplicate variable");
    p2->u.tensor->elem[i] = variable;
  }
  p3 = alloc_tensor(2 * count);
  for (int i = 0; i < count; ++i) {
    U* variable = p2->u.tensor->elem[i];
    p3->u.tensor->elem[2 * i] = get_binding(variable);
    p3->u.tensor->elem[2 * i + 1] = get_arglist(variable);
    set_binding(variable, variable);
  }
  return count;
}

static void solver_restore(int count) {
  for (int i = 0; i < count; ++i)
    set_binding_and_arglist(p2->u.tensor->elem[i], p3->u.tensor->elem[2 * i],
                           p3->u.tensor->elem[2 * i + 1]);
}

/* Numeric checking does not replace an exact coefficient. Undeclared free
 * parameters and complex/nonfinite constants require a different problem
 * specification, not an unproved generic nonzero-pivot assumption. */
static double solver_real(void) {
  save();
  yyfloat(); eval();
  p1 = pop();
  if (!isdouble(p1) || !isfinite(p1->u.d))
    solver_fail("solve: expected a finite real value");
  double value = p1->u.d;
  restore();
  return value;
}

static void solver_complete_factor(void) {
  save();
  p2 = pop(); p1 = pop();
  if (car(p1) == symbol(POWER) && isposint(caddr(p1)))
    p1 = cadr(p1);
  if (find(p1, p2)) {
    if (!ispoly(p1, p2))
      solver_fail("solve: expected a polynomial; use nsolve with a bracket");
    int base = tos;
    push(p1); push(p2);
    int count = coeff();
    tos = base;
    if (count > 3)
      solver_fail("solve: polynomial not fully factorable; use nroots or nsolve");
  }
  restore();
}

static void solver_polynomial(void) {
  /* The upstream roots implementation silently ignores irreducible factors
   * of degree > 2. Validate the complete factorization before calling it. */
  push(cadr(p1)); solver_residual(); p4 = pop();
  p5 = p2->u.tensor->elem[0];
  if (!find(p4, p5))
    solver_fail(iszero(p4) ? "solve: infinitely many solutions" : "solve: no solution");
  if (!ispoly(p4, p5))
    solver_fail("solve: expected a polynomial; use nsolve with a bracket");
  push(p4); push(p5); factorpoly(); p6 = pop();
  if (car(p6) == symbol(MULTIPLY)) {
    p6 = cdr(p6);
    while (iscons(p6)) {
      push(car(p6)); push(p5); solver_complete_factor();
      p6 = cdr(p6);
    }
  } else {
    push(p6); push(p5); solver_complete_factor();
  }
  push(p4); push(p5); roots();
}

static void solver_linear(int variables) {
  U* equations = cadr(p1); /* still rooted by p1 for all allocations */
  int rows = istensor(equations) ? equations->u.tensor->nelem : 1;
  if (rows < 1 || rows > INT_MAX / (variables + 1) ||
      (istensor(equations) && equations->u.tensor->ndim != 1))
    solver_fail("solve: expected an equation vector");
  p4 = alloc_tensor(rows);
  p5 = alloc_tensor(rows * (variables + 1));
  int stride = variables + 1;
  for (int i = 0; i < rows; ++i) {
    push(istensor(equations) ? equations->u.tensor->elem[i] : equations);
    solver_residual();
    p6 = pop();
    if (istensor(p6) || isstr(p6))
      solver_fail("solve: equations must be scalar");
    p4->u.tensor->elem[i] = p6;
    p8 = p6;
    for (int j = 0; j < variables; ++j) {
      push(p6); push(p2->u.tensor->elem[j]); derivative(); simplify();
      p7 = pop();
      for (int k = 0; k < variables; ++k)
        if (find(p7, p2->u.tensor->elem[k]))
          solver_fail("solve: nonlinear system is not supported");
      push(p7); (void)solver_real();
      p5->u.tensor->elem[i * stride + j] = p7;
      push(p8); push(p7); push(p2->u.tensor->elem[j]); multiply(); subtract();
      p8 = pop();
    }
    push(p8); simplify(); p8 = pop();
    for (int k = 0; k < variables; ++k)
      if (find(p8, p2->u.tensor->elem[k]))
        solver_fail("solve: nonlinear system is not supported");
    push(p8); (void)solver_real();
    push(p8); negate(); p5->u.tensor->elem[i * stride + variables] = pop();
  }
  int rank = 0;
  for (int column = 0; column < variables && rank < rows; ++column) {
    int pivot = rank;
    while (pivot < rows && iszero(p5->u.tensor->elem[pivot * stride + column]))
      ++pivot;
    if (pivot == rows)
      continue;
    for (int j = column; j <= variables; ++j) {
      U* swap = p5->u.tensor->elem[pivot * stride + j];
      p5->u.tensor->elem[pivot * stride + j] = p5->u.tensor->elem[rank * stride + j];
      p5->u.tensor->elem[rank * stride + j] = swap;
    }
    p7 = p5->u.tensor->elem[rank * stride + column];
    for (int j = column + 1; j <= variables; ++j) {
      push(p5->u.tensor->elem[rank * stride + j]); push(p7); divide();
      p5->u.tensor->elem[rank * stride + j] = pop();
    }
    p5->u.tensor->elem[rank * stride + column] = one;
    for (int i = 0; i < rows; ++i) {
      if (i == rank)
        continue;
      p7 = p5->u.tensor->elem[i * stride + column];
      if (iszero(p7))
        continue;
      for (int j = column + 1; j <= variables; ++j) {
        push(p5->u.tensor->elem[i * stride + j]);
        push(p7); push(p5->u.tensor->elem[rank * stride + j]); multiply(); subtract();
        p5->u.tensor->elem[i * stride + j] = pop();
      }
      p5->u.tensor->elem[i * stride + column] = zero;
    }
    ++rank;
  }
  for (int i = rank; i < rows; ++i)
    if (!iszero(p5->u.tensor->elem[i * stride + variables]))
      solver_fail("solve: inconsistent system");
  if (rank != variables)
    solver_fail("solve: underdetermined system");
  if (variables == 1)
    push(p5->u.tensor->elem[variables]);
  else {
    p6 = alloc_tensor(variables);
    p6->u.tensor->ndim = 1;
    p6->u.tensor->dim[0] = variables;
    for (int i = 0; i < variables; ++i)
      p6->u.tensor->elem[i] = p5->u.tensor->elem[i * stride + variables];
    push(p6);
  }
}

void eval_compact_solve(void) {
  if (length(p1) != 3)
    solver_fail("solve: expected solve(equation,variable) or solve(equations,variables)");
  int variables = solver_bindings(caddr(p1));
  if (variables == 1 && !istensor(cadr(p1)) && !istensor(caddr(p1)))
    solver_polynomial();
  else
    solver_linear(variables);
  solver_restore(variables);
}

static double solver_at(double value) {
  push(p4); push(p2->u.tensor->elem[0]); push_double(value); subst(); eval();
  return solver_real();
}

void eval_compact_nsolve(void) {
  if (length(p1) != 5 || !solver_variable(caddr(p1)))
    solver_fail("nsolve: expected nsolve(equation,variable,lower,upper)");
  solver_bindings(caddr(p1));
  push(cadr(p1)); solver_residual(); p4 = pop();
  push(cadddr(p1)); eval(); double lower = solver_real();
  push(car(cddddr(p1))); eval(); double upper = solver_real();
  if (!(lower < upper))
    solver_fail("nsolve: lower bound must be less than upper bound");
  double a = solver_at(lower), b = solver_at(upper), result = 0;
  if (!a) result = lower;
  else if (!b) result = upper;
  else {
    if ((a < 0) == (b < 0))
      solver_fail("nsolve: endpoint values must have opposite signs");
    double scale = fabs(a) > fabs(b) ? fabs(a) : fabs(b);
    double tolerance = scale * 1e-12;
    int converged = 0;
    for (unsigned iteration = 0; iteration < 256; ++iteration) {
      result = 0.5 * lower + 0.5 * upper;
      double value = solver_at(result);
      if (value == 0) { converged = 1; break; }
      double magnitude = fabs(lower) > fabs(upper) ? fabs(lower) : fabs(upper);
      if (result == lower || result == upper || upper - lower <= 8 * DBL_EPSILON * magnitude) {
        converged = fabs(value) <= tolerance;
        break;
      }
      if ((a < 0) == (value < 0)) { lower = result; a = value; }
      else { upper = result; b = value; }
    }
    if (!converged)
      solver_fail("nsolve: bracket did not converge to a finite root");
  }
  push_double(result);
  solver_restore(1);
}
