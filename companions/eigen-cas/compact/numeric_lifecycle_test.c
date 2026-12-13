/* SPDX-License-Identifier: GPL-2.0-or-later
 * Actual supervisor policy; deliberately hostile synthetic engine/provider
 * verifies that a resource latch cannot be hidden by a normal engine return. */
#define CAS_CONTRACT
#include "supervisor.c"
#include <assert.h>
#include "eigen_cas.h"

static struct ax_api api;
static int engine_token, leaf_token;
static unsigned fault, matrix, loads, releases, calls, leaf_release_attempts;
static int32_t leaf_math(double a, double b, double* out) {
  (void)a;
  (void)b;
  ++calls;
  *out = 2;
  return AX_OK;
}
static int32_t leaf_matrix(struct cas_eigensym_request* request) {
  assert(request->version == CAS_EIGENSYM_VERSION);
  ++calls;
  return CAS_ES_OK;
}
static int32_t engine(const struct ax_api* original, const struct cas_host* host,
                      struct cas_evaluation* evaluation) {
  assert(original == &api && host->bytes == sizeof(*host));
  struct cas_eigensym_request request = {.version = CAS_EIGENSYM_VERSION, .bytes = sizeof(request)};
  double value = 0;
  int32_t result =
      matrix ? host->eigensym(host->context, &request) : host->math(host->context, 0, 1, 2, &value);
  evaluation->status = result ? EIGEN_ERROR : EIGEN_OK;
  if (fault == 2 || fault == 3) {
    assert(result == AX_E_RESOURCE);
    unsigned before = loads;
    assert(host->eigensym(host->context, &request) == AX_E_RESOURCE);
    assert(host->math(host->context, 0, 1, 2, &value) == AX_E_RESOURCE);
    assert(host->rule(host->context, UINT32_MAX, NULL, 0) == AX_E_RESOURCE);
    assert(loads == before);
  } else
    assert(result == (fault == 1   ? AX_E_NOT_FOUND
                      : fault == 4 ? AX_E_IO
                      : fault == 5 ? CAS_LEAF_ALLOCATION_FAILED
                      : fault == 6 ? AX_E_RESOURCE
                                   : AX_OK));
  return AX_OK; /* A compromised evaluator cannot erase terminal ownership. */
}
enum sequential_fault { SEQUENTIAL_OK, SEQUENTIAL_ALLOC, SEQUENTIAL_LOAD_OWNED, SEQUENTIAL_UNLOAD };
struct sequential_case {
  enum sequential_fault fault;
  unsigned step, load_count, release_count, entry_count;
  int32_t callback_status, phase_status;
  const char* trace;
};
static const struct sequential_case sequential_cases[] = {
    {SEQUENTIAL_OK, 0, 4, 3, 3, AX_OK, AX_OK, "EPpuBbuPpue"},
    {SEQUENTIAL_ALLOC, 1, 2, 0, 0, CAS_LEAF_ALLOCATION_FAILED, AX_OK, "EPe"},
    {SEQUENTIAL_ALLOC, 2, 3, 1, 1, AX_E_RESOURCE, AX_OK, "EPpuBe"},
    {SEQUENTIAL_ALLOC, 3, 4, 2, 2, AX_E_RESOURCE, AX_OK, "EPpuBbuPe"},
    {SEQUENTIAL_LOAD_OWNED, 1, 2, 0, 0, AX_E_RESOURCE, AX_E_RESOURCE, "EPe"},
    {SEQUENTIAL_LOAD_OWNED, 2, 3, 1, 1, AX_E_RESOURCE, AX_E_RESOURCE, "EPpuBe"},
    {SEQUENTIAL_LOAD_OWNED, 3, 4, 2, 2, AX_E_RESOURCE, AX_E_RESOURCE, "EPpuBbuPe"},
    {SEQUENTIAL_UNLOAD, 1, 2, 1, 1, AX_E_RESOURCE, AX_E_RESOURCE, "EPpue"},
    {SEQUENTIAL_UNLOAD, 2, 3, 2, 2, AX_E_RESOURCE, AX_E_RESOURCE, "EPpuBbue"},
    {SEQUENTIAL_UNLOAD, 3, 4, 3, 3, AX_E_RESOURCE, AX_E_RESOURCE, "EPpuBbuPpue"},
};
static const struct sequential_case* sequential;
static uint32_t sequential_operation;
static int sequential_tokens[3];
static unsigned sequential_engine_owned, sequential_leaf_owned, sequential_step;
static unsigned sequential_live_leaves, sequential_peak_leaves, sequential_allocation_failed;
static unsigned sequential_attempts[3], sequential_entries, sequential_releases;
static char sequential_trace[32];
static unsigned sequential_trace_bytes;
static void sequential_event(char event) {
  assert(sequential_trace_bytes + 1 < sizeof(sequential_trace));
  sequential_trace[sequential_trace_bytes++] = event;
  sequential_trace[sequential_trace_bytes] = 0;
}
static uint32_t sequential_dependency(void) {
  return sequential_operation == CAS_MATH_JN ? CAS_BESSEL_J0 : CAS_BESSEL_Y1;
}
static int32_t sequential_parent(struct cas_bessel_request* request) {
  assert(sequential_leaf_owned == sequential_step && sequential_live_leaves == 1);
  assert(sequential_step == 1 || sequential_step == 3);
  assert(request->version == CAS_BESSEL_VERSION && request->bytes == sizeof(*request));
  assert(request->kind == (sequential_operation == CAS_MATH_JN ? CAS_BESSEL_JN : CAS_BESSEL_YN));
  assert(request->argument == 2.5 && request->order == -3 && !request->reserved);
  ++sequential_entries;
  sequential_event('p');
  if (sequential_step == 1) {
    assert(!request->cache_count);
    request->wanted = sequential_dependency();
    request->wanted_argument = 1.25;
    request->result = -11; /* A partial parent result cannot be published. */
    return CAS_BESSEL_NEED_SCALAR;
  }
  assert(request->cache_count == 1 && request->cache[0].dependency == sequential_dependency());
  assert(!request->cache[0].reserved && request->cache[0].argument == 1.25 &&
         request->cache[0].value == 0.75);
  request->result = 42;
  return AX_OK;
}
static int32_t sequential_base(double a, double b, double* output) {
  assert(sequential_leaf_owned == 2 && sequential_live_leaves == 1);
  assert(a == 1.25 && b == 0);
  ++sequential_entries;
  sequential_event('b');
  *output = 0.75;
  return AX_OK;
}
static int32_t sequential_engine(const struct ax_api* original, const struct cas_host* host,
                                 struct cas_evaluation* evaluation) {
  assert(original == &api && host->bytes == sizeof(*host) && sequential_engine_owned);
  double value = -77;
  int32_t result = host->math(host->context, sequential_operation, 2.5, -3, &value);
  assert(result == sequential->callback_status);
  assert(value == (result == AX_OK ? 42 : -77));
  evaluation->status = result ? EIGEN_ERROR : EIGEN_OK;
  if (sequential->phase_status == AX_E_RESOURCE) {
    unsigned old_loads = loads, old_releases = releases, old_entries = sequential_entries;
    struct cas_eigensym_request matrix_request = {.version = CAS_EIGENSYM_VERSION,
                                                  .bytes = sizeof(matrix_request)};
    struct cas_nroots_request roots_request = {.version = CAS_NROOTS_VERSION,
                                               .bytes = sizeof(roots_request)};
    assert(host->math(host->context, sequential_operation, 2.5, -3, &value) == AX_E_RESOURCE);
    assert(host->math(host->context, 0, 1, 2, &value) == AX_E_RESOURCE);
    assert(host->eigensym(host->context, &matrix_request) == AX_E_RESOURCE);
    assert(host->nroots(host->context, &roots_request) == AX_E_RESOURCE);
    assert(host->rule(host->context, UINT32_MAX, NULL, 0) == AX_E_RESOURCE);
    assert(loads == old_loads && releases == old_releases && sequential_entries == old_entries);
  }
  return AX_OK; /* A normal engine return cannot clear terminal leaf ownership. */
}
static ax_status sequential_load(const char* path, const struct ax_overlay_identity* identity,
                                 struct ax_overlay* out) {
  sequential_allocation_failed = 0;
  if (!strcmp(path, cas_engine_asset.path)) {
    assert(!sequential_engine_owned && !sequential_leaf_owned);
    assert(identity == &cas_engine_asset.identity);
    sequential_engine_owned = 1;
    sequential_event('E');
    out->allocation = &engine_token;
    out->entry = (uintptr_t)sequential_engine;
    return AX_OK;
  }
  assert(sequential_engine_owned && !sequential_leaf_owned && !sequential_live_leaves);
  assert(sequential_step < 3);
  ++sequential_step;
  const struct cas_asset* asset = sequential_step == 2 ? &cas_bessel_assets[sequential_dependency()]
                                                       : &cas_math_assets[sequential_operation];
  assert(!strcmp(path, asset->path) && identity == &asset->identity);
  sequential_event(sequential_step == 2 ? 'B' : 'P');
  if (sequential->fault == SEQUENTIAL_ALLOC && sequential->step == sequential_step) {
    sequential_allocation_failed = 1;
    return AX_E_RESOURCE;
  }
  sequential_leaf_owned = sequential_step;
  ++sequential_live_leaves;
  if (sequential_live_leaves > sequential_peak_leaves)
    sequential_peak_leaves = sequential_live_leaves;
  assert(sequential_live_leaves == 1); /* Parent and scalar can never coexist. */
  out->allocation = &sequential_tokens[sequential_step - 1];
  if (sequential->fault == SEQUENTIAL_LOAD_OWNED && sequential->step == sequential_step)
    return AX_E_IO; /* Failed loader cleanup: entry unpublished, owner retained. */
  out->entry = sequential_step == 2 ? (uintptr_t)sequential_base : (uintptr_t)sequential_parent;
  return AX_OK;
}
static ax_status sequential_unload(struct ax_overlay* module) {
  module->entry = 0;
  if (module->allocation == &engine_token) {
    assert(sequential_engine_owned);
    sequential_engine_owned = 0;
    sequential_event('e');
  } else {
    assert(sequential_leaf_owned && sequential_live_leaves == 1);
    unsigned index = sequential_leaf_owned - 1;
    assert(module->allocation == &sequential_tokens[index]);
    assert(++sequential_attempts[index] == 1);
    assert(sequential->fault != SEQUENTIAL_LOAD_OWNED || sequential->step != index + 1);
    ++sequential_releases;
    sequential_event('u');
    if (sequential->fault == SEQUENTIAL_UNLOAD && sequential->step == index + 1)
      return AX_E_IO;
    sequential_leaf_owned = 0;
    --sequential_live_leaves;
  }
  *module = (struct ax_overlay){0};
  return AX_OK;
}
static void sequential_bessel(void) {
  assert(CAS_LEAF_ALLOCATION_FAILED == -100);
  for (unsigned kind = 0; kind < 2; ++kind) {
    sequential_operation = kind ? CAS_MATH_YN : CAS_MATH_JN;
    for (size_t i = 0; i < sizeof(sequential_cases) / sizeof(sequential_cases[0]); ++i) {
      sequential = &sequential_cases[i];
      loads = releases = 0;
      sequential_engine_owned = sequential_leaf_owned = sequential_step = 0;
      sequential_live_leaves = sequential_peak_leaves = sequential_allocation_failed = 0;
      sequential_entries = sequential_releases = sequential_trace_bytes = 0;
      sequential_trace[0] = 0;
      for (unsigned j = 0; j < 3; ++j)
        sequential_attempts[j] = 0;
      struct cas_evaluation evaluation = {0};
      int32_t result = cas_evaluate_phase(&api, &evaluation);
      assert(result == sequential->phase_status);
      assert(evaluation.status == (sequential->callback_status ? EIGEN_ERROR : EIGEN_OK));
      assert(loads == sequential->load_count && sequential_releases == sequential->release_count);
      assert(releases == 1 + sequential_releases && sequential_entries == sequential->entry_count);
      assert(!strcmp(sequential_trace, sequential->trace));
      assert(!sequential_engine_owned && sequential_peak_leaves <= 1);
      if (sequential->phase_status == AX_E_RESOURCE) {
        assert(sequential_leaf_owned == sequential->step && sequential_live_leaves == 1);
        /* This synthetic scope ends here. The retained leaf is for Core's
         * finish_scope; the supervisor must neither retry nor release it twice. */
      } else
        assert(!sequential_leaf_owned && !sequential_live_leaves);
    }
  }
  sequential = NULL;
}

ax_status ax_overlay_load(const struct ax_api* original, const char* path,
                          const struct ax_overlay_identity* identity, struct ax_overlay* out) {
  assert(original == &api && identity && !out->allocation);
  ++loads;
  if (sequential)
    return sequential_load(path, identity, out);
  if (!strcmp(path, cas_engine_asset.path)) {
    out->allocation = &engine_token;
    out->entry = (uintptr_t)engine;
    return AX_OK;
  }
  assert(!strcmp(path, matrix ? cas_eigensym_asset.path : cas_math_assets[0].path));
  if (fault == 1 || fault == 4)
    return fault == 1 ? AX_E_NOT_FOUND : AX_E_IO;
  if (fault == 5 || fault == 6)
    return AX_E_RESOURCE;
  out->allocation = &leaf_token;
  if (fault == 2)
    return AX_E_IO; /* The loader's internal cleanup already failed. */
  out->entry = matrix ? (uintptr_t)leaf_matrix : (uintptr_t)leaf_math;
  return AX_OK;
}
ax_status ax_overlay_load_detailed(const struct ax_api* original, const char* path,
                                   const struct ax_overlay_identity* identity,
                                   struct ax_overlay* module, ax_u32* allocation_failed) {
  ax_status result = ax_overlay_load(original, path, identity, module);
  *allocation_failed =
      sequential ? sequential_allocation_failed : result == AX_E_RESOURCE && fault == 5;
  return result;
}
ax_status ax_overlay_unload(const struct ax_api* original, struct ax_overlay* module) {
  assert(original == &api && module->allocation);
  module->entry = 0;
  ++releases;
  if (sequential)
    return sequential_unload(module);
  if (module->allocation == &leaf_token) {
    ++leaf_release_attempts;
    assert(fault != 2); /* No second release attempt after failed load cleanup. */
    if (fault == 3)
      return AX_E_IO;
  } else
    assert(module->allocation == &engine_token);
  *module = (struct ax_overlay){0};
  return AX_OK;
}
int main(void) {
  for (matrix = 0; matrix < 2; ++matrix)
    for (fault = 0; fault < 7; ++fault) {
      loads = releases = calls = leaf_release_attempts = 0;
      struct cas_evaluation evaluation = {0};
      int32_t result = cas_evaluate_phase(&api, &evaluation);
      assert(result == (fault == 2 || fault == 3 ? AX_E_RESOURCE : AX_OK));
      assert(loads == 2 && calls == (fault == 0 || fault == 3));
      assert(leaf_release_attempts == (fault == 0 || fault == 3));
      assert(releases == 1 + leaf_release_attempts);
    }
  sequential_bessel();
  return 0;
}
