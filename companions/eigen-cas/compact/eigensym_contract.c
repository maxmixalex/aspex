/* SPDX-License-Identifier: GPL-2.0-or-later
 * This is a test fixture, not part of the optional module. */
#include "eigensym_api.h"
#include <stddef.h>
#include <stdint.h>
struct poll_state {
  uint32_t calls, stop;
  int32_t status;
};
int32_t cas_eigensym_contract_poll(void* context) {
  struct poll_state* state = context;
  ++state->calls;
  return state->stop && state->calls >= state->stop ? state->status : CAS_ES_OK;
}

#ifdef CAS_ES_ARM_FIXTURE
_Static_assert(sizeof(struct cas_eigensym_request) == 96, "ARM request size");
_Static_assert(offsetof(struct cas_eigensym_request, scale) == 56, "ARM certificates");
#else
#include <assert.h>
#include <float.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static uint32_t random_state = 1;
static uint32_t random_value(void) {
  random_state = random_state * 1664525u + 1013904223u;
  return random_state;
}
static struct cas_eigensym_request request(double* input, double* work, uint32_t n,
                                           struct poll_state* state) {
  struct cas_eigensym_request r = {0};
  r.version = CAS_EIGENSYM_VERSION;
  r.bytes = sizeof(r);
  r.order = n;
  r.work_doubles = 2 * n * n + n;
  r.max_sweeps = CAS_EIGENSYM_MAX_SWEEPS;
  r.input = input;
  r.work = work;
  r.poll = cas_eigensym_contract_poll;
  r.context = state;
  return r;
}

int main(void) {
  uint32_t cases = 0;
  for (uint32_t n = 1; n <= 32; ++n) {
    size_t bytes = n * n * sizeof(double);
    double* input = malloc(bytes);
    double* saved = malloc(bytes);
    double* work = malloc((2 * n * n + n) * sizeof(double));
    assert(input && saved && work);
    for (uint32_t i = 0; i < n; ++i)
      for (uint32_t j = i; j < n; ++j)
        input[i * n + j] = input[j * n + i] = ((int)(random_value() % 2049) - 1024) / 64.0;
    memcpy(saved, input, bytes);
    struct poll_state state = {0};
    struct cas_eigensym_request r = request(input, work, n, &state);
    assert(cas_eigensym_entry(&r) == CAS_ES_OK);
    assert(r.residual <= r.tolerance && r.orthogonality <= r.tolerance);
    assert(memcmp(input, saved, bytes) == 0);
    ++cases;
    uint32_t total = state.calls;
    /* Every cooperative cancellation boundary for a dense nontrivial case,
     * including validation, rotation, certificate and the final publication. */
    for (uint32_t cut = 1; cut <= total; cut += n == 4 ? 1 : total) {
      state = (struct poll_state){0, cut, CAS_ES_CANCELLED};
      r = request(input, work, n, &state);
      assert(cas_eigensym_entry(&r) == CAS_ES_CANCELLED);
      assert(state.calls == cut && memcmp(input, saved, bytes) == 0);
      ++cases;
    }
    state = (struct poll_state){0, 1, CAS_ES_WORK_LIMIT};
    r = request(input, work, n, &state);
    assert(cas_eigensym_entry(&r) == CAS_ES_WORK_LIMIT);
    state.status = -17;
    assert(cas_eigensym_entry(&r) == CAS_ES_CALLBACK);
    r.work_doubles--;
    assert(cas_eigensym_entry(&r) == CAS_ES_STORAGE);
    free(work);
    free(saved);
    free(input);
    cases += 3;
  }
  double input[4] = {1, 1, 1, 2}, work[10];
  struct poll_state state = {0};
  struct cas_eigensym_request r = request(input, work, 2, &state);
  r.input = work;
  assert(cas_eigensym_entry(&r) == CAS_ES_ARGUMENT);
  r.input = (const double*)&r;
  assert(cas_eigensym_entry(&r) == CAS_ES_ARGUMENT);
  r.input = (const double*)(UINTPTR_MAX & ~(uintptr_t)7);
  assert(cas_eigensym_entry(&r) == CAS_ES_ARGUMENT);
  r.input = input;
  r.work = (double*)(UINTPTR_MAX & ~(uintptr_t)7);
  assert(cas_eigensym_entry(&r) == CAS_ES_ARGUMENT);
  r.work = work;
  r.order = UINT32_MAX;
  assert(cas_eigensym_entry(&r) == CAS_ES_ARGUMENT);
  r.order = 0;
  assert(cas_eigensym_entry(&r) == CAS_ES_ARGUMENT);
  r.order = 2;
  r.flags = 1;
  assert(cas_eigensym_entry(&r) == CAS_ES_ARGUMENT);
  r.flags = 0;
  r.max_sweeps = 65;
  assert(cas_eigensym_entry(&r) == CAS_ES_ARGUMENT);
  r.max_sweeps = 64;
  input[1] = NAN;
  assert(cas_eigensym_entry(&r) == CAS_ES_NONFINITE);
  input[1] = INFINITY;
  assert(cas_eigensym_entry(&r) == CAS_ES_NONFINITE);
  input[1] = nextafter(1, 2);
  assert(cas_eigensym_entry(&r) == CAS_ES_NONSYMMETRIC);
  input[0] = input[1] = input[2] = input[3] = DBL_MAX;
  assert(cas_eigensym_entry(&r) == CAS_ES_RANGE);
  input[0] = input[1] = input[2] = DBL_TRUE_MIN;
  input[3] = 0;
  assert(cas_eigensym_entry(&r) == CAS_ES_ACCURACY);
  cases += 13;
  printf("eigensym sanitizer contracts: %u passed\n", cases);
  return 0;
}
#endif
