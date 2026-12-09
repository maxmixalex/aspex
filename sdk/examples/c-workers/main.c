/* SPDX-License-Identifier: MIT. Independent application; no firmware symbols. */
#include "aspex_c_workers.h"
#include <errno.h>
#include <reent.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct c_workers_report {
  ax_u32 size, version, stage, failure_line;
  ax_u32 numeric_jobs, published_blocks, prevented_restarts, cross_worker_frees;
  ax_u32 isolated_ooms, resumed_jobs, stopped_workers, finalizers;
  struct aspex_c_worker_result failed_job;
};
static struct c_workers_report report = {.size = sizeof(report), .version = 1};
static void* published;
/* An observer can bind the exact ELF and inspect a complete POD record here.
 * Stage 1 is main completion; stage 2 is finalization after all tasks retired. */
__attribute__((noinline)) void c_workers_checkpoint(const struct c_workers_report* state) {
  __asm__ volatile("" : : "r"(state) : "memory");
}
static ax_i32 numeric(void* argument) {
  ax_i32 identity = (ax_i32)(uintptr_t)argument;
  for (unsigned i = 0; i < 32; ++i) {
    errno = identity;
    char* end;
    if (strtol("4321!", &end, 10) != 4321 || *end != '!' || errno != identity)
      return -1;
    double value = strtod("0.125", &end);
    if (*end || value != 0.125 || errno != identity)
      return -2;
    char output[48];
    /* The fixed 48-byte array bounds this intentional libc formatting check. */
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    if (snprintf(output, sizeof(output), "%lld/%.3f", 1234567890123LL, value) != 19 ||
        strcmp(output, "1234567890123/0.125"))
      return -3;
    void* block = calloc(1, 64);
    if (!block)
      return -4;
    void* grown = realloc(block, 112);
    if (!grown) {
      free(block);
      return -5;
    }
    free(grown);
    if (aspex_c_worker_stop_requested())
      return -6;
  }
  return identity;
}
static ax_i32 produce(void* ignored) {
  (void)ignored;
  char* block = malloc(96);
  if (!block)
    return -1;
  for (unsigned i = 0; i < 96; ++i)
    block[i] = (char)(i ^ 0x35u);
  published = block; /* The foreground reads only after a successful join. */
  return 31;
}
static ax_i32 consume(void* pointer) {
  const char* block = pointer;
  for (unsigned i = 0; i < 96; ++i)
    if (block[i] != (char)(i ^ 0x35u))
      return -1;
  free(pointer); /* Routes to the successful producer's retained arena. */
  return 32;
}
static ax_i32 exhaust_conversion(void* ignored) {
  (void)ignored;
  void* held = malloc(3800);
  if (!held)
    return -1;
  char extreme[1024];
  extreme[0] = '0';
  extreme[1] = '.';
  for (unsigned i = 2; i < sizeof(extreme) - 1; ++i)
    extreme[i] = (char)('1' + i % 9);
  extreme[sizeof(extreme) - 1] = 0;
  char* end;
  volatile double value = _strtod_r(__getreent(), extreme, &end);
  (void)value;
  free(held);
  return -2; /* Expected: the job-local mprec OOM boundary, not this return. */
}
static ax_i32 cooperative(void* ignored) {
  (void)ignored;
  while (!aspex_c_worker_stop_requested()) {
  }
  ++report.stopped_workers;
  return 45;
}
static int join_job(ax_i32 handle, struct aspex_c_worker_result* result) {
  return aspex_c_worker_join(handle, 4096, result) == AX_OK;
}
static void finalize(void) {
  void* block = malloc(64);
  if (!block || report.stopped_workers != 1)
    report.failure_line = __LINE__;
  free(block);
  ++report.finalizers;
  report.stage = 2;
  c_workers_checkpoint(&report);
}
#define REQUIRE(test)                                                                              \
  do {                                                                                             \
    if (!(test)) {                                                                                 \
      report.failure_line = __LINE__;                                                              \
      goto failed;                                                                                 \
    }                                                                                              \
  } while (0)
int main(void) {
  ax_i32 first, second;
  struct aspex_c_worker_result one, two;
  REQUIRE(atexit(finalize) == 0);
  errno = 79;
  REQUIRE(aspex_c_worker_start(0, numeric, (void*)111, 8192, &first) == AX_OK);
  REQUIRE(aspex_c_worker_start(1, numeric, (void*)222, 8192, &second) == AX_OK);
  REQUIRE(join_job(first, &one) && join_job(second, &two));
  REQUIRE(!one.status && one.value == 111 && !two.status && two.value == 222 && errno == 79);
  report.numeric_jobs = 2;
  REQUIRE(aspex_c_worker_start(0, produce, NULL, 8192, &first) == AX_OK);
  REQUIRE(join_job(first, &one) && !one.status && one.value == 31 && published);
  ++report.published_blocks;
  REQUIRE(aspex_c_worker_start(0, numeric, (void*)111, 8192, &first) == AX_E_BUSY);
  ++report.prevented_restarts;
  REQUIRE(aspex_c_worker_start(1, consume, published, 8192, &second) == AX_OK);
  REQUIRE(join_job(second, &two) && !two.status && two.value == 32);
  ++report.cross_worker_frees;
  published = NULL;
  REQUIRE(aspex_c_worker_start(0, exhaust_conversion, NULL, 8192, &first) == AX_OK);
  REQUIRE(aspex_c_worker_start(1, numeric, (void*)222, 8192, &second) == AX_OK);
  REQUIRE(join_job(first, &one) && join_job(second, &two));
  report.failed_job = one;
  REQUIRE(one.status == AX_E_RESOURCE && one.error == ENOMEM && one.failed_requests &&
          !two.status && two.value == 222 && errno == 79);
  ++report.isolated_ooms;
  REQUIRE(aspex_c_worker_start(0, numeric, (void*)111, 8192, &first) == AX_OK);
  REQUIRE(join_job(first, &one) && !one.status && one.value == 111);
  ++report.resumed_jobs;
  REQUIRE(aspex_c_worker_start(0, cooperative, NULL, 8192, &first) == AX_OK);
  report.stage = 1;
  c_workers_checkpoint(&report);
  return 0;
failed:
  c_workers_checkpoint(&report);
  return 1;
}
