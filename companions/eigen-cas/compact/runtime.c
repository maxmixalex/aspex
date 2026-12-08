/* SPDX-License-Identifier: GPL-2.0-or-later
 * Private companion adapter. This is not the SDK's Standard C runtime.
 * The component owns no FILE objects, constructors or asynchronous callbacks.
 */
#include "aspex_sdk.h"
#include "runtime.h"
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <limits.h>
#include <unwind.h>
static const struct ax_api* current;
static int last_errno;
struct allocation {
  struct allocation *next, *previous;
  void* raw;
  size_t size;
};
static struct allocation* owned;
int cas_runtime_begin(const struct ax_api* api) {
  if (!api || api->magic != AX_API_MAGIC || api->major != 1 || api->minor < 4 ||
      api->size < AX_API_V1_4_BYTES || !api->context || !api->mem_alloc || !api->mem_free ||
      current)
    return AX_E_ABI;
  current = api;
  last_errno = 0;
  return AX_OK;
}
const struct ax_api* aspex_api(void) {
  return current;
}
int* __errno(void) {
  return &last_errno;
}
void* malloc(size_t bytes) {
  if (!bytes)
    bytes = 1;
  size_t extra = sizeof(struct allocation) + _Alignof(max_align_t) - 1;
  if (!current || bytes > UINT32_MAX - extra)
    return NULL;
  void* raw = current->mem_alloc(current->context, (ax_u32)(bytes + extra));
  if (!raw)
    return NULL;
  uintptr_t payload = ((uintptr_t)raw + extra) & ~(uintptr_t)(_Alignof(max_align_t) - 1);
  struct allocation* block = (struct allocation*)payload - 1;
  *block = (struct allocation){owned, NULL, raw, bytes};
  if (owned)
    owned->previous = block;
  owned = block;
  return (void*)payload;
}
void free(void* pointer) {
  if (!pointer || !current)
    return;
  struct allocation* block = (struct allocation*)pointer - 1;
  if (block->previous)
    block->previous->next = block->next;
  else
    owned = block->next;
  if (block->next)
    block->next->previous = block->previous;
  current->mem_free(current->context, block->raw);
}
unsigned cas_runtime_end(void) {
  unsigned retained = 0;
  while (owned) {
    ++retained;
    free(owned + 1);
  }
  current = NULL;
  return retained;
}
void* calloc(size_t n, size_t bytes) {
  if (bytes && n > SIZE_MAX / bytes)
    return NULL;
  void* result = malloc(n * bytes);
  if (result)
    memset(result, 0, n * bytes);
  return result;
}
void* realloc(void* pointer, size_t bytes) {
  if (!pointer)
    return malloc(bytes);
  if (!bytes) {
    free(pointer);
    return NULL;
  }
  size_t old = ((struct allocation*)pointer - 1)->size;
  void* result = malloc(bytes);
  if (result) {
    memcpy(result, pointer, old < bytes ? old : bytes);
    free(pointer);
  }
  return result;
}
_Unwind_Reason_Code __aeabi_unwind_cpp_pr0(_Unwind_State state, _Unwind_Control_Block* exception,
                                           struct _Unwind_Context* context) {
  (void)state;
  (void)exception;
  (void)context;
  return _URC_FAILURE;
}
#ifndef CAS_COMPONENT
extern int main(void);
ax_status axf_app_entry(const struct ax_api* api, const struct ax_call* call,
                        struct ax_result* result) {
  (void)call;
  if (!api || !result || api->magic != AX_API_MAGIC || api->major != 1 || api->minor < 4 ||
      api->size < AX_API_V1_4_BYTES || !api->context || !api->mem_alloc || !api->mem_free ||
      !api->file_open_named || !api->file_read || !api->file_write || !api->file_close || current)
    return AX_E_ABI;
  if (cas_runtime_begin(api) != AX_OK)
    return AX_E_ABI;
  int status = main();
  cas_runtime_end();
  result->kind = AX_RESULT_U32;
  result->value.number = (ax_u32)status;
  return AX_OK;
}
#endif
