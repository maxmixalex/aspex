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
static int interrupt(void* opaque) {
  unsigned* count = static_cast<unsigned*>(opaque);
  return ++*count >= 2;
}
int main(void) {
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
    evaluate("zero(500)");
    checkpoint();
    int quota_status = display(1);
    ok(quota_status == EIGEN_OK || quota_status == EIGEN_OOM);
    if (budget == 32768)
      ok(quota_status == EIGEN_OOM);
    unchanged();
    ok(display(0) == EIGEN_OK);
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
