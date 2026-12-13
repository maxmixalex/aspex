/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "eigen_cas.h"
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include "defs.h"
#undef malloc
#undef free
#undef strdup

int cas_paged_determinant(void) {
  return 0;
}
extern "C" int cas_paged_cleanup(void) {
  return 0;
}
int eigen_read_rule(unsigned, char*, unsigned) {
  return 0;
}

static unsigned checks, failures;
static size_t peak;
static char output[4096], saved[4096], again[4096];
static const char* expression;

static void ok(bool condition) {
  ++checks;
  if (!condition) {
    std::fprintf(stderr, "values check %u failed: %s; input=%s; output=%s\n", checks, eigen_error(),
                 expression ? expression : "", output);
    std::abort();
  }
  if (eigen_statistics().peak_bytes > peak)
    peak = eigen_statistics().peak_bytes;
}
static void evaluate(const char* input, const char* expected = NULL) {
  expression = input;
  ok(eigen_eval(input, output, sizeof(output)) == EIGEN_OK);
  if (expected)
    ok(!std::strcmp(output, expected));
}
static void checkpoint(void) {
  ok(eigen_export_session(saved, sizeof(saved)) == EIGEN_OK);
}
static void unchanged(void) {
  ok(eigen_export_session(again, sizeof(again)) == EIGEN_OK);
  ok(!std::strcmp(saved, again));
}
static int display(int approximate, size_t capacity = sizeof(output)) {
  size_t live = eigen_statistics().live_bytes;
  int result = eigen_display_answer(approximate, output, capacity);
  ok(eigen_statistics().live_bytes == live);
  return result;
}
static void reset(size_t budget) {
  eigen_reset();
  ok(!eigen_statistics().live_bytes);
  eigen_configure(budget, 1000000);
}
static void shape(int rank, int first, int second = 0) {
  U* value = binding[LAST];
  ok(istensor(value));
  ok(value->u.tensor->ndim == rank && value->u.tensor->dim[0] == first);
  if (rank == 2)
    ok(value->u.tensor->dim[1] == second);
}
static void round_trip(size_t budget) {
  checkpoint();
  reset(budget);
  ok(eigen_import_session(saved, output, sizeof(output)) == EIGEN_OK);
  unchanged();
}
static int interrupt(void* opaque) {
  unsigned* calls = static_cast<unsigned*>(opaque);
  return ++*calls >= 2;
}

int main(void) {
  for (size_t budget = 32768; budget <= 49152; budget += 16384) {
    reset(budget);
    evaluate("vector(7)", "vector(7)\n");
    shape(1, 1);
    round_trip(budget);
    shape(1, 1);
    evaluate("last[1]", "7\n");
    evaluate("matrix(vector(2))", "matrix(vector(2))\n");
    shape(2, 1, 1);
    round_trip(budget);
    shape(2, 1, 1);
    evaluate("det(last)", "2\n");
    evaluate("inv(matrix(vector(2)))", "matrix(vector(1/2))\n");
    shape(2, 1, 1);
    evaluate("matrix(vector(1,2,3))", "matrix(vector(1,2,3))\n");
    shape(2, 1, 3);
    evaluate("transpose(last)", "matrix(vector(1),vector(2),vector(3))\n");
    shape(2, 3, 1);
    round_trip(budget);
    shape(2, 3, 1);
    evaluate("dim(last,2)", "1\n");
    evaluate("tensor(vector(1,2,1),vector(4,5))", "tensor(vector(1,2,1),vector(4,5))\n");
    shape(3, 1);
    round_trip(budget);
    evaluate("last[1,2,1]", "5\n");
    evaluate("inner(vector(2),vector(3))", "6\n");
    evaluate("x=9\nsolve(vector(x=2),vector(x))", "vector(2)\n");
    shape(1, 1);
    evaluate("x", "9\n");
    evaluate("solve(vector(x=2),x)", "2\n");
    evaluate("solve(x-2,vector(x))", "vector(2)\n");
    evaluate("solve(vector(x+y=3,x-y=1),vector(x,y))", "(2,1)\n");
    evaluate("x", "9\n");
    evaluate("x=quote(x)");
    evaluate("matrix(vector(1,2),vector(3,4))", "((1,2),(3,4))\n");
    shape(2, 2, 2);
    evaluate("list()", "list()\n");
    round_trip(budget);
    evaluate("length(last)", "0\n");
    evaluate("list(2,vector(3),matrix(vector(4)),list(),\"hi\")",
             "list(2,vector(3),matrix(vector(4)),list(),\"hi\")\n");
    round_trip(budget);
    evaluate("last[3]", "matrix(vector(4))\n");
    shape(2, 1, 1);
    evaluate("a=list(1,2,3)\na[2]=vector(9)\na", "list(1,vector(9),3)\n");
    evaluate("item(a,2)", "vector(9)\n");
    evaluate("append(list(1),list(2))", "list(1,list(2))\n");
    evaluate("concat(list(1),list(),list(2,3))", "list(1,2,3)\n");
    evaluate("length(vector(9))", "1\n");
    evaluate("a=list(1)\nb=a\na[1]=2\nb", "list(1)\n");
    evaluate("f(t)=list(t,vector(t+1))\nf(2)", "list(2,vector(3))\n");
    round_trip(budget);
    evaluate("f(3)", "list(3,vector(4))\n");
    reset(budget);
    evaluate("a=list(x,sqrt(2),list(1/3))\nx=9\na", "list(x,2^(1/2),list(1/3))\n");
    checkpoint();
    ok(display(1) == EIGEN_OK && !std::strcmp(output, "list(x,1.414213562,list(0.3333333333))\n"));
    unchanged();
    ok(display(0) == EIGEN_OK && !std::strcmp(output, "list(x,2^(1/2),list(1/3))\n"));
    unchanged();
    round_trip(budget);
    evaluate("a[1]", "x\n");
    evaluate("float(list(sqrt(2),list(1/3)))", "list(1.414213562,list(0.3333333333))\n");
    evaluate("a=quote(vector(7))\na", "vector(7)\n");
    /* The variable binding is a call, while evaluating it constructs a tensor. */
    U* a = usr_symbol((char*)"a");
    ok(iscons(get_binding(a)) && car(get_binding(a)) == symbol(COMPACT_VECTOR));
    round_trip(budget);
    a = usr_symbol((char*)"a");
    ok(iscons(get_binding(a)) && car(get_binding(a)) == symbol(COMPACT_VECTOR));
    evaluate("a=quote(axvalue(\"1Q+1.00000001+1.00000002\"))");
    checkpoint();
    ok(std::strstr(saved, "axvalue(\"1C") != NULL);
    round_trip(budget);
    a = usr_symbol((char*)"a");
    ok(car(get_binding(a)) == symbol(COMPACT_VALUE_LITERAL));
    evaluate("a", "1/2\n");
    evaluate("list(axvalue(\"1D8000000000000000\"),axvalue(\"1D0000000000000001\"))");
    round_trip(budget);
    U* value = binding[LAST];
    uint64_t negative_zero = 0, subnormal = 0;
    std::memcpy(&negative_zero, &cadr(value)->u.d, sizeof(negative_zero));
    std::memcpy(&subnormal, &caddr(value)->u.d, sizeof(subnormal));
    ok(negative_zero == UINT64_C(0x8000000000000000) && subnormal == 1);
    evaluate("list(axvalue(\"1T4.61220a62\"))");
    round_trip(budget);
    ok(!std::strcmp(cadr(binding[LAST])->u.str, "a\"\nb"));

    const char* bad[] = {"vector()",
                         "vector(list(1))",
                         "vector(vector(1))",
                         "matrix()",
                         "matrix(vector(1),vector(2,3))",
                         "matrix(1)",
                         "solve(vector(),vector(x))",
                         "solve(vector(x=1),vector())",
                         "solve(vector(x=1),vector(x=7))",
                         "solve(vector(x^2=1),vector(x))",
                         "solve(vector(x+(a=2)),vector(x))",
                         "tensor(vector(0),vector(1))",
                         "tensor(vector(2,2),vector(1))",
                         "list(1)[0]",
                         "list(1)[2]",
                         "list(1)[1,1]",
                         "item(list(),1)",
                         "item(vector(1),1)",
                         "length(matrix(vector(1)))",
                         "append(vector(1),2)",
                         "concat(list(1),vector(2))",
                         "list(1)+list(2)",
                         "2*list(1)",
                         "list(1)^2",
                         "list=1",
                         "vector(x)=x",
                         "axvalue(1)",
                         "axvalue(\"\")",
                         "axvalue(\"2L0.\")",
                         "axvalue(\"1L0.x\")",
                         "axvalue(\"1Q+1.00000001+1.00000000\")",
                         "axvalue(\"1Q-1.00000000+1.00000001\")",
                         "axvalue(\"1Q+1.00000002+1.00000004\")",
                         "axvalue(\"1D7ff0000000000000\")",
                         "axvalue(\"1S2.7820\")",
                         "axvalue(\"1S0.\")",
                         "axvalue(\"1S5.236c697374\")",
                         "axvalue(\"1T1.00\")",
                         "axvalue(\"1C0.\")",
                         "axvalue(\"1A1.0.\")",
                         "axvalue(\"1Lfffffffff.\")",
                         "(list(1),list(2))",
                         "a=vector(1)\na[1]=list(2)",
                         "a=vector(1)\na[1]=\"text\"",
                         "axvalue(\"1A1.1.L0.\")",
                         "axvalue(\"1A1.1.A1.1.Q+1.00000001+1.00000001\")"};
    for (const char* input : bad) {
      reset(budget);
      expression = input;
      ok(eigen_eval(input, output, sizeof(output)) == EIGEN_ERROR);
      ok(!eigen_statistics().live_bytes);
    }
    reset(budget);
    evaluate("x=9\ny=8\n7", "7\n");
    checkpoint();
    const char* solve = "solve(vector(x+y=3,x-y=1),vector(x,y))";
    evaluate(solve, "(2,1)\n");
    size_t solve_allocations = eigen_statistics().allocations;
    for (size_t limit = 0; limit < solve_allocations; ++limit) {
      reset(budget);
      ok(eigen_import_session(saved, output, sizeof(output)) == EIGEN_OK);
      eigen_fail_after(limit);
      expression = solve;
      ok(eigen_eval(solve, output, sizeof(output)) == EIGEN_OOM);
      ++failures;
      ok(!eigen_statistics().live_bytes);
      eigen_fail_after(SIZE_MAX);
      ok(eigen_import_session(saved, output, sizeof(output)) == EIGEN_OK);
      unchanged();
    }
    reset(budget);
    evaluate("list(matrix(vector(1/3)),sqrt(2),list(pi,1/7))");
    checkpoint();
    ok(display(1) == EIGEN_OK);
    size_t allocations = eigen_statistics().allocations;
    for (size_t limit = 0; limit < allocations; ++limit) {
      eigen_fail_after(limit);
      ok(display(1) == EIGEN_OOM && !output[0]);
      ++failures;
      eigen_fail_after(SIZE_MAX);
      unchanged();
      ok(display(0) == EIGEN_OK);
    }
    for (size_t capacity = 1; capacity < 90; ++capacity) {
      int status = display(1, capacity);
      ok(status == EIGEN_OUTPUT_FULL || status == EIGEN_OK);
      if (status != EIGEN_OK)
        ok(!output[0]);
      unchanged();
    }
    reset(budget);
    evaluate("list(zero(80),matrix(vector(1/7)))");
    checkpoint();
    unsigned calls = 0;
    eigen_set_interrupt(interrupt, &calls);
    ok(display(1) == EIGEN_CANCELLED && !output[0] && calls == 2);
    eigen_set_interrupt(NULL, NULL);
    unchanged();
    ok(display(0) == EIGEN_OK);
    unchanged();
    reset(budget);
    evaluate("list(matrix(vector(1/3)),list(2,x),vector(9))");
    checkpoint();
    reset(budget);
    ok(eigen_import_session(saved, output, sizeof(output)) == EIGEN_OK);
    allocations = eigen_statistics().allocations;
    for (size_t limit = 0; limit < allocations; ++limit) {
      reset(budget);
      eigen_fail_after(limit);
      ok(eigen_import_session(saved, output, sizeof(output)) == EIGEN_OOM);
      ++failures;
      ok(!eigen_statistics().live_bytes);
      eigen_fail_after(SIZE_MAX);
    }
    reset(budget);
    ok(eigen_import_session(saved, output, sizeof(output)) == EIGEN_OK);
    unchanged();
    reset(budget);
  }
  std::printf("{\"checks\":%u,\"allocation_failures\":%u,\"maximum_peak\":%zu}\n", checks, failures,
              peak);
}
