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
ax_status ax_overlay_load(const struct ax_api* original, const char* path,
                          const struct ax_overlay_identity* identity, struct ax_overlay* out) {
  assert(original == &api && identity && !out->allocation);
  ++loads;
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
  *allocation_failed = result == AX_E_RESOURCE && fault == 5;
  return result;
}
ax_status ax_overlay_unload(const struct ax_api* original, struct ax_overlay* module) {
  assert(original == &api && module->allocation);
  module->entry = 0;
  ++releases;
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
  return 0;
}
