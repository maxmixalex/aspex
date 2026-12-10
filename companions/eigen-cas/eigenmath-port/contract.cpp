/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "eigen_cas.h"
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static char output[8192];
static unsigned checks;
static int cancel(void*) {
  return 1;
}
static void require(bool yes, const char* why) {
  ++checks;
  if (!yes) {
    fprintf(stderr, "FAIL: %s; error=%s output=%s\n", why, eigen_error(), output);
    abort();
  }
}
static void equal(const char* expression, const char* expected) {
  int r = eigen_eval(expression, output, sizeof(output));
  require(r == EIGEN_OK, expression);
  require(strcmp(output, expected) == 0, expression);
}
static int replay(const char* expression) {
#ifdef EIGEN_COMPACT_PROFILE
  return eigen_import_session(expression, output, sizeof(output));
#else
  return eigen_eval(expression, output, sizeof(output));
#endif
}
#ifdef EIGEN_COMPACT_PROFILE
/* Defined only by the host contract's synthetic rule provider. */
extern void eigen_contract_rules(unsigned);
static void intrinsic_constants(void) {
  const char* rejected[] = {"pi=2",
                            "pi(t)=t",
                            "for(pi,1,2,a=pi)",
                            "for(pi,2,1,a=pi)",
                            "sum(pi,1,2,pi)",
                            "product(pi,1,2,pi)",
                            "subst(exp(1),pi,quote(pi=2))",
                            "subst(exp(1),pi,quote(pi(t)=t))",
                            "subst(exp(1),pi,quote(for(pi,1,2,a=pi)))",
                            "subst(exp(1),pi,quote(sum(pi,1,2,pi)))",
                            "subst(exp(1),pi,quote(product(pi,1,2,pi)))",
                            "pi=pi"};
  for (unsigned i = 0; i < sizeof(rejected) / sizeof(*rejected); ++i) {
    require(eigen_eval(rejected[i], output, sizeof(output)) == EIGEN_ERROR, rejected[i]);
    require(strstr(eigen_error(), "pi and exp(1) are reserved constants") != NULL,
            "intrinsic rejection identifies the reserved constants");
    require(!eigen_statistics().live_bytes, "intrinsic rejection releases evaluator memory");
  }
  const char* records[] = {"pi=quote(2)\n", "subst(exp(1),pi,quote(pi=2))\n"};
  for (const char* record : records) {
    require(replay(record) == EIGEN_ERROR, "reserved intrinsic import must not be dropped");
    require(strstr(eigen_error(), "reserved constants") != NULL,
            "intrinsic import preserves the actual failure");
  }
  equal("(pi,exp(1))", "(pi,exp(1))\n");
  equal("integral(exp(-x^2),x)", "1/2 pi^(1/2) erf(x)\n");
  equal("e=2\n(e,exp(1))", "(2,exp(1))\n");
  equal("clear", "");
}
static void rule_capabilities(void) {
  for (unsigned mode = 1; mode <= 9; ++mode) {
    eigen_contract_rules(mode);
    if (mode == 6 || mode == 9) {
      require(eigen_eval("integral(x,x)", output, sizeof(output)) == EIGEN_ERROR,
              "matched unsupported answer / ordinary condition failure must not be skipped");
      require(eigen_statistics().live_bytes == 0, "rule failure releases evaluator memory");
    } else
      equal("integral(x,x)", "1/2 x^2\n");
  }
  eigen_contract_rules(0);
  require(eigen_eval("dsolve(x)", output, sizeof(output)) == EIGEN_ERROR,
          "ODE arity is explicit before argument evaluation");
  require(strstr(eigen_error(), "expected dsolve") != NULL, "ODE reports its supported interface");
  require(eigen_statistics().live_bytes == 0, "ODE rejection releases evaluator memory");
  equal("dsolve(d(y(x),x)-1,y(x),x)", "x + C\n");
  require(eigen_eval("dsolve(d(y(x),x)+y(x)^2,y(x),x)", output, sizeof(output)) == EIGEN_ERROR,
          "nonlinear ODE does not publish an incomplete solution family");
  equal("invg(((1,2),(3,4)))", "((-2,1),(3/2,-1/2))\n");
  require(eigen_eval("invg(((x,1),(1,0)))", output, sizeof(output)) == EIGEN_ERROR,
          "symbolic Gaussian pivots need an explicit domain contract");
  equal("eigenval(((1,0),(0,2)))", "((1,0),(0,2))\n");
  equal("eigenvec(((1,0),(0,2)))", "((1,0),(0,1))\n");
  equal("simplify(integral(x^2*exp(x),x)-exp(x)*(x^2-2*x+2))", "0\n");
  equal("simplify(d(integral(x^3*exp(2*x+1),x),x)-x^3*exp(2*x+1))", "0\n");
  equal("simplify(d(integral(exp(x^2),x),x)-exp(x^2))", "0\n");
  equal("simplify(d(integral(exp(-x^2),x),x)-exp(-x^2))", "0\n");
  equal("2+2", "4\n");
  equal("hermite(x,4)-(16*x^4-48*x^2+12)", "0\n");
  equal("hermite(x+1,3)-(8*(x+1)^3-12*(x+1))", "0\n");
  equal("d(hermite(x,n),x)-2*n*hermite(x,n-1)", "0\n");
  equal("laguerre(x,3)-(-x^3/6+3*x^2/2-3*x+1)", "0\n");
  equal("laguerre(x,3,2)-(-x^3/6+5*x^2/2-10*x+10)", "0\n");
  equal("legendre(x,4)-(35*x^4/8-15*x^2/4+3/8)", "0\n");
  equal("legendre(x,3,2)-15*x*(1-x^2)", "0\n");
}
#endif
int main(void) {
  eigen_configure(512u * 1024u, 1000000u);
#ifdef EIGEN_COMPACT_PROFILE
  intrinsic_constants();
  rule_capabilities();
#endif
  equal("1/3+1/6", "1/2\n");
  equal("100!", "93326215443944152681699238856266700490715968264381621468592963"
                "89521759999322991560894146397615651828625369792082722375825118"
                "5210916864000000000000000000000000\n");
  equal("simplify(sin(x)^2+cos(x)^2)", "1\n");
  equal("expand((x+1)^4)", "x^4 + 4 x^3 + 6 x^2 + 4 x + 1\n");
  equal("factor(x^4-1)", "(x - 1) (x + 1) (x^2 + 1)\n");
  equal("factor(360)", "2^3 3^2 5\n");
  equal("d(sin(x)*x^2,x)", "2 x sin(x) + x^2 cos(x)\n");
  equal("integral(x^2,x)", "1/3 x^3\n");
  equal("integral(sin(x),x)", "-cos(x)\n");
  equal("defint(x^2,x,0,1)", "1/3\n");
  equal("roots(x^2-2,x)", "(-2^(1/2),2^(1/2))\n");
  equal("det(((1,2),(3,4)))", "-2\n");
  equal("inv(((1,2),(3,4)))", "((-2,1),(3/2,-1/2))\n");
  equal("inner(((1,2),(3,4)),((5,6),(7,8)))", "((19,22),(43,50))\n");
  equal("float(sqrt(2))", "1.414213562\n");
  /* The optional read-only original-object importer emits these exact forms.
   * Verify value and rank; ordinary parentheses must never stand for a
   * singleton container. No original object service is called by the engine. */
  equal("314159", "314159\n");
  equal("(1/10^1)", "1/10\n");
  equal("(1+(-2)*sqrt(-1))", "1 - 2 i\n");
  equal("rank((2,4,8))", "1\n");
  equal("dim(((1,2,3),(4,5,6)),1)", "2\n");
  equal("dim(((1,2,3),(4,5,6)),2)", "3\n");
#ifdef EIGEN_COMPACT_PROFILE
  equal("solve(x^2-2,x)", "(-2^(1/2),2^(1/2))\n");
  equal("integral(integral(x,x),x)", "1/6 x^3\n");
  equal("simplify(d(integral(x*sin(x),x),x)-x*sin(x))", "0\n");
#else
  equal("solve(x^2-2,x)", "solve(x^2 - 2,x)\n"); /* unsupported, remains symbolic */
#endif
  equal("simplify((x^2-1)/(x-1))", "(x^2 - 1) / (x - 1)\n"); /* real limitation */
  equal("a=7", "");
  equal("a+1", "8\n");
  equal("f(x)=x^2+1", "");
  static char saved[4096];
  require(eigen_export_session(saved, sizeof(saved)) == EIGEN_OK, "session export");
  require(strstr(saved, "a=quote(7)\n") && strstr(saved, "f(x)=x^2 + 1\n"),
          "session contains bindings");
  eigen_reset();
  require(replay(saved) == EIGEN_OK, "session replay");
  equal("f(a)", "50\n");
  require(eigen_export_session(saved, 2) == EIGEN_OUTPUT_FULL, "bounded session export");
  equal("f(a)", "50\n");
  equal("b=quote(a)", "");
  equal("s=\"hello world\"", "");
  equal("q=float(1/7)", "");
  equal("m=((1/3,2),(3,4))", "");
  equal("r=1/x^3", "");
  require(eigen_export_session(saved, sizeof(saved)) == EIGEN_OK, "typed session export");
  require(strstr(saved, "0.14285714285714285") != NULL, "roundtrip double precision");
  eigen_reset();
  require(replay(saved) == EIGEN_OK, "typed session replay");
  equal("a=9", "");
  equal("b", "9\n");
  equal("s", "hello world\n");
  equal("q==float(1/7)", "1\n");
  equal("m[1,1]", "1/3\n");
  equal("r", "x^(-3)\n");
  equal("f(2)", "5\n");
  require(eigen_export_session(saved, sizeof(saved)) == EIGEN_OK, "stable bounded export fixture");
  size_t exported = strlen(saved);
  for (size_t cap = 1; cap < exported; ++cap) {
    require(eigen_export_session(saved, cap) == EIGEN_OUTPUT_FULL, "each bounded export offset");
    equal("f(2)", "5\n");
  }
  equal("tiny=1.0e308*10.0", "");
  require(eigen_export_session(saved, sizeof(saved)) == EIGEN_INVALID,
          "reject nonfinite session value");
  equal("a", "9\n");
  require(eigen_eval("1/0", output, sizeof(output)) == EIGEN_ERROR, "division error");
  require(eigen_statistics().live_bytes == 0, "error releases all memory");
  equal("a", "a\n"); /* defined policy: errors clear session */
#ifdef EIGEN_COMPACT_PROFILE
  require(eigen_eval("1.0e309", output, sizeof(output)) == EIGEN_ERROR,
          "reject overflowing decimal literal");
  require(!strcmp(eigen_error(), "floating literal out of range"), "literal range diagnostic");
  require(!eigen_statistics().live_bytes, "literal range error releases memory");
#endif
  equal("2+2", "4\n");
  eigen_set_interrupt(cancel, NULL);
  require(eigen_eval("expand((x+1)^9)", output, sizeof(output)) == EIGEN_CANCELLED,
          "cooperative cancellation");
  require(eigen_statistics().live_bytes == 0, "cancel releases memory");
  eigen_set_interrupt(NULL, NULL);
  equal("2+2", "4\n");
  require(eigen_eval("zero(2147483647,2147483647)", output, sizeof(output)) == EIGEN_ERROR,
          "dimension overflow");
  require(eigen_eval("unit(65536)", output, sizeof(output)) == EIGEN_ERROR,
          "identity dimension product overflow");
  require(eigen_eval("hilbert(65536)", output, sizeof(output)) == EIGEN_ERROR,
          "Hilbert dimension product overflow");
  char deep[262];
  memset(deep, '(', 130);
  deep[130] = '1';
  memset(deep + 131, ')', 130);
  deep[261] = 0;
  require(eigen_eval(deep, output, sizeof(output)) == EIGEN_LIMIT, "parser nesting limit");
  require(eigen_eval("zero(2,2,2,2,2,2,2,2,2,2,2,2,2,2,2,2,2,2,2,2,2,2,2,2,2)", output,
                     sizeof(output)) == EIGEN_ERROR,
          "rank overflow");
  require(eigen_eval("f(x)=f(x)\nf(1)", output, sizeof(output)) == EIGEN_ERROR,
          "recursive function");
  require(strstr(eigen_error(), "frame overflow") != NULL, "controlled recursion failure");
  equal("2+2", "4\n");
  require(eigen_eval("100!", output, 4) == EIGEN_OUTPUT_FULL, "bounded output");
  require(output[3] == 0, "output remains terminated");
  equal("2+2", "4\n");
  eigen_configure(512u * 1024u, 20);
  require(eigen_eval("2+2", output, sizeof(output)) == EIGEN_LIMIT, "work limit");
  require(eigen_statistics().live_bytes == 0, "limit releases memory");
  eigen_configure(256, 1000000u);
  require(eigen_eval("2+2", output, sizeof(output)) == EIGEN_OOM, "initialization OOM");
  require(eigen_statistics().live_bytes == 0, "initialization OOM releases memory");
  for (size_t position = 0; position < 2; ++position) {
    eigen_configure(512u * 1024u, 1000000u);
    equal("big=100!", "");
    eigen_fail_after(position);
    require(eigen_export_session(saved, sizeof(saved)) == EIGEN_OOM,
            "session export allocation failure");
    require(eigen_statistics().live_bytes == 0, "failed export releases every owned allocation");
    eigen_fail_after(SIZE_MAX);
    equal("2+2", "4\n");
  }
  size_t injections = 0;
  for (size_t i = 0; i < 512; ++i) {
    eigen_configure(512u * 1024u, 1000000u);
    eigen_fail_after(i);
    int rc = eigen_eval("expand((x+1)^6)", output, sizeof(output));
    require(rc == EIGEN_OOM || rc == EIGEN_OK, "injected allocation failure");
    if (rc == EIGEN_OOM) {
      ++injections;
      require(eigen_statistics().live_bytes == 0, "fault reset releases allocations");
    }
    eigen_fail_after(SIZE_MAX);
    equal("2+2", "4\n");
    eigen_reset();
    require(eigen_statistics().live_bytes == 0, "explicit reset releases allocations");
  }
  printf("{\"checks\":%u,\"allocation_failure_positions\":%zu,\"status\":"
         "\"passed\"}\n",
         checks, injections);
  return 0;
}
