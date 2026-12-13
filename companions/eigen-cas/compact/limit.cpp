/* SPDX-License-Identifier: GPL-2.0-or-later
 * Proven local analytic quotients, evaluated with exact Taylor orders.
 * There is no sampling, small h, floating zero test or generic-nonzero guess.
 * Unknown signs/domains and exhausted order bounds are explicit failures. */
#include "defs.h"

enum { UNKNOWN_SIGN = 2, LIMIT_ORDER = 32, LIMIT_DEPTH = 48 };
static void limit_fail(const char* text) {
  stop((char*)text);
}
static int infinite(U* p) {
  return p == symbol(INFTY) ? 1 : p == symbol(MINFTY) ? -1 : 0;
}
static int real_constant(U*, unsigned);

/* Conservative exact proof. An unevaluated constant is never presumed nonzero.
 * Mixed-sign sums can be undecidable here even when a stronger CAS could prove
 * them. No binary64 approximation is used as a sign or equality certificate. */
static int constant_sign(U* p, unsigned depth = 0) {
  eigen_poll();
  if (depth > LIMIT_DEPTH)
    return UNKNOWN_SIGN;
  if (isrational(p))
    return iszero(p) ? 0 : isnegativenumber(p) ? -1 : 1;
  if (p == symbol(PI) || p == symbol(E))
    return 1;
  if (car(p) == symbol(ADD)) {
    int result = 0;
    for (U* q = cdr(p); iscons(q); q = cdr(q)) {
      int sign = constant_sign(car(q), depth + 1);
      if (sign == UNKNOWN_SIGN || (sign && result && sign != result))
        return UNKNOWN_SIGN;
      if (sign)
        result = sign;
    }
    return result;
  }
  if (car(p) == symbol(MULTIPLY)) {
    int result = 1;
    for (U* q = cdr(p); iscons(q); q = cdr(q)) {
      int sign = constant_sign(car(q), depth + 1);
      if (sign == UNKNOWN_SIGN)
        return UNKNOWN_SIGN;
      result *= sign;
    }
    return result;
  }
  if (car(p) == symbol(POWER)) {
    int sign = constant_sign(cadr(p), depth + 1);
    if (sign == 1 && real_constant(caddr(p), depth + 1))
      return 1;
    if (sign == -1 && isinteger(caddr(p)))
      return iseveninteger(caddr(p)) ? 1 : -1;
    if (!sign && isposint(caddr(p)))
      return 0;
  }
  return UNKNOWN_SIGN;
}

static int real_constant(U* p, unsigned depth) {
  eigen_poll();
  if (depth > LIMIT_DEPTH)
    return 0;
  if (isrational(p) || p == symbol(PI) || p == symbol(E))
    return 1;
  if (car(p) == symbol(ADD) || car(p) == symbol(MULTIPLY)) {
    for (U* q = cdr(p); iscons(q); q = cdr(q))
      if (!real_constant(car(q), depth + 1))
        return 0;
    return 1;
  }
  if (car(p) == symbol(POWER)) {
    int sign = constant_sign(cadr(p), depth + 1);
    return real_constant(caddr(p), depth + 1) &&
           (sign == 1 || (sign == -1 && isinteger(caddr(p))) || (sign == 0 && isposint(caddr(p))));
  }
  if (car(p) == symbol(SIN) || car(p) == symbol(COS) || car(p) == symbol(SINH) ||
      car(p) == symbol(COSH))
    return real_constant(cadr(p), depth + 1);
  if (car(p) == symbol(LOG))
    return constant_sign(cadr(p), depth + 1) == 1;
  return 0;
}

/* Keep the published infinities atomic. Prevent ordinary algebra from turning
 * undefined forms such as infinity-infinity or 0*infinity into finite answers. */
int compact_infinite_add(int n) {
  int sign = 0;
  for (int i = tos - n; i < tos; ++i) {
    int next = infinite(stack[i]);
    if (next && sign && next != sign)
      limit_fail("indeterminate infinity sum");
    if (next)
      sign = next;
  }
  if (!sign)
    return 0;
  for (int i = tos - n; i < tos; ++i)
    if (!infinite(stack[i]) && !real_constant(stack[i], 0))
      limit_fail("infinity arithmetic has an unproved finite operand");
  tos -= n;
  push_symbol(sign > 0 ? INFTY : MINFTY);
  return 1;
}

int compact_infinite_multiply(void) {
  int a = infinite(stack[tos - 2]), b = infinite(stack[tos - 1]);
  if (!a && !b)
    return 0;
  if (!a)
    a = constant_sign(stack[tos - 2]);
  if (!b)
    b = constant_sign(stack[tos - 1]);
  if (a == UNKNOWN_SIGN || b == UNKNOWN_SIGN)
    limit_fail("infinity product has an unproved sign");
  if (!a || !b)
    limit_fail("indeterminate zero times infinity");
  tos -= 2;
  push_symbol(a == b ? INFTY : MINFTY);
  return 1;
}

int compact_infinite_power(void) {
  int base = infinite(stack[tos - 2]), exponent = infinite(stack[tos - 1]);
  if (!base && !exponent)
    return 0;
  U* p = stack[tos - 1];
  if (!base || exponent || !isinteger(p) || iszero(p))
    limit_fail("unsupported or indeterminate infinite power");
  tos -= 2;
  if (isnegativenumber(p))
    push(zero);
  else
    push_symbol(base < 0 && !iseveninteger(p) ? MINFTY : INFTY);
  return 1;
}

static void at_point(U* expression, U* variable, U* point) {
  push(expression);
  push(variable);
  push(point);
  subst();
  eval();
}

static void analytic(U*, U*, U*, bool, unsigned);
static void nonzero_neighborhood(U*, U*, U*, unsigned);

static void input_syntax(U* expression, U* variable, unsigned depth) {
  eigen_poll();
  if (depth > LIMIT_DEPTH)
    limit_fail("limit: proof depth exhausted");
  if (isdouble(expression))
    limit_fail("limit: exact inputs required; use rational fractions");
  if (issymbol(expression)) {
    U* value = get_binding(expression);
    if (expression != variable && value != expression)
      input_syntax(value, variable, depth + 1);
    return;
  }
  if (isrational(expression))
    return;
  if (!iscons(expression))
    limit_fail("limit: scalar expression required");
  U* op = car(expression);
  if (op != symbol(ADD) && op != symbol(MULTIPLY) && op != symbol(POWER) && op != symbol(EXP) &&
      op != symbol(SIN) && op != symbol(COS) && op != symbol(SINH) && op != symbol(COSH) &&
      op != symbol(LOG) && op != symbol(SQRT))
    limit_fail("limit: unsupported nonanalytic or piecewise expression");
  if ((op == symbol(POWER) && length(expression) != 3) ||
      (op != symbol(ADD) && op != symbol(MULTIPLY) && op != symbol(POWER) &&
       length(expression) != 2))
    limit_fail("limit: unsupported function arity");
  for (U* item = cdr(expression); iscons(item); item = cdr(item))
    input_syntax(car(item), variable, depth + 1);
}

static bool depends_on(U* expression, U* variable, unsigned depth) {
  eigen_poll();
  if (depth > LIMIT_DEPTH)
    limit_fail("limit: proof depth exhausted");
  if (expression == variable)
    return true;
  if (issymbol(expression)) {
    U* value = get_binding(expression);
    return value != expression && depends_on(value, variable, depth + 1);
  }
  for (U* item = cdr(expression); iscons(item); item = cdr(item))
    if (depends_on(car(item), variable, depth + 1))
      return true;
  return false;
}

static bool rational_syntax(U* expression, U* variable, unsigned depth) {
  if (!depends_on(expression, variable, depth))
    return true;
  if (expression == variable)
    return true;
  if (issymbol(expression))
    return rational_syntax(get_binding(expression), variable, depth + 1);
  if (car(expression) == symbol(POWER))
    return isinteger(caddr(expression)) && rational_syntax(cadr(expression), variable, depth + 1);
  if (car(expression) != symbol(ADD) && car(expression) != symbol(MULTIPLY))
    return false;
  for (U* item = cdr(expression); iscons(item); item = cdr(item))
    if (!rational_syntax(car(item), variable, depth + 1))
      return false;
  return true;
}

/* Upstream log/power simplifications distribute over products and nested
 * powers. Prove those component bases positive too, before normalization can
 * erase a real branch restriction (e.g. sqrt(x^2) at negative x). */
static void positive_bases(U* expression, U* variable, U* point, unsigned depth) {
  if (depth > LIMIT_DEPTH)
    limit_fail("limit: proof depth exhausted");
  save();
  p1 = expression;
  p2 = variable;
  p3 = point;
  at_point(p1, p2, p3);
  p4 = pop();
  if (constant_sign(p4) != 1)
    limit_fail("limit: positive real branch is not proved");
  if (car(p1) == symbol(MULTIPLY)) {
    p5 = cdr(p1);
    while (iscons(p5)) {
      positive_bases(car(p5), p2, p3, depth + 1);
      p5 = cdr(p5);
    }
  } else if (car(p1) == symbol(POWER))
    positive_bases(cadr(p1), p2, p3, depth + 1);
  restore();
}

static void analytic(U* expression, U* variable, U* point, bool poles, unsigned depth) {
  eigen_poll();
  if (depth > LIMIT_DEPTH)
    limit_fail("limit: proof depth exhausted");
  save();
  p1 = expression;
  p2 = variable;
  p3 = point;
  if (isrational(p1)) {
    restore();
    return;
  }
  if (isdouble(p1))
    limit_fail("limit: exact inputs required; use rational fractions");
  if (issymbol(p1)) {
    if (infinite(p1))
      limit_fail("limit: nonfinite function operand");
    if (p1 != p2 && p1 != symbol(PI) && p1 != symbol(E)) {
      p4 = get_binding(p1);
      if (p4 != p1)
        analytic(p4, p2, p3, poles, depth + 1);
      else if (symnum(p1) < SYMBOL_A)
        limit_fail("limit: unsupported constant");
    }
    restore();
    return;
  }
  if (!iscons(p1))
    limit_fail("limit: scalar expression required");
  U* op = car(p1);
  if (op == symbol(ADD) || op == symbol(MULTIPLY)) {
    p4 = cdr(p1);
    while (iscons(p4)) {
      analytic(car(p4), p2, p3, poles, depth + 1);
      p4 = cdr(p4);
    }
  } else if (op == symbol(POWER)) {
    analytic(cadr(p1), p2, p3, poles && isinteger(caddr(p1)), depth + 1);
    analytic(caddr(p1), p2, p3, false, depth + 1);
    if (!isinteger(caddr(p1)))
      positive_bases(cadr(p1), p2, p3, depth + 1);
    else if (isnegativenumber(caddr(p1)) || iszero(caddr(p1))) {
      if (poles)
        nonzero_neighborhood(cadr(p1), p2, p3, depth + 1);
      else {
        at_point(cadr(p1), p2, p3);
        p4 = pop();
        int sign = constant_sign(p4);
        if (!sign || sign == UNKNOWN_SIGN)
          limit_fail("limit: denominator neighborhood is not proved");
      }
    }
  } else if (op == symbol(EXP) || op == symbol(SIN) || op == symbol(COS) || op == symbol(SINH) ||
             op == symbol(COSH) || op == symbol(LOG) || op == symbol(SQRT)) {
    if (length(p1) != 2)
      limit_fail("limit: unsupported function arity");
    analytic(cadr(p1), p2, p3, false, depth + 1);
    if (op == symbol(LOG) || op == symbol(SQRT))
      positive_bases(cadr(p1), p2, p3, depth + 1);
  } else
    limit_fail("limit: unsupported nonanalytic or piecewise expression");
  restore();
}

/* The caller has proved analyticity at the point. The first proved nonzero
 * exact derivative certifies the zero order; its factorial is positive and
 * cancels when numerator and denominator orders agree. */
static int zero_order(U* expression, U* variable, U* point) {
  save();
  p1 = expression;
  p2 = variable;
  p3 = point;
  for (unsigned order = 0; order <= LIMIT_ORDER; ++order) {
    at_point(p1, p2, p3);
    p4 = pop();
    int sign = constant_sign(p4);
    if (sign == UNKNOWN_SIGN)
      limit_fail("limit: coefficient zero/nonzero is not proved");
    if (sign) {
      push(p4);
      restore();
      return (int)order;
    }
    if (iszero(p1)) {
      push(zero);
      restore();
      return -1;
    }
    if (order == LIMIT_ORDER)
      break;
    push(p1);
    push(p2);
    derivative();
    p1 = pop();
  }
  limit_fail("limit: Taylor order budget exhausted; result undetermined");
  return -1;
}

/* Prove the original divisor exists and is nonzero in a punctured interval
 * before simplification may cancel it. An unknown coefficient such as b in
 * (b*x)/(b*x) is not a certificate: b=0 would leave no domain at all.
 * The base's own subexpressions have already passed analytic(..., true). */
static void nonzero_neighborhood(U* expression, U* variable, U* point, unsigned depth) {
  if (depth > LIMIT_DEPTH)
    limit_fail("limit: proof depth exhausted");
  save();
  p1 = expression;
  p2 = variable;
  p3 = point;
  push(p1);
  eval();
  p1 = pop();
  push(p1);
  numerator();
  p4 = pop();
  push(p1);
  denominator();
  p5 = pop();
  analytic(p4, p2, p3, false, depth + 1);
  analytic(p5, p2, p3, false, depth + 1);
  int numerator_order = zero_order(p4, p2, p3);
  pop();
  int denominator_order = zero_order(p5, p2, p3);
  pop();
  if (numerator_order < 0 || denominator_order < 0)
    limit_fail("limit: original denominator has no proved punctured domain");
  restore();
}

void eval_limit(void) {
  int arity = length(p1);
  if (arity != 4 && arity != 5)
    limit_fail("limit: expected limit(expression,variable,point[,direction])");
  p2 = caddr(p1);
  if (!issymbol(p2) || symnum(p2) < SYMBOL_A || (symnum(p2) > SYMBOL_Z && symnum(p2) < USR_SYMBOLS))
    limit_fail("limit: unknown must be an explicit variable");
  /* Two binding roots remain live through every nested evaluator allocation. */
  p8 = get_binding(p2);
  p9 = get_arglist(p2);
  set_binding(p2, p2);
  input_syntax(cadr(p1), p2, 0);
  input_syntax(cadddr(p1), p2, 0);
  push(cadddr(p1));
  eval();
  p3 = pop();
  if (find(p3, p2))
    limit_fail("limit: approach point depends on the variable");
  int direction = 0;
  if (arity == 5) {
    input_syntax(car(cddddr(p1)), p2, 0);
    push(car(cddddr(p1)));
    eval();
    direction = pop_integer();
    if (direction < -1 || direction > 1)
      limit_fail("limit: direction must be -1, 0 or 1");
  }
  int at_infinity = infinite(p3);
  if (!at_infinity && !real_constant(p3, 0))
    limit_fail("limit: finite real approach point is not proved");
  p4 = cadr(p1);
  /* Infinity is restricted to rational functions. This class is meromorphic
   * after x=1/t; choosing t->0+ or 0- preserves the original infinity sign. */
  if (at_infinity) {
    if (direction)
      limit_fail("limit: direction at infinity is implicit");
    /* Check the original variable-dependent syntax as well as its normalized
     * quotient. Cancelled sqrt(1-x) factors must not invent a real domain near
     * +infinity merely because their quotient simplifies to the constant 1. */
    if (!rational_syntax(p4, p2, 0))
      limit_fail("limit: infinity currently requires a rational function");
    analytic(p4, p2, zero, true, 0);
    push(p4);
    eval();
    p4 = pop();
    push(p4);
    numerator();
    p5 = pop();
    push(p4);
    denominator();
    p6 = pop();
    if ((find(p5, p2) && !ispoly(p5, p2)) || (find(p6, p2) && !ispoly(p6, p2)))
      limit_fail("limit: infinity currently requires a rational function");
    push(p4);
    push(p2);
    push(p2);
    reciprocate();
    subst();
    eval();
    p4 = pop();
    p3 = zero;
    direction = at_infinity;
  } else {
    /* Validate the original tree before any global simplification can erase
     * an unproved branch or an explicitly nonanalytic function. */
    analytic(p4, p2, p3, true, 0);
    push(p4);
    eval();
    p4 = pop();
  }
  push(p4);
  numerator();
  p5 = pop();
  push(p4);
  denominator();
  p6 = pop();
  analytic(p5, p2, p3, false, 0);
  analytic(p6, p2, p3, false, 0);
  int denominator_order = zero_order(p6, p2, p3);
  p7 = pop();
  if (denominator_order < 0)
    limit_fail("limit: denominator is identically zero");
  if (!denominator_order) {
    at_point(p5, p2, p3);
    push(p7);
    divide();
  } else {
    int numerator_order = zero_order(p5, p2, p3);
    p6 = pop();
    if (numerator_order < 0 || numerator_order > denominator_order)
      push(zero);
    else if (numerator_order == denominator_order) {
      push(p6);
      push(p7);
      divide();
    } else {
      int odd = (denominator_order - numerator_order) & 1;
      if (!direction && odd)
        limit_fail("limit: left and right limits differ");
      int sign = constant_sign(p6) * constant_sign(p7);
      if (odd && direction < 0)
        sign = -sign;
      push_symbol(sign > 0 ? INFTY : MINFTY);
    }
  }
  set_binding_and_arglist(p2, p8, p9);
}
