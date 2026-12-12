/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "eigen_cas.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cstdint>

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
static char output[4096], saved[4096], after[4096];
static void ok(bool condition) {
  ++checks;
  if (!condition) {
    std::fprintf(stderr, "binding check %u: %s; output=%s\n", checks, eigen_error(), output);
    std::abort();
  }
}
static void evaluate(const char* input) {
  ok(eigen_eval(input, output, sizeof(output)) == EIGEN_OK);
}
static void checkpoint(void) {
  ok(eigen_export_session(saved, sizeof(saved)) == EIGEN_OK);
}
static void unchanged(void) {
  ok(eigen_export_session(after, sizeof(after)) == EIGEN_OK);
  ok(!std::strcmp(saved, after));
}
static int binding(const char* name, size_t capacity = sizeof(output)) {
  size_t before = eigen_statistics().live_bytes;
  int status = eigen_display_variable(name, name ? std::strlen(name) : 0, output, capacity);
  struct eigen_stats stats = eigen_statistics();
  ok(stats.live_bytes == before);
  if (peak < stats.peak_bytes)
    peak = stats.peak_bytes;
  return status;
}
static int cancel(void* context) {
  unsigned* count = static_cast<unsigned*>(context);
  return ++*count >= 1;
}
int main(void) {
  for (size_t budget = 32768; budget <= 49152; budget += 16384) {
    eigen_configure(budget, 1000000);
    ok(binding("missing") != EIGEN_OK && !output[0]);
    evaluate("a=list(x,1/3,vector(7),matrix(vector(2,3)),\"label\")\nx=9\n7/3");
    checkpoint();
    ok(binding("a") == EIGEN_OK &&
       !std::strcmp(output, "list(x,1/3,vector(7),matrix(vector(2,3)),\"label\")\n"));
    unchanged();
    size_t bytes = std::strlen(output);
    for (size_t capacity = 1; capacity <= bytes; ++capacity) {
      ok(binding("a", capacity) == EIGEN_OUTPUT_FULL && !output[0]);
      unchanged();
    }
    ok(binding("a") == EIGEN_OK);
    size_t allocations = eigen_statistics().allocations;
    for (size_t at = 0; at < allocations; ++at) {
      eigen_fail_after(at);
      ok(binding("a") == EIGEN_OOM && !output[0]);
      ++failures;
      eigen_fail_after(SIZE_MAX);
      unchanged();
    }
    const char* invalid[] = {"missing", "list", "last", "x+1", "a=99", "", NULL};
    for (const char* name : invalid) {
      ok(binding(name) != EIGEN_OK && !output[0]);
      unchanged();
    }
    /* A range may be a nonterminated slice in the saved definition. */
    const char name_span[] = {'a', '=', '7'};
    ok(eigen_display_variable(name_span, 1, output, sizeof(output)) == EIGEN_OK);
    unchanged();
    evaluate("f(t)=do(x=99,t+1)\n7/3");
    checkpoint();
    ok(binding("f") == EIGEN_OK && std::strstr(output, "do(") && std::strstr(output, "99"));
    unchanged();
    ok(binding("x") == EIGEN_OK && !std::strcmp(output, "9\n"));
    unchanged();
    ok(eigen_display_answer(0, output, sizeof(output)) == EIGEN_OK &&
       !std::strcmp(output, "7/3\n"));
    unchanged();
    evaluate("d=0.70710678118654746\nz=-0.0\nlarge=1.0e+20\n7/3");
    checkpoint();
    ok(binding("d") == EIGEN_OK && !std::strcmp(output, "0.70710678118654746\n"));
    unchanged();
    ok(binding("z") == EIGEN_OK && !std::strcmp(output, "-0.0\n"));
    unchanged();
    ok(binding("large") == EIGEN_OK && !std::strcmp(output, "1.0e+20\n"));
    unchanged();
    ok(eigen_display_answer(1, output, sizeof(output)) == EIGEN_OK &&
       !std::strcmp(output, "2.333333333\n"));
    unchanged();
    evaluate("text=axvalue(\"1T4.61220a62\")\n7/3");
    checkpoint();
    ok(binding("text") != EIGEN_OK && !output[0]);
    unchanged();
    evaluate("a=list(zero(100),1/7)\n7/3");
    checkpoint();
    unsigned calls = 0;
    eigen_set_interrupt(cancel, &calls);
    ok(binding("a") == EIGEN_CANCELLED && !output[0] && calls == 1);
    eigen_set_interrupt(NULL, NULL);
    unchanged();
    ok(binding("a") == EIGEN_OK);
    unchanged();
    eigen_reset();
    ok(!eigen_statistics().live_bytes);
  }
  std::printf("{\"checks\":%u,\"allocation_failures\":%u,\"maximum_peak\":%zu}\n", checks, failures,
              peak);
}
