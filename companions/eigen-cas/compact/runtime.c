/* SPDX-License-Identifier: GPL-2.0-or-later
 * Private companion adapter. This is not the SDK's Standard C runtime.
 * The component owns no FILE objects, constructors or asynchronous callbacks.
 */
#include "aspex_sdk.h"
#include "runtime.h"
#include "aspex_threads.h"
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <limits.h>
#include <unwind.h>
static const struct ax_api* current;
static int last_errno;
#ifdef CAS_COMPONENT
/* Engine allocations are short lived and mostly tens of bytes. Forwarding
 * each one to the original allocator multiplies its headers and bucket waste.
 * These private arenas have no fixed reservation or replacement heap quota:
 * eigen_malloc still charges its real 32 KiB budget, and every arena belongs
 * to the application's public allocator until its last object is released.
 * The 4000-byte request plus the 16-byte scope owner and 24-byte original
 * small-pool header stays below one 4096-byte page. Two half-page requests
 * can land in separate original pools after the editing/persistence phases.
 * This remains a request size, never a claim about available physical pages. */
#define ARENA_REQUEST_BYTES 4000u
#define MALLOC_ALIGNMENT _Alignof(max_align_t)
struct arena {
  struct arena* next;
  void* raw;
  size_t bytes;
  unsigned allocations;
};
struct arena_block {
  size_t span, requested;
};
static struct arena* arenas;
static ax_status (*retry_sleep)(void*, ax_u32);
static void* retry_context;
static unsigned retry_ticks;
int cas_runtime_pressure_tick(void) {
  if (!retry_ticks || !retry_sleep)
    return 0;
  --retry_ticks;
  if (retry_sleep(retry_context, 1) == AX_OK)
    return 1;
  retry_ticks = 0;
  return 0;
}
int cas_runtime_begin_engine(const struct ax_api* api) {
  int status = cas_runtime_begin(api);
  if (status != AX_OK)
    return status;
  struct ax_service service = {.size = sizeof(service)};
  status = aspex_query_service(api, AX_SERVICE_THREADS, AX_THREADS_VERSION, &service);
  if (status == AX_E_UNAVAILABLE)
    return AX_OK;
  if (status == AX_OK) {
    if (service.size < sizeof(service) || service.id != AX_SERVICE_THREADS ||
        service.version != AX_THREADS_VERSION || service.flags != AX_SERVICE_EXPERIMENTAL ||
        !service.table || !service.context || service.table_bytes < sizeof(struct ax_threads_api))
      status = AX_E_ABI;
    else {
      const struct ax_threads_api* threads = service.table;
      if (threads->size < sizeof(*threads) || !threads->sleep)
        status = AX_E_ABI;
      else {
        retry_sleep = threads->sleep;
        retry_context = service.context;
        retry_ticks = 32;
      }
    }
  }
  if (status != AX_OK)
    current = NULL;
  return status;
}
static size_t aligned(size_t bytes) {
  return (bytes + MALLOC_ALIGNMENT - 1) & ~(size_t)(MALLOC_ALIGNMENT - 1);
}
static struct arena_block* first_block(struct arena* arena) {
  return (struct arena_block*)((unsigned char*)arena + aligned(sizeof(*arena)));
}
static struct arena_block* following(struct arena* arena, struct arena_block* block) {
  unsigned char* next = (unsigned char*)block + block->span;
  unsigned char* end = (unsigned char*)first_block(arena) + arena->bytes;
  return next < end ? (struct arena_block*)next : NULL;
}
static void merge_free(struct arena* arena, struct arena_block* block) {
  struct arena_block* next;
  while ((next = following(arena, block)) && !next->requested)
    block->span += next->span;
}
static void split_block(struct arena* arena, struct arena_block* block, size_t span) {
  size_t rest = block->span - span;
  if (rest >= aligned(sizeof(*block)) + MALLOC_ALIGNMENT) {
    struct arena_block* tail = (struct arena_block*)((unsigned char*)block + span);
    *tail = (struct arena_block){rest, 0};
    block->span = span;
    merge_free(arena, tail);
  }
}
struct location {
  struct arena** owner;
  struct arena_block *block, *previous;
};
static int locate(void* pointer, struct location* location) {
  for (struct arena** owner = &arenas; *owner; owner = &(*owner)->next) {
    struct arena_block* previous = NULL;
    for (struct arena_block* block = first_block(*owner); block;
         previous = block, block = following(*owner, block))
      if (block->requested && (unsigned char*)block + aligned(sizeof(*block)) == pointer) {
        *location = (struct location){owner, block, previous};
        return 1;
      }
  }
  return 0;
}
void* malloc(size_t bytes) {
  if (!bytes)
    bytes = 1;
  size_t header = aligned(sizeof(struct arena_block));
  size_t overhead = aligned(sizeof(struct arena)) + header + 2 * (MALLOC_ALIGNMENT - 1);
  if (!current || bytes > UINT32_MAX - overhead)
    return NULL;
  size_t span = header + aligned(bytes);
  struct arena* arena = arenas;
  struct arena_block* block = NULL;
  for (; arena; arena = arena->next) {
    for (block = first_block(arena); block; block = following(arena, block))
      if (!block->requested && block->span >= span)
        break;
    if (block)
      break;
  }
  if (!block) {
    size_t request = aligned(sizeof(*arena)) + span + MALLOC_ALIGNMENT - 1;
    if (request < ARENA_REQUEST_BYTES)
      request = ARENA_REQUEST_BYTES;
    void* raw = current->mem_alloc(current->context, (ax_u32)request);
    /* The public allocator has returned; no new arena has been published and
     * no allocator mutex or filesystem API call remains active. Retry only
     * this allocation, giving original deferred cleanup a bounded chance to
     * run. The tick budget is shared by the complete engine invocation. */
    while (!raw && cas_runtime_pressure_tick()) {
      raw = current->mem_alloc(current->context, (ax_u32)request);
    }
    if (!raw)
      return NULL;
    size_t padding = (0u - (uintptr_t)raw) & (MALLOC_ALIGNMENT - 1);
    arena = (struct arena*)((unsigned char*)raw + padding);
    size_t prefix = (size_t)((unsigned char*)arena - (unsigned char*)raw);
    size_t usable = (request - prefix - aligned(sizeof(*arena))) & ~(size_t)(MALLOC_ALIGNMENT - 1);
    *arena = (struct arena){arenas, raw, usable, 0};
    arenas = arena;
    block = first_block(arena);
    *block = (struct arena_block){usable, 0};
  }
  split_block(arena, block, span);
  block->requested = bytes;
  ++arena->allocations;
  return (unsigned char*)block + header;
}
void free(void* pointer) {
  struct location found;
  if (!pointer || !current || !locate(pointer, &found))
    return;
  struct arena* arena = *found.owner;
  found.block->requested = 0;
  --arena->allocations;
  merge_free(arena, found.block);
  if (found.previous && !found.previous->requested)
    merge_free(arena, found.previous);
  if (!arena->allocations) {
    struct arena* next = arena->next;
    if (current->mem_free(current->context, arena->raw) == AX_OK)
      *found.owner = next;
  }
}
void* realloc(void* pointer, size_t bytes) {
  if (!pointer)
    return malloc(bytes);
  if (!bytes) {
    free(pointer);
    return NULL;
  }
  struct location found;
  if (!current || !locate(pointer, &found) ||
      bytes > UINT32_MAX - aligned(sizeof(struct arena_block)) - MALLOC_ALIGNMENT)
    return NULL;
  struct arena* arena = *found.owner;
  size_t span = aligned(sizeof(struct arena_block)) + aligned(bytes);
  size_t old = found.block->requested;
  struct arena_block* next = following(arena, found.block);
  if (span <= found.block->span ||
      (next && !next->requested && span <= found.block->span + next->span)) {
    if (span > found.block->span)
      found.block->span += next->span;
    split_block(arena, found.block, span);
    found.block->requested = bytes;
    return pointer;
  }
  void* result = malloc(bytes);
  if (result) {
    /* Both extents come from the checked arena metadata and successful new block. */
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    memcpy(result, pointer, old < bytes ? old : bytes);
    free(pointer);
  }
  return result;
}
unsigned cas_runtime_end(void) {
  retry_sleep = NULL;
  retry_context = NULL;
  retry_ticks = 0;
  unsigned retained = 0;
  for (struct arena** owner = &arenas; *owner;) {
    struct arena* arena = *owner;
    struct arena* next = arena->next;
    retained += arena->allocations;
    if (current->mem_free(current->context, arena->raw) == AX_OK)
      *owner = next;
    else {
      ++retained;
      owner = &arena->next;
    }
  }
  /* A failed release remains owned and may be retried before unloading. */
  if (!arenas)
    current = NULL;
  return retained;
}
#else
static const char* home_result;
void cas_runtime_result_home(const char* text) {
  home_result = text;
}
struct allocation {
  struct allocation *next, *previous;
  void* raw;
  size_t size;
};
static struct allocation* owned;
#endif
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
#ifndef CAS_COMPONENT
void* malloc(size_t bytes) {
  if (!bytes)
    bytes = 1;
  size_t extra = sizeof(struct allocation) + _Alignof(max_align_t) - 1;
  if (!current || bytes > UINT32_MAX - extra)
    return NULL;
  void* raw = current->mem_alloc(current->context, (ax_u32)(bytes + extra));
  if (!raw)
    return NULL;
  unsigned char* payload =
      (unsigned char*)raw + extra - (((uintptr_t)raw + extra) & (_Alignof(max_align_t) - 1));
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
    /* This local free updates owned; the analyzer's libc free model does not. */
    // NOLINTNEXTLINE(clang-analyzer-unix.Malloc)
    free(owned + 1);
  }
  current = NULL;
  return retained;
}
#endif
void* calloc(size_t n, size_t bytes) {
  if (bytes && n > SIZE_MAX / bytes)
    return NULL;
  /* Both private malloc variants deliberately provide one byte for a zero request. */
  // NOLINTNEXTLINE(clang-analyzer-optin.portability.UnixAPI)
  void* result = malloc(n * bytes);
  if (result)
    /* The product was checked above and is the exact successful allocation. */
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    memset(result, 0, n * bytes);
  return result;
}
#ifndef CAS_COMPONENT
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
    /* The smaller of the recorded old extent and newly allocated extent. */
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    memcpy(result, pointer, old < bytes ? old : bytes);
    free(pointer);
  }
  return result;
}
#endif
#if defined(__arm__)
_Unwind_Reason_Code __aeabi_unwind_cpp_pr0(_Unwind_State state, _Unwind_Control_Block* exception,
                                           struct _Unwind_Context* context) {
  (void)state;
  (void)exception;
  (void)context;
  return _URC_FAILURE;
}
#endif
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
  home_result = NULL;
  int status = main();
  cas_runtime_end();
  if (!status && home_result && (api->capabilities & AX_CAP_HOME_INPUT)) {
    result->kind = AX_RESULT_HOME_INPUT;
    result->value.input = home_result;
  } else {
    result->kind = AX_RESULT_U32;
    result->value.number = (ax_u32)status;
  }
  home_result = NULL;
  return AX_OK;
}
#endif
