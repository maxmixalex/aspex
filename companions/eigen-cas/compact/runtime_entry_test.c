/* SPDX-License-Identifier: GPL-2.0-or-later
 * Exercise the real private application entry and its borrowed exit value.
 * This public-API fixture does not model the original Home input provider. */
#include "aspex_sdk.h"
#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <limits.h>
#include <unwind.h>
#define malloc application_malloc
#define calloc application_calloc
#define realloc application_realloc
#define free application_free
#define main application_main
#include "runtime.c"
#undef main
#undef malloc
#undef calloc
#undef realloc
#undef free

static const char answer[] = "1/2";
static int main_result, send_result, token;
static unsigned allocations, releases;
static void* allocate(void* context, ax_u32 bytes) {
  assert(context == &token);
  ++allocations;
  return malloc(bytes);
}
static ax_status release(void* context, void* value) {
  assert(context == &token && value);
  ++releases;
  free(value);
  return AX_OK;
}
static ax_i32 open_file(void* context, const char* name, ax_u32 mode) {
  (void)context;
  (void)name;
  (void)mode;
  assert(0);
  return AX_E_IO;
}
static ax_i32 read_file(void* context, ax_i32 file, void* value, ax_u32 bytes) {
  (void)context;
  (void)file;
  (void)value;
  (void)bytes;
  assert(0);
  return AX_E_IO;
}
static ax_i32 write_file(void* context, ax_i32 file, const void* value, ax_u32 bytes) {
  return read_file(context, file, (void*)value, bytes);
}
static ax_status close_file(void* context, ax_i32 file) {
  return read_file(context, file, NULL, 0);
}
int application_main(void) {
  assert(aspex_api() && application_malloc(37));
  if (send_result)
    cas_runtime_result_home(answer);
  return main_result;
}
int main(void) {
  struct ax_api api = {.magic = AX_API_MAGIC,
                       .major = 1,
                       .minor = 4,
                       .size = sizeof(api),
                       .capabilities = AX_CAP_HOME_INPUT,
                       .context = &token,
                       .mem_alloc = allocate,
                       .mem_free = release,
                       .file_open_named = open_file,
                       .file_read = read_file,
                       .file_write = write_file,
                       .file_close = close_file};
  struct ax_result result = {0};
  send_result = 1;
  assert(axf_app_entry(&api, NULL, &result) == AX_OK);
  assert(!aspex_api() && allocations == 1 && releases == allocations);
  assert(result.kind == AX_RESULT_HOME_INPUT && result.value.input == answer &&
         !strcmp(result.value.input, "1/2")); /* Static storage survives allocator retirement. */
  main_result = 7;
  assert(axf_app_entry(&api, NULL, &result) == AX_OK);
  assert(result.kind == AX_RESULT_U32 && result.value.number == 7 && !aspex_api());
  main_result = 0;
  api.capabilities = 0;
  assert(axf_app_entry(&api, NULL, &result) == AX_OK);
  assert(result.kind == AX_RESULT_U32 && !result.value.number && !aspex_api());
  api.capabilities = AX_CAP_HOME_INPUT;
  send_result = 0;
  assert(axf_app_entry(&api, NULL, &result) == AX_OK);
  assert(result.kind == AX_RESULT_U32 && !result.value.number && !aspex_api());
  assert(allocations == 4 && releases == allocations);
  return 0;
}
