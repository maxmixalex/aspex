/* SPDX-License-Identifier: GPL-2.0-or-later
 * First-order linear equations with exact structural/domain certificates.
 * No numeric sampling or special equation cases. All temporary atoms are
 * rooted by evaluator registers, saved registers, stack or rooted tensors. */
#include "defs.h"

static void ode_fail(const char* message) { stop((char*)message); }
static void ode_depth(unsigned depth) {
  eigen_poll();
  if (depth > 48) ode_fail("dsolve: proof depth exhausted");
}
static bool ode_variable(U* value) {
  return issymbol(value) && symnum(value) >= SYMBOL_A &&
         (symnum(value) <= SYMBOL_Z || symnum(value) >= USR_SYMBOLS);
}

/* Coefficients may not read the dependent function, including through aliases.
 * Traverse raw bindings before evaluation can replace that name by its body. */
static void ode_independent(U* value,U* x,U* dependent,unsigned depth) {
  ode_depth(depth);
  if(value==dependent)ode_fail("dsolve: implicit dependent coefficient");
  if(value==x)return;
  if(issymbol(value)) {
    U* binding=get_binding(value);
    if(binding!=value)ode_independent(binding,x,dependent,depth+1);
  } else if(iscons(value)) {
    if(car(value)==dependent)ode_fail("dsolve: implicit dependent coefficient");
    for(U* term=cdr(value);iscons(term);term=cdr(term))
      ode_independent(car(term),x,dependent,depth+1);
  }
}

/* Positivity is established structurally before eval can erase domains. */
static bool ode_positive(U* value, U* x, U* constant, unsigned depth);
static bool ode_nonnegative(U* value, U* x, U* constant, unsigned depth);
static void ode_smooth(U* value, U* x, U* constant, unsigned depth) {
  ode_depth(depth);
  if (isrational(value) || value == x) return;
  if (value == constant) ode_fail("dsolve: integration constant occurs in equation");
  if (issymbol(value)) {
    U* binding = get_binding(value);
    if (binding != value) { ode_smooth(binding,x,constant,depth+1); return; }
    // Reserved names can have user bindings. Certify the intrinsic constant
    // only after resolving those bindings, before eval can cancel a domain.
    if (value == symbol(PI) || value == symbol(E)) return;
    ode_fail("dsolve: unsupported free coefficient");
  }
  if (!iscons(value)) ode_fail("dsolve: exact real scalar coefficients required");
  U* op=car(value);
  if (op==symbol(POWER)) {
    if (length(value)!=3) ode_fail("dsolve: invalid power arity");
    U* base=cadr(value); U* exponent=caddr(value);
    ode_smooth(base,x,constant,depth+1); ode_smooth(exponent,x,constant,depth+1);
    if ((isinteger(exponent) && !isnegativenumber(exponent)) ||
        ode_positive(base,x,constant,depth+1)) return;
    ode_fail("dsolve: power domain is not proved globally smooth");
  }
  if (op==symbol(LOG) || op==symbol(SQRT)) {
    if (length(value)!=2 ||
        !(op==symbol(SQRT) && iszero(cadr(value))) &&
        !ode_positive(cadr(value),x,constant,depth+1))
      ode_fail("dsolve: function domain is not proved globally smooth");
  } else if (op==symbol(EXP) || op==symbol(SIN) || op==symbol(COS) ||
             op==symbol(SINH) || op==symbol(COSH) || op==symbol(TANH) ||
             op==symbol(ARCTAN) || op==symbol(ERF) || op==symbol(ERFC)) {
    if (length(value)!=2) ode_fail("dsolve: invalid coefficient arity");
  } else if (op!=symbol(ADD) && op!=symbol(MULTIPLY)) {
    ode_fail("dsolve: unsupported coefficient function");
  }
  for (U* term=cdr(value);iscons(term);term=cdr(term))
    ode_smooth(car(term),x,constant,depth+1);
}
static bool ode_positive(U* value, U* x, U* constant, unsigned depth) {
  ode_depth(depth);
  if (isrational(value) && !iszero(value) && !isnegativenumber(value)) return true;
  if (issymbol(value) && value!=x && value!=constant) {
    U* binding=get_binding(value);
    if (binding!=value) return ode_positive(binding,x,constant,depth+1);
    return value==symbol(PI) || value==symbol(E);
  }
  if ((car(value)==symbol(EXP) || car(value)==symbol(COSH)) && length(value)==2) {
    ode_smooth(cadr(value),x,constant,depth+1);return true;
  }
  if (car(value)==symbol(POWER) && length(value)==3 &&
      ode_positive(cadr(value),x,constant,depth+1)) {
    ode_smooth(caddr(value),x,constant,depth+1);return true;
  }
  if(car(value)==symbol(ADD)) {
    bool strict=false;
    for(U* term=cdr(value);iscons(term);term=cdr(term)) {
      if(!ode_nonnegative(car(term),x,constant,depth+1))return false;
      strict=strict || ode_positive(car(term),x,constant,depth+1);
    }
    return strict;
  }
  if(car(value)==symbol(MULTIPLY)) {
    for(U* term=cdr(value);iscons(term);term=cdr(term))
      if(!ode_positive(car(term),x,constant,depth+1))return false;
    return true;
  }
  return false;
}

static bool ode_nonnegative(U* value,U* x,U* constant,unsigned depth) {
  ode_depth(depth);
  if(iszero(value) || ode_positive(value,x,constant,depth+1))return true;
  if(issymbol(value) && value!=x && value!=constant) {
    U* binding=get_binding(value);
    return binding!=value && ode_nonnegative(binding,x,constant,depth+1);
  }
  if(car(value)==symbol(POWER) && length(value)==3 &&
     isposint(caddr(value)) && iseveninteger(caddr(value))) {
    ode_smooth(cadr(value),x,constant,depth+1);return true;
  }
  if(car(value)==symbol(ADD) || car(value)==symbol(MULTIPLY)) {
    for(U* term=cdr(value);iscons(term);term=cdr(term))
      if(!ode_nonnegative(car(term),x,constant,depth+1))return false;
    return true;
  }
  return false;
}

/* Return rooted [r,p,q] such that F=r+p*y+q*y'. This is structural induction,
 * not evaluation at three guessed samples. Dependent denominators, functions,
 * products and higher derivatives cannot disappear during simplification. */
static void ode_linear(U* expression,U* x,U* y,U* constant,unsigned depth) {
  ode_depth(depth);save();
  p1=expression;p2=x;p3=y;p4=constant;
  p5=alloc_tensor(3);
  for(int i=0;i<3;++i)p5->u.tensor->elem[i]=zero;
  if(equal(p1,p3)) p5->u.tensor->elem[1]=one;
  else if(car(p1)==symbol(DERIVATIVE) || car(p1)==symbol(SYMBOL_D)) {
    if(car(p1)==symbol(SYMBOL_D) && get_arglist(symbol(SYMBOL_D))!=symbol(NIL))
      ode_fail("dsolve: d is a user function; use derivative");
    if((length(p1)!=3 && !(length(p1)==4 && equal(cadddr(p1),one))) ||
       !equal(cadr(p1),p3) || caddr(p1)!=p2)
      ode_fail("dsolve: only the explicit first derivative is supported");
    p5->u.tensor->elem[2]=one;
  } else if(car(p1)==symbol(ADD) || car(p1)==symbol(MULTIPLY)) {
    bool product=car(p1)==symbol(MULTIPLY);
    if(product)p5->u.tensor->elem[0]=one;
    p6=cdr(p1);
    while(iscons(p6)) {
      ode_linear(car(p6),p2,p3,p4,depth+1);p7=pop();
      if(product) {
        bool left=!iszero(p5->u.tensor->elem[1]) || !iszero(p5->u.tensor->elem[2]);
        bool right=!iszero(p7->u.tensor->elem[1]) || !iszero(p7->u.tensor->elem[2]);
        if(left && right)ode_fail("dsolve: nonlinear equation is not supported");
        for(int i=1;i<3;++i) {
          push(p5->u.tensor->elem[i]);push(p7->u.tensor->elem[0]);multiply();
          push(p7->u.tensor->elem[i]);push(p5->u.tensor->elem[0]);multiply();add();
          p5->u.tensor->elem[i]=pop();
        }
        push(p5->u.tensor->elem[0]);push(p7->u.tensor->elem[0]);multiply();
        p5->u.tensor->elem[0]=pop();
      } else for(int i=0;i<3;++i) {
        push(p5->u.tensor->elem[i]);push(p7->u.tensor->elem[i]);add();
        p5->u.tensor->elem[i]=pop();
      }
      p6=cdr(p6);
    }
  } else if(car(p1)==symbol(POWER) && length(p1)==3 && equal(caddr(p1),one)) {
    ode_linear(cadr(p1),p2,p3,p4,depth+1);p5=pop();
  } else if(issymbol(p1) && p1!=p2 && p1!=p4 && get_binding(p1)!=p1) {
    ode_linear(get_binding(p1),p2,p3,p4,depth+1);p5=pop();
  } else {
    // Reject dependent expressions and their function name even if eval would
    // cancel them, invoke an existing y definition, or conceal a denominator.
    ode_independent(p1,p2,car(p3),depth+1);
    ode_smooth(p1,p2,p4,depth+1);
    push(p1);eval();p5->u.tensor->elem[0]=pop();
    ode_smooth(p5->u.tensor->elem[0],p2,p4,depth+1);
  }
  push(p5);restore();
}

static void ode_primitive(U* expression,U* x,U* constant) {
  save();p1=expression;p2=x;p3=constant;
  push(p1);push(p2);integral();p4=pop();
  ode_smooth(p4,p2,p3,0);
  push(p4);push(p2);derivative();push(p1);subtract();simplify();
  p5=pop();if(!iszero(p5))ode_fail("dsolve: primitive derivative is not proved");
  push(p4);restore();
}

void eval_compact_dsolve(void) {
  int argc=length(p1);
  if(argc!=4 && argc!=5)ode_fail("dsolve: expected dsolve(F,y(x),x[,C])");
  // Integral and derivative rules introduce these intrinsic constants even
  // when the input does not mention them. Rebinding can make both rules agree
  // on a wrong result, so a zero symbolic residual alone cannot certify it.
  if(get_binding(symbol(PI))!=symbol(PI) || get_arglist(symbol(PI))!=symbol(NIL) ||
     get_binding(symbol(E))!=symbol(E) || get_arglist(symbol(E))!=symbol(NIL))
    ode_fail("dsolve: intrinsic pi and exp(1) must not be rebound");
  // p1 remains the complete raw request until every potentially allocating
  // operation has finished. p2/p3/p4 are x, y(x), and the arbitrary constant.
  p2=cadddr(p1);p3=caddr(p1);
  if(!ode_variable(p2) || !iscons(p3) || length(p3)!=2 ||
     !ode_variable(car(p3)) || car(p3)==p2 || cadr(p3)!=p2)
    ode_fail("dsolve: expected explicit dependent function and variable");
  if(argc==5)p4=car(cddddr(p1));
  else {scan((char*)"C");p4=pop();}
  if(!ode_variable(p4) || p4==p2 || p4==car(p3) ||
     get_binding(p4)!=p4 || get_arglist(p4)!=symbol(NIL))
    ode_fail("dsolve: integration constant must be distinct and unbound");
  p8=get_binding(p2);p9=get_arglist(p2);set_binding(p2,p2);
  p5=cadr(p1);
  if(car(p5)==symbol(SETQ) || car(p5)==symbol(TESTEQ)) {
    if(length(p5)!=3)ode_fail("dsolve: invalid equation arity");
    ode_linear(cadr(p5),p2,p3,p4,0);p6=pop();
    ode_linear(caddr(p5),p2,p3,p4,0);p7=pop();
    for(int i=0;i<3;++i){push(p6->u.tensor->elem[i]);push(p7->u.tensor->elem[i]);subtract();p6->u.tensor->elem[i]=pop();}
  } else {ode_linear(p5,p2,p3,p4,0);p6=pop();}
  U* q=p6->u.tensor->elem[2];
  if(!isrational(q) || iszero(q))ode_fail("dsolve: derivative coefficient must be a nonzero rational constant");
  // p5 = p/q, p6 = -r/q. Keep all coefficients rooted across integrations.
  push(p6->u.tensor->elem[1]);push(q);divide();p5=pop();
  push(p6->u.tensor->elem[0]);push(q);divide();negate();p6=pop();
  ode_smooth(p5,p2,p4,0);ode_smooth(p6,p2,p4,0);
  ode_primitive(p5,p2,p4);exponential();p7=pop();
  ode_smooth(p7,p2,p4,0);
  push(p7);push(p6);multiply();
  // Integrating factor is positive everywhere by construction, exp(real).
  ode_primitive(pop(),p2,p4);push(p4);add();push(p7);divide();p3=pop();
  // Prove y'+(p/q)y-g/q is exactly zero before publishing any solution.
  push(p3);push(p2);derivative();push(p5);push(p3);multiply();add();
  push(p6);subtract();simplify();p7=pop();
  if(!iszero(p7))ode_fail("dsolve: final equation residual is not proved zero");
  set_binding_and_arglist(p2,p8,p9);push(p3);
}
