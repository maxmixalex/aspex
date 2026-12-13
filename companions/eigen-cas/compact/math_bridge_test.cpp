/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "phase.h"
#include "eigensym_api.h"
#include "nroots_api.h"
#include <cassert>
#include <csetjmp>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <initializer_list>
extern "C" void cas_set_host(const struct cas_host*);
extern "C" int32_t cas_eigensym_calculate(struct cas_eigensym_request*);
extern "C" int32_t cas_nroots_calculate(struct cas_nroots_request*);
static std::jmp_buf stopped;
static unsigned ticks, budget, failures, attempts, invoked;
static int32_t terminal;
void stop(char* message) {
  assert(!strcmp(message, "numeric resource unavailable"));
  std::longjmp(stopped, 1);
}
extern "C" int cas_runtime_pressure_tick(void) {
  if (!budget)
    return 0;
  --budget;
  ++ticks;
  return 1;
}
static int32_t enter(void* context) {
  assert(context == &budget);
  ++attempts;
  if (failures) {
    --failures;
    return CAS_LEAF_ALLOCATION_FAILED;
  }
  if (terminal)
    return terminal;
  ++invoked;
  return AX_OK;
}
static int32_t numeric(void* context, uint32_t, double, double, double* output) {
  int32_t status = enter(context);
  if (!status)
    *output = 2;
  return status;
}
static int32_t eigensym(void* context, struct cas_eigensym_request*) {
  return enter(context);
}
static int32_t nroots(void* context, struct cas_nroots_request*) {
  return enter(context);
}
static int32_t evaluate(unsigned kind) {
  if (!kind) {
    if (setjmp(stopped))
      return terminal ? terminal : AX_E_RESOURCE;
    double (*volatile function)(int, double) = jn;
    assert(function(0, 1) == 2);
    return AX_OK;
  }
  if (kind == 1) {
    struct cas_eigensym_request request = {};
    return cas_eigensym_calculate(&request);
  }
  struct cas_nroots_request request = {};
  return cas_nroots_calculate(&request);
}
int main() {
  const struct cas_host host = {CAS_PHASE_VERSION, sizeof(host), &budget, numeric, NULL,
                                eigensym,          nroots};
  cas_set_host(&host);
  for (unsigned kind = 0; kind != 3; ++kind) {
    for (int32_t status : {AX_OK, AX_E_RESOURCE, AX_E_IO, AX_E_CANCELLED}) {
      ticks = attempts = invoked = 0;
      budget = 32;
      terminal = status;
      failures = status ? 0 : 3;
      assert(evaluate(kind) == status);
      assert(attempts == (status ? 1u : 4u));
      assert(ticks == (status ? 0u : 3u) && invoked == !status);
    }
    ticks = attempts = invoked = terminal = 0;
    budget = 32;
    failures = 100;
    assert(evaluate(kind) == AX_E_RESOURCE);
    assert(attempts == 33 && ticks == 32 && !budget && !invoked);
  }
  ticks = attempts = invoked = terminal = 0;
  budget = 32;
  failures = 3;
  assert(evaluate(0) == AX_OK);
  failures = 5;
  assert(evaluate(1) == AX_OK);
  failures = 100;
  assert(evaluate(2) == AX_E_RESOURCE);
  assert(ticks == 32 && !budget && invoked == 2 && attempts == 35);
  cas_set_host(NULL);
  assert(cas_eigensym_calculate(NULL) == AX_E_UNAVAILABLE);
  assert(cas_nroots_calculate(NULL) == AX_E_UNAVAILABLE);
  std::puts("math bridge retry: 16 cases PASS");
}
