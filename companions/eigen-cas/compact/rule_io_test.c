/* SPDX-License-Identifier: GPL-2.0-or-later
 * Real supervisor code with explicit synthetic file/module boundaries. */
#define CAS_CONTRACT
#include "supervisor.c"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>

static unsigned char data[CAS_RULE_BYTES];
static unsigned opened, closed, sought, sized, read_calls, position, live, mode, failure;
static unsigned module_loads, module_unloads, math_calls;

static ax_i32 test_open(void* context, const char* path, ax_u32 flags) {
  assert(context == data && !strcmp(path, CAS_RULE_PATH) && flags == AX_PATH_READ);
  ++opened;
  if (failure == 1)
    return AX_E_IO;
  assert(!live);
  live = 1;
  position = 0;
  return 7;
}
static ax_i32 test_size(void* context, ax_i32 file) {
  assert(context == data && file == 7 && live);
  ++sized;
  return CAS_RULE_BYTES - (failure == 2);
}
static ax_i32 test_seek(void* context, ax_i32 file, ax_i32 offset, ax_u32 origin) {
  assert(context == data && file == 7 && live && origin == AX_SEEK_SET && offset >= 0);
  assert((unsigned)offset <= sizeof(data));
  ++sought;
  if (failure == 3)
    return AX_E_IO;
  position = (unsigned)offset;
  return offset;
}
static ax_i32 test_read(void* context, ax_i32 file, void* output, ax_u32 count) {
  assert(context == data && file == 7 && live && output && count);
  ++read_calls;
  if (failure == 4)
    return 0;
  if (failure == 5)
    return AX_E_IO;
  if (failure == 6)
    return (ax_i32)count + 1;
  if (count > 7)
    count = 7;
  assert(count <= sizeof(data) - position);
  // The source remainder and caller-requested destination count are both checked.
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(output, data + position, count);
  if (failure == 7)
    ((unsigned char*)output)[0] ^= 1;
  position += count;
  return (ax_i32)count;
}
static ax_status test_close(void* context, ax_i32 file) {
  assert(context == data && file == 7 && live);
  live = 0;
  ++closed;
  return failure == 8 ? AX_E_IO : AX_OK;
}
static int32_t test_math(double a, double b, double* output) {
  assert(!live && a == 1 && b == 2);
  ++math_calls;
  *output = 3;
  return 0;
}
static int32_t test_engine(const struct ax_api* api, const struct cas_host* host,
                           struct cas_evaluation* evaluation) {
  (void)evaluation;
  assert(api->context == data && host->context != api && host->bytes == sizeof(*host));
  char buffer[256];
  unsigned index = failure == 3 ? 1 : 0;
  int32_t result = host->rule(host->context, index, buffer, sizeof(buffer));
  if (result < 0)
    return result;
  assert(result == 1 && !memcmp(buffer, data + cas_rules[index].offset, cas_rules[index].bytes));
  if (mode == 2)
    return AX_E_RESOURCE; /* Simulated interrupted evaluator; phase must close. */
  if (mode == 3)
    return host->rule(host->context, 1, buffer, 1); /* Bad copy capacity. */
  if (mode == 1) {
    double value = 0;
    result = host->math(host->context, 0, 1, 2, &value);
    if (result)
      return result;
    assert(value == 3 && !live);
  }
  result = host->rule(host->context, 1, buffer, sizeof(buffer));
  if (result < 0)
    return result;
  assert(result == 1 && !memcmp(buffer, data + cas_rules[1].offset, cas_rules[1].bytes));
  result = host->rule(host->context, 0, buffer, sizeof(buffer));
  if (result < 0)
    return result;
  assert(result == 1 && !memcmp(buffer, data, cas_rules[0].bytes));
  result = host->rule(host->context, UINT32_MAX, NULL, 0);
  if (result)
    return result;
  assert(!live);
  assert(host->rule(host->context, CAS_RULE_COUNT, NULL, 0) == 0);
  return AX_OK;
}
ax_status ax_overlay_load(const struct ax_api* api, const char* path,
                          const struct ax_overlay_identity* identity, struct ax_overlay* output) {
  assert(api->context == data && identity && !live);
  ++module_loads;
  output->entry =
      !strcmp(path, cas_engine_asset.path) ? (uintptr_t)test_engine : (uintptr_t)test_math;
  return AX_OK;
}
ax_status ax_overlay_unload(const struct ax_api* api, struct ax_overlay* module) {
  assert(api->context == data && !live);
  if (module->entry)
    ++module_unloads;
  *module = (struct ax_overlay){0};
  return AX_OK;
}
ax_status ax_overlay_load_detailed(const struct ax_api* api, const char* path,
                                   const struct ax_overlay_identity* identity,
                                   struct ax_overlay* module, ax_u32* allocation_failed) {
  assert(allocation_failed);
  *allocation_failed = 0;
  return ax_overlay_load(api, path, identity, module);
}
static const struct ax_path_api paths = {.size = sizeof(paths), .open = test_open};
static const struct ax_api api = {.context = data,
                                  .paths = &paths,
                                  .file_size = test_size,
                                  .file_read = test_read,
                                  .file_seek = test_seek,
                                  .file_close = test_close};
static void reset(void) {
  assert(!live);
  opened = closed = sought = sized = read_calls = position = 0;
  module_loads = module_unloads = math_calls = 0;
}
int main(int argc, char** argv) {
  assert(argc == 2);
  FILE* source = fopen(argv[1], "rb");
  assert(source && fread(data, 1, sizeof(data), source) == sizeof(data));
  assert(fgetc(source) == EOF && fclose(source) == 0);
  unsigned checks = 0;
  for (mode = 0; mode <= 3; ++mode) {
    reset();
    int32_t result = cas_evaluate_phase(&api, NULL);
    assert(result == (mode == 2 ? AX_E_RESOURCE : mode == 3 ? AX_E_RANGE : AX_OK));
    assert(!live && opened == closed && module_loads == module_unloads);
    if (mode == 0)
      assert(opened == 1 && sized == 1 && sought == 1 && read_calls > 3);
    if (mode == 1)
      assert(opened == 2 && sized == 2 && sought == 2 && math_calls == 1);
    ++checks;
  }
  mode = 0;
  for (failure = 1; failure <= 8; ++failure) {
    reset();
    assert(cas_evaluate_phase(&api, NULL) == AX_E_IO);
    assert(!live && opened == 1 && closed == (failure != 1));
    assert(module_loads == 1 && module_unloads == 1);
    ++checks;
  }
  /* Failed close must prevent numeric publication too, with no double close. */
  failure = 8;
  mode = 1;
  reset();
  assert(cas_evaluate_phase(&api, NULL) == AX_E_IO);
  assert(opened == 1 && closed == 1 && !live && !math_calls && module_loads == 1);
  ++checks;
  printf("rule stream ownership: %u checks passed\n", checks);
  return 0;
}
