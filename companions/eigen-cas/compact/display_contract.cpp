/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "eigen_cas.h"
#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cstdint>

/* Display does not use pager or integration services. Host libm is the numeric
 * backend; matched production phase tests cover the separately loaded math. */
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
static size_t greatest_peak;
static char output[4096], saved[4096], after[4096];

static void ok(bool condition) {
  ++checks;
  if (!condition) {
    std::fprintf(stderr, "display check %u failed: %s; output=%s\n", checks, eigen_error(), output);
    std::abort();
  }
}
static void evaluate(const char* expression) {
  ok(eigen_eval(expression, output, sizeof(output)) == EIGEN_OK);
}
static void checkpoint(void) {
  ok(eigen_export_session(saved, sizeof(saved)) == EIGEN_OK);
}
static int display(int approximate, size_t capacity = sizeof(output)) {
  size_t live = eigen_statistics().live_bytes;
  int status = eigen_display_answer(approximate, output, capacity);
  struct eigen_stats stats = eigen_statistics();
  ok(stats.live_bytes == live);
  if (stats.peak_bytes > greatest_peak)
    greatest_peak = stats.peak_bytes;
  return status;
}
static void unchanged(void) {
  ok(eigen_export_session(after, sizeof(after)) == EIGEN_OK);
  ok(!std::strcmp(saved, after));
}
static bool uniform_vector(char digit) {
  if (std::strlen(output) != 1002 || output[0] != '(' || output[1001] != '\n')
    return false;
  for (unsigned i = 0; i < 500; ++i)
    if (output[1 + 2 * i] != digit || output[2 + 2 * i] != (i == 499 ? ')' : ','))
      return false;
  return true;
}
static int interrupt(void* opaque) {
  unsigned* count = static_cast<unsigned*>(opaque);
  return ++*count >= 2;
}
static void parser_positions(void) {
  struct position_case {
    const char* input;
    uint32_t offset;
  } cases[] = {{"1+)", 2}, {"a=2\nsin(]", 8}, {"sin(1", 5}, {"\"broken\n", 0}, {"2+(3*]", 5}};
  for (const auto& item : cases) {
    eigen_configure(32768, 1000000);
    ok(eigen_eval(item.input, output, sizeof(output)) == EIGEN_ERROR);
    ok(eigen_error_offset() == item.offset);
    ok(!eigen_statistics().live_bytes);
    evaluate("2+2");
    ok(eigen_error_offset() == UINT32_MAX);
  }
  eigen_configure(32768, 1000000);
  ok(eigen_eval("sin(]", output, 1) == EIGEN_ERROR);
  ok(eigen_error_offset() == 4); // a parser error cannot turn into echo overflow
  const char* unlocated[] = {"1/0", "(1,2)[3]"};
  for (const char* input : unlocated) {
    ok(eigen_eval(input, output, sizeof(output)) == EIGEN_ERROR);
    ok(eigen_error_offset() == UINT32_MAX);
  }
  eigen_configure(32768, 1000000);
  ok(eigen_eval("mod(2^200000,97)", output, sizeof(output)) == EIGEN_OOM);
  ok(eigen_error_offset() == UINT32_MAX);
  eigen_configure(32768, 1000000);
  ok(eigen_eval("2^16000", output, 8) == EIGEN_OUTPUT_FULL);
  ok(eigen_error_offset() == UINT32_MAX);
  eigen_reset();
  ok(!eigen_statistics().live_bytes);
}
int main(void) {
  parser_positions();
  for (size_t budget = 32768; budget <= 49152; budget += 16384) {
    eigen_configure(budget, 1000000);
    ok(display(0) == EIGEN_ERROR && !std::strcmp(eigen_error(), "Ans is not available"));
    evaluate("a=7\n1/3");
    checkpoint();
    for (unsigned i = 0; i < 20; ++i) {
      ok(display(1) == EIGEN_OK && !std::strcmp(output, "0.3333333333\n"));
      unchanged();
      ok(display(0) == EIGEN_OK && !std::strcmp(output, "1/3\n"));
      unchanged();
    }
    evaluate("x+1/3");
    evaluate("x=9");
    checkpoint();
    ok(display(1) == EIGEN_OK && !std::strcmp(output, "0.3333333333 + x\n"));
    unchanged();
    ok(display(0) == EIGEN_OK && !std::strcmp(output, "1/3 + x\n"));
    unchanged();
    evaluate("f(1/3)");
    evaluate("f(t)=do(a=99,t^2)");
    checkpoint();
    ok(display(1) == EIGEN_OK && !std::strcmp(output, "f(0.3333333333)\n"));
    unchanged();
    evaluate("quote(a=99)");
    checkpoint();
    ok(display(1) == EIGEN_OK);
    unchanged();
    evaluate("a");
    ok(!std::strcmp(output, "7\n"));
    evaluate("(1/3,sqrt(2),pi,exp(1))");
    checkpoint();
    ok(display(1) == EIGEN_OK &&
       !std::strcmp(output, "(0.3333333333,1.414213562,3.141592654,2.718281828)\n"));
    unchanged();
    /* Count allocations in the operation under test, not the export printer. */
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
    for (size_t capacity = 1; capacity < 60; ++capacity) {
      int status = display(1, capacity);
      ok(status == EIGEN_OUTPUT_FULL || status == EIGEN_OK);
      if (status != EIGEN_OK)
        ok(!output[0]);
      unchanged();
    }
    evaluate("x=quote(x)\n(1/3)*x^(-7/2)");
    checkpoint();
    ok(display(0) == EIGEN_OK);
    allocations = eigen_statistics().allocations;
    for (size_t limit = 0; limit < allocations; ++limit) {
      eigen_fail_after(limit);
      ok(display(0) == EIGEN_OOM && !output[0]);
      ++failures;
      eigen_fail_after(SIZE_MAX);
      unchanged();
      ok(display(0) == EIGEN_OK);
    }
    evaluate("10^1000");
    checkpoint();
    ok(display(1) == EIGEN_ERROR && !output[0] &&
       std::strstr(eigen_error(), "approximation unavailable"));
    unchanged();
    ok(display(0) == EIGEN_OK && std::strlen(output) == 1002 && output[0] == '1');
    unchanged();
    evaluate("1/7+2*i");
    checkpoint();
    ok(display(1) == EIGEN_OK);
    unchanged();
    struct special_case {
      const char* expression;
      const char* decimal;
    } special[] = {{"erf(1)", "0.8427007929\n"},
                   {"erfc(1)", "0.1572992071\n"},
                   {"besselj(1,2)", "0.1149034849\n"},
                   {"bessely(1,2)", "-1.650682607\n"},
                   {"Gamma(1/3)", "2.678938535\n"}};
    for (const auto& item : special) {
      evaluate(item.expression);
      checkpoint();
      ok(display(1) == EIGEN_OK && !std::strcmp(output, item.decimal));
      unchanged();
      ok(display(0) == EIGEN_OK);
      unchanged();
    }
    evaluate("Gamma(172)");
    checkpoint();
    ok(display(1) == EIGEN_ERROR && !output[0]);
    unchanged();
    ok(display(0) == EIGEN_OK);
    unchanged();
    /* Enough real normalization work to cancel after entry, not at its first
     * check. The exact AST remains usable by the very next display call. */
    evaluate("zero(80)");
    checkpoint();
    unsigned interrupts = 0;
    eigen_set_interrupt(interrupt, &interrupts);
    ok(display(1) == EIGEN_CANCELLED && !output[0] && interrupts == 2);
    eigen_set_interrupt(NULL, NULL);
    unchanged();
    ok(display(0) == EIGEN_OK);
    unchanged();
    eigen_reset();
    ok(!eigen_statistics().live_bytes);
    eigen_configure(budget, 1000000);
    evaluate("a=7\nzero(500)");
    checkpoint();
    /* All exact zero cells share one immutable positive DOUBLE zero when
     * approximated. This whole vector now fits the smaller heap budget. */
    ok(display(1) == EIGEN_OK && uniform_vector('0'));
    unchanged();
    ok(display(0) == EIGEN_OK && uniform_vector('0'));
    unchanged();
    /* Nonzero conversions still create independent numeric atoms. Preserve
     * the same-size quota failure and the saved exact answer after it. */
    eigen_reset();
    ok(!eigen_statistics().live_bytes);
    eigen_configure(budget, 1000000);
    evaluate("a=7\nsubst(1,0,zero(500))");
    checkpoint();
    int quota_status = display(1);
    if (budget == 32768)
      ok(quota_status == EIGEN_OOM && !output[0]);
    else
      ok(quota_status == EIGEN_OK && uniform_vector('1'));
    unchanged();
    ok(display(0) == EIGEN_OK && uniform_vector('1'));
    unchanged();
    ok(greatest_peak <= budget);
    evaluate("1/7");
    checkpoint();
    eigen_reset();
    ok(!eigen_statistics().live_bytes);
    eigen_configure(budget, 1000000);
    ok(eigen_import_session(saved, output, sizeof(output)) == EIGEN_OK);
    checkpoint();
    ok(display(0) == EIGEN_OK);
    unchanged();
    eigen_reset();
    ok(!eigen_statistics().live_bytes);
  }
  std::printf("{\"checks\":%u,\"allocation_failures\":%u,\"maximum_peak\":%zu}\n", checks, failures,
              greatest_peak);
}
