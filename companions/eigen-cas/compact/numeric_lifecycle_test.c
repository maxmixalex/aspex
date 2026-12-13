/* SPDX-License-Identifier: GPL-2.0-or-later
 * Actual supervisor policy; deliberately hostile synthetic engine/provider
 * verifies that a resource latch cannot be hidden by a normal engine return. */
#define CAS_CONTRACT
#include "supervisor.c"
#include <assert.h>
#include <stdio.h>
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
enum sequential_fault {
  SEQUENTIAL_OK,
  SEQUENTIAL_ALLOC,
  SEQUENTIAL_LOAD_OWNED,
  SEQUENTIAL_UNLOAD,
  SEQUENTIAL_ENTRY,
  SEQUENTIAL_ENTRY_UNLOAD,
  SEQUENTIAL_RECURSE,
  SEQUENTIAL_REENTER,
  SEQUENTIAL_ENTRY_ALLOC,
  SEQUENTIAL_ENTRY_ARGUMENT
};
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
static const struct sequential_case two_level_cases[] = {
    {SEQUENTIAL_OK, 0, 6, 5, 5, AX_OK, AX_OK, "EPpuBbuSsuBbuPpue"},
    {SEQUENTIAL_ALLOC, 1, 2, 0, 0, CAS_LEAF_ALLOCATION_FAILED, AX_OK, "EPe"},
    {SEQUENTIAL_ALLOC, 2, 3, 1, 1, AX_E_RESOURCE, AX_OK, "EPpuBe"},
    {SEQUENTIAL_ALLOC, 3, 4, 2, 2, AX_E_RESOURCE, AX_OK, "EPpuBbuSe"},
    {SEQUENTIAL_ALLOC, 4, 5, 3, 3, AX_E_RESOURCE, AX_OK, "EPpuBbuSsuBe"},
    {SEQUENTIAL_ALLOC, 5, 6, 4, 4, AX_E_RESOURCE, AX_OK, "EPpuBbuSsuBbuPe"},
    {SEQUENTIAL_LOAD_OWNED, 1, 2, 0, 0, AX_E_RESOURCE, AX_E_RESOURCE, "EPe"},
    {SEQUENTIAL_LOAD_OWNED, 2, 3, 1, 1, AX_E_RESOURCE, AX_E_RESOURCE, "EPpuBe"},
    {SEQUENTIAL_LOAD_OWNED, 3, 4, 2, 2, AX_E_RESOURCE, AX_E_RESOURCE, "EPpuBbuSe"},
    {SEQUENTIAL_LOAD_OWNED, 4, 5, 3, 3, AX_E_RESOURCE, AX_E_RESOURCE, "EPpuBbuSsuBe"},
    {SEQUENTIAL_LOAD_OWNED, 5, 6, 4, 4, AX_E_RESOURCE, AX_E_RESOURCE, "EPpuBbuSsuBbuPe"},
    {SEQUENTIAL_UNLOAD, 1, 2, 1, 1, AX_E_RESOURCE, AX_E_RESOURCE, "EPpue"},
    {SEQUENTIAL_UNLOAD, 2, 3, 2, 2, AX_E_RESOURCE, AX_E_RESOURCE, "EPpuBbue"},
    {SEQUENTIAL_UNLOAD, 3, 4, 3, 3, AX_E_RESOURCE, AX_E_RESOURCE, "EPpuBbuSsue"},
    {SEQUENTIAL_UNLOAD, 4, 5, 4, 4, AX_E_RESOURCE, AX_E_RESOURCE, "EPpuBbuSsuBbue"},
    {SEQUENTIAL_UNLOAD, 5, 6, 5, 5, AX_E_RESOURCE, AX_E_RESOURCE, "EPpuBbuSsuBbuPpue"},
    {SEQUENTIAL_ENTRY, 1, 2, 1, 1, AX_E_RESOURCE, AX_OK, "EPpue"},
    {SEQUENTIAL_ENTRY, 2, 3, 2, 2, AX_E_RESOURCE, AX_OK, "EPpuBbue"},
    {SEQUENTIAL_ENTRY, 3, 4, 3, 3, AX_E_IO, AX_OK, "EPpuBbuSsue"},
    {SEQUENTIAL_ENTRY, 4, 5, 4, 4, AX_E_RESOURCE, AX_OK, "EPpuBbuSsuBbue"},
    {SEQUENTIAL_ENTRY, 5, 6, 5, 5, AX_E_RESOURCE, AX_OK, "EPpuBbuSsuBbuPpue"},
    {SEQUENTIAL_ENTRY_UNLOAD, 2, 3, 2, 2, AX_E_RESOURCE, AX_E_RESOURCE, "EPpuBbue"},
    {SEQUENTIAL_ENTRY_UNLOAD, 3, 4, 3, 3, AX_E_RESOURCE, AX_E_RESOURCE, "EPpuBbuSsue"},
    {SEQUENTIAL_RECURSE, 2, 3, 2, 2, AX_E_RESOURCE, AX_OK, "EPpuBbue"},
    {SEQUENTIAL_REENTER, 1, 6, 5, 5, AX_OK, AX_OK, "EPpuBbuSsuBbuPpue"},
    {SEQUENTIAL_REENTER, 2, 6, 5, 5, AX_OK, AX_OK, "EPpuBbuSsuBbuPpue"},
    {SEQUENTIAL_REENTER, 3, 6, 5, 5, AX_OK, AX_OK, "EPpuBbuSsuBbuPpue"},
    {SEQUENTIAL_REENTER, 4, 6, 5, 5, AX_OK, AX_OK, "EPpuBbuSsuBbuPpue"},
    {SEQUENTIAL_REENTER, 5, 6, 5, 5, AX_OK, AX_OK, "EPpuBbuSsuBbuPpue"},
};
/* Gamma caches LOG and EXP values only after unloading each module. */
static const struct sequential_case gamma_cases[] = {
    {SEQUENTIAL_OK, 0, 6, 5, 5, AX_OK, AX_OK, "EPpuLluPpuXxuPpue"},
    {SEQUENTIAL_ALLOC, 1, 2, 0, 0, CAS_LEAF_ALLOCATION_FAILED, AX_OK, "EPe"},
    {SEQUENTIAL_ALLOC, 2, 3, 1, 1, AX_E_RESOURCE, AX_OK, "EPpuLe"},
    {SEQUENTIAL_ALLOC, 3, 4, 2, 2, AX_E_RESOURCE, AX_OK, "EPpuLluPe"},
    {SEQUENTIAL_ALLOC, 4, 5, 3, 3, AX_E_RESOURCE, AX_OK, "EPpuLluPpuXe"},
    {SEQUENTIAL_ALLOC, 5, 6, 4, 4, AX_E_RESOURCE, AX_OK, "EPpuLluPpuXxuPe"},
    {SEQUENTIAL_LOAD_OWNED, 1, 2, 0, 0, AX_E_RESOURCE, AX_E_RESOURCE, "EPe"},
    {SEQUENTIAL_LOAD_OWNED, 2, 3, 1, 1, AX_E_RESOURCE, AX_E_RESOURCE, "EPpuLe"},
    {SEQUENTIAL_LOAD_OWNED, 4, 5, 3, 3, AX_E_RESOURCE, AX_E_RESOURCE, "EPpuLluPpuXe"},
    {SEQUENTIAL_UNLOAD, 1, 2, 1, 1, AX_E_RESOURCE, AX_E_RESOURCE, "EPpue"},
    {SEQUENTIAL_UNLOAD, 2, 3, 2, 2, AX_E_RESOURCE, AX_E_RESOURCE, "EPpuLlue"},
    {SEQUENTIAL_UNLOAD, 3, 4, 3, 3, AX_E_RESOURCE, AX_E_RESOURCE, "EPpuLluPpue"},
    {SEQUENTIAL_UNLOAD, 4, 5, 4, 4, AX_E_RESOURCE, AX_E_RESOURCE, "EPpuLluPpuXxue"},
    {SEQUENTIAL_UNLOAD, 5, 6, 5, 5, AX_E_RESOURCE, AX_E_RESOURCE, "EPpuLluPpuXxuPpue"},
    {SEQUENTIAL_ENTRY, 1, 2, 1, 1, AX_E_IO, AX_OK, "EPpue"},
    {SEQUENTIAL_ENTRY, 2, 3, 2, 2, AX_E_IO, AX_OK, "EPpuLlue"},
    {SEQUENTIAL_ENTRY, 3, 4, 3, 3, AX_E_IO, AX_OK, "EPpuLluPpue"},
    {SEQUENTIAL_ENTRY, 4, 5, 4, 4, AX_E_IO, AX_OK, "EPpuLluPpuXxue"},
    {SEQUENTIAL_ENTRY, 5, 6, 5, 5, AX_E_IO, AX_OK, "EPpuLluPpuXxuPpue"},
    {SEQUENTIAL_ENTRY_ALLOC, 1, 2, 1, 1, AX_E_RESOURCE, AX_OK, "EPpue"},
    {SEQUENTIAL_ENTRY_ALLOC, 2, 3, 2, 2, AX_E_RESOURCE, AX_OK, "EPpuLlue"},
    {SEQUENTIAL_ENTRY_ALLOC, 4, 5, 4, 4, AX_E_RESOURCE, AX_OK, "EPpuLluPpuXxue"},
    {SEQUENTIAL_ENTRY_UNLOAD, 1, 2, 1, 1, AX_E_RESOURCE, AX_E_RESOURCE, "EPpue"},
    {SEQUENTIAL_ENTRY_UNLOAD, 4, 5, 4, 4, AX_E_RESOURCE, AX_E_RESOURCE, "EPpuLluPpuXxue"},
    {SEQUENTIAL_REENTER, 2, 6, 5, 5, AX_OK, AX_OK, "EPpuLluPpuXxuPpue"},
    {SEQUENTIAL_REENTER, 3, 6, 5, 5, AX_OK, AX_OK, "EPpuLluPpuXxuPpue"},
    {SEQUENTIAL_RECURSE, 1, 2, 1, 1, AX_E_ABI, AX_OK, "EPpue"},
    {SEQUENTIAL_ENTRY_ARGUMENT, 1, 2, 1, 1, AX_E_ARGUMENT, AX_OK, "EPpue"},
};
static const struct sequential_case* sequential;
static uint32_t sequential_operation;
static int sequential_tokens[5];
static unsigned sequential_nested, sequential_gamma;
static const struct cas_host* sequential_host;
static double* sequential_output;
static unsigned sequential_engine_owned, sequential_leaf_owned, sequential_step;
static unsigned sequential_live_leaves, sequential_peak_leaves, sequential_allocation_failed;
static unsigned sequential_attempts[5], sequential_entries, sequential_releases;
static char sequential_trace[32];
static unsigned sequential_trace_bytes;
static void sequential_event(char event) {
  assert(sequential_trace_bytes + 1 < sizeof(sequential_trace));
  sequential_trace[sequential_trace_bytes++] = event;
  sequential_trace[sequential_trace_bytes] = 0;
}
static uint32_t sequential_dependency(void) {
  if (sequential_nested)
    return sequential_operation == CAS_MATH_JN ? CAS_BESSEL_J0 : CAS_BESSEL_Y1;
  return sequential_operation == CAS_MATH_JN ? CAS_BESSEL_LOG : CAS_BESSEL_SIN;
}
static uint32_t sequential_scalar(void) {
  return sequential_operation == CAS_MATH_JN ? CAS_BESSEL_COS : CAS_BESSEL_SQRT;
}
static unsigned sequential_last_step(void) {
  return sequential_nested || sequential_gamma ? 5 : 3;
}
static void sequential_unpublished(void) {
  assert(sequential_output && *sequential_output == -77);
}
static int sequential_entry_failure(void) {
  sequential_unpublished();
  if (sequential->fault == SEQUENTIAL_REENTER && sequential->step == sequential_step) {
    unsigned old_loads = loads, old_releases = releases, old_entries = sequential_entries;
    double value = -88;
    assert(sequential_host->math(sequential_host->context, sequential_operation, 2.5,
                                 sequential_gamma ? 0 : -3, &value) == AX_E_RESOURCE);
    assert(sequential_host->math(sequential_host->context, 0, 1, 2, &value) == AX_E_RESOURCE);
    assert(value == -88 && loads == old_loads && releases == old_releases &&
           sequential_entries == old_entries && sequential_live_leaves == 1);
  }
  return (sequential->fault == SEQUENTIAL_ENTRY || sequential->fault == SEQUENTIAL_ENTRY_UNLOAD) &&
         sequential->step == sequential_step;
}
static int32_t sequential_parent(struct cas_bessel_request* request) {
  assert(sequential_leaf_owned == sequential_step && sequential_live_leaves == 1);
  assert(sequential_step == 1 || sequential_step == sequential_last_step());
  assert(request->version == CAS_BESSEL_VERSION && request->bytes == sizeof(*request));
  assert(request->kind == (sequential_operation == CAS_MATH_JN ? CAS_BESSEL_JN : CAS_BESSEL_YN));
  assert(request->argument == 2.5 && request->order == -3 && !request->reserved);
  ++sequential_entries;
  sequential_event('p');
  request->result = -11;
  if (sequential_entry_failure())
    return AX_E_IO;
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
static int32_t sequential_middle(struct cas_bessel_request* request) {
  assert(sequential_nested && (sequential_step == 2 || sequential_step == 4));
  assert(sequential_leaf_owned == sequential_step && sequential_live_leaves == 1);
  assert(request->version == CAS_BESSEL_VERSION && request->bytes == sizeof(*request));
  assert(request->kind ==
         (sequential_operation == CAS_MATH_JN ? CAS_BESSEL_BASE_J0 : CAS_BESSEL_BASE_Y1));
  assert(request->argument == 1.25 && request->order == 0 && !request->reserved);
  ++sequential_entries;
  sequential_event('b');
  request->result = -22;
  if (sequential_entry_failure())
    return AX_E_IO;
  if (sequential_step == 2) {
    assert(!request->cache_count);
    request->wanted = sequential->fault == SEQUENTIAL_RECURSE ? CAS_BESSEL_J0 : sequential_scalar();
    request->wanted_argument = 0.5;
    return CAS_BESSEL_NEED_SCALAR;
  }
  assert(request->cache_count == 1 && request->cache[0].dependency == sequential_scalar());
  assert(!request->cache[0].reserved && request->cache[0].argument == 0.5 &&
         request->cache[0].value == 0.25);
  request->result = 0.75;
  return AX_OK;
}
static int32_t sequential_base(double a, double b, double* output) {
  assert(sequential_leaf_owned == (sequential_nested ? 3 : 2) && sequential_live_leaves == 1);
  assert(a == (sequential_nested ? 0.5 : 1.25) && b == 0);
  ++sequential_entries;
  sequential_event(sequential_nested ? 's' : 'b');
  *output = -33;
  if (sequential_entry_failure())
    return AX_E_IO;
  *output = sequential_nested ? 0.25 : 0.75;
  return AX_OK;
}
static int32_t gamma_entry_status(void) {
  if (sequential_entry_failure())
    return AX_E_IO;
  if (sequential->step == sequential_step) {
    if (sequential->fault == SEQUENTIAL_ENTRY_ALLOC)
      return CAS_LEAF_ALLOCATION_FAILED;
    if (sequential->fault == SEQUENTIAL_ENTRY_ARGUMENT)
      return AX_E_ARGUMENT;
  }
  return AX_OK;
}
static int32_t gamma_parent(struct cas_bessel_request* request) {
  assert(sequential_gamma && !sequential_nested && sequential_step % 2 == 1);
  assert(sequential_leaf_owned == sequential_step && sequential_live_leaves == 1);
  assert(request->version == CAS_BESSEL_VERSION && request->bytes == sizeof(*request));
  assert(request->kind == CAS_BESSEL_TGAMMA && request->argument == 2.5 && request->order == 0 &&
         !request->reserved);
  assert(request->cache_count == (sequential_step - 1) / 2);
  ++sequential_entries;
  sequential_event('p');
  request->result = -11;
  int32_t status = gamma_entry_status();
  if (status != AX_OK)
    return status;
  if (sequential_step == 1) {
    request->wanted = sequential->fault == SEQUENTIAL_RECURSE ? CAS_BESSEL_J0 : CAS_BESSEL_LOG;
    request->wanted_argument = 1.25;
    return CAS_BESSEL_NEED_SCALAR;
  }
  assert(request->cache[0].dependency == CAS_BESSEL_LOG && !request->cache[0].reserved &&
         request->cache[0].argument == 1.25 && request->cache[0].value == 0.75);
  if (sequential_step == 3) {
    request->wanted = CAS_BESSEL_EXP;
    request->wanted_argument = 0.75;
    return CAS_BESSEL_NEED_SCALAR;
  }
  assert(sequential_step == 5 && request->cache[1].dependency == CAS_BESSEL_EXP &&
         !request->cache[1].reserved && request->cache[1].argument == 0.75 &&
         request->cache[1].value == 2);
  request->result = 42;
  return AX_OK;
}
static int32_t gamma_scalar(double a, double b, double* output) {
  assert(sequential_gamma && (sequential_step == 2 || sequential_step == 4));
  assert(sequential_leaf_owned == sequential_step && sequential_live_leaves == 1);
  assert(a == (sequential_step == 2 ? 1.25 : 0.75) && b == 0);
  ++sequential_entries;
  sequential_event(sequential_step == 2 ? 'l' : 'x');
  *output = -33;
  int32_t status = gamma_entry_status();
  if (status != AX_OK)
    return status;
  *output = sequential_step == 2 ? 0.75 : 2;
  return AX_OK;
}
static int32_t sequential_engine(const struct ax_api* original, const struct cas_host* host,
                                 struct cas_evaluation* evaluation) {
  assert(original == &api && host->bytes == sizeof(*host) && sequential_engine_owned);
  double value = -77;
  sequential_host = host;
  sequential_output = &value;
  int32_t result =
      host->math(host->context, sequential_operation, 2.5, sequential_gamma ? 0 : -3, &value);
  if (result != sequential->callback_status)
    fprintf(stderr, "nested=%u operation=%u fault=%u step=%u result=%d expected=%d trace=%s\n",
            sequential_nested, sequential_operation, sequential->fault, sequential->step, result,
            sequential->callback_status, sequential_trace);
  assert(result == sequential->callback_status);
  assert(value == (result == AX_OK ? 42 : -77));
  evaluation->status = result ? EIGEN_ERROR : EIGEN_OK;
  if (sequential->phase_status == AX_E_RESOURCE) {
    unsigned old_loads = loads, old_releases = releases, old_entries = sequential_entries;
    struct cas_eigensym_request matrix_request = {.version = CAS_EIGENSYM_VERSION,
                                                  .bytes = sizeof(matrix_request)};
    struct cas_nroots_request roots_request = {.version = CAS_NROOTS_VERSION,
                                               .bytes = sizeof(roots_request)};
    assert(host->math(host->context, sequential_operation, 2.5, sequential_gamma ? 0 : -3,
                      &value) == AX_E_RESOURCE);
    assert(host->math(host->context, 0, 1, 2, &value) == AX_E_RESOURCE);
    assert(host->eigensym(host->context, &matrix_request) == AX_E_RESOURCE);
    assert(host->nroots(host->context, &roots_request) == AX_E_RESOURCE);
    assert(host->rule(host->context, UINT32_MAX, NULL, 0) == AX_E_RESOURCE);
    assert(loads == old_loads && releases == old_releases && sequential_entries == old_entries);
  }
  sequential_output = NULL;
  sequential_host = NULL;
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
  sequential_unpublished();
  assert(sequential_step < sequential_last_step());
  ++sequential_step;
  int parent = sequential_gamma ? sequential_step % 2 == 1
                                : sequential_step == 1 || sequential_step == sequential_last_step();
  int scalar = sequential_nested && sequential_step == 3;
  const struct cas_asset* asset =
      parent ? &cas_math_assets[sequential_operation]
      : sequential_gamma
          ? &cas_bessel_assets[sequential_step == 2 ? CAS_BESSEL_LOG : CAS_BESSEL_EXP]
      : scalar ? &cas_bessel_assets[sequential_scalar()]
               : &cas_bessel_assets[sequential_dependency()];
  assert(!strcmp(path, asset->path) && identity == &asset->identity);
  sequential_event(parent             ? 'P'
                   : sequential_gamma ? (sequential_step == 2 ? 'L' : 'X')
                   : scalar           ? 'S'
                                      : 'B');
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
  out->entry = sequential_gamma ? (parent ? (uintptr_t)gamma_parent : (uintptr_t)gamma_scalar)
               : parent         ? (uintptr_t)sequential_parent
               : sequential_nested && !scalar ? (uintptr_t)sequential_middle
                                              : (uintptr_t)sequential_base;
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
    sequential_unpublished();
    unsigned index = sequential_leaf_owned - 1;
    assert(module->allocation == &sequential_tokens[index]);
    assert(++sequential_attempts[index] == 1);
    assert(sequential->fault != SEQUENTIAL_LOAD_OWNED || sequential->step != index + 1);
    ++sequential_releases;
    sequential_event('u');
    if ((sequential->fault == SEQUENTIAL_UNLOAD || sequential->fault == SEQUENTIAL_ENTRY_UNLOAD) &&
        sequential->step == index + 1)
      return AX_E_IO;
    sequential_leaf_owned = 0;
    --sequential_live_leaves;
  }
  *module = (struct ax_overlay){0};
  return AX_OK;
}
static void run_sequential_case(const struct sequential_case* test) {
  sequential = test;
  loads = releases = 0;
  sequential_engine_owned = sequential_leaf_owned = sequential_step = 0;
  sequential_live_leaves = sequential_peak_leaves = sequential_allocation_failed = 0;
  sequential_entries = sequential_releases = sequential_trace_bytes = 0;
  sequential_trace[0] = 0;
  for (unsigned j = 0; j < 5; ++j)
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
static void sequential_bessel(void) {
  assert(CAS_LEAF_ALLOCATION_FAILED == -100);
  for (sequential_nested = 0; sequential_nested < 2; ++sequential_nested)
    for (unsigned kind = 0; kind < 2; ++kind) {
      sequential_operation = kind ? CAS_MATH_YN : CAS_MATH_JN;
      const struct sequential_case* cases = sequential_nested ? two_level_cases : sequential_cases;
      size_t count = sequential_nested ? sizeof(two_level_cases) / sizeof(two_level_cases[0])
                                       : sizeof(sequential_cases) / sizeof(sequential_cases[0]);
      for (size_t i = 0; i < count; ++i)
        run_sequential_case(&cases[i]);
    }
  sequential = NULL;
}
static void sequential_gamma_cases(void) {
  sequential_nested = 0;
  sequential_gamma = 1;
  sequential_operation = CAS_MATH_TGAMMA;
  for (size_t i = 0; i < sizeof(gamma_cases) / sizeof(gamma_cases[0]); ++i)
    run_sequential_case(&gamma_cases[i]);
  sequential_gamma = 0;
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
  sequential_gamma_cases();
  return 0;
}
