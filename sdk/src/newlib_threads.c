/* SPDX-License-Identifier: MIT. The original scheduler owns every task. */
#include "aspex_c_workers.h"
#include "aspex_threads.h"
#include "c_worker_arena.h"
#include "newlib_threads_internal.h"
#include <errno.h>
#include <reent.h>
#include <setjmp.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/lock.h>
#include <unistd.h>

#if !defined(__DYNAMIC_REENT__) || !defined(_RETARGETABLE_LOCKING) || defined(_REENT_THREAD_LOCAL)
#error Use the verified dynamic-newlib worker profile headers and flags
#endif
#ifdef __arm__
_Static_assert(sizeof(struct _reent) == 320, "reviewed newlib reentrancy layout");
#endif

enum { SLOT_EMPTY, SLOT_RUNNING, SLOT_RETURNED, SLOT_JOINED, SLOT_CREATE_FAILED };
struct worker {
  struct _reent state;
  struct ax_c_arena arena;
  jmp_buf failure;
  aspex_c_work function;
  void* argument;
  ax_i32 handle, value;
  ax_status status;
  ax_u32 phase, escape_ready;
  struct aspex_c_worker_result receipt;
};
#ifdef __arm__
_Static_assert(sizeof(jmp_buf) == 160, "pinned ARM newlib preserves the full jump-buffer ABI");
_Static_assert(sizeof(struct worker) == 568, "reviewed worker-context budget");
#endif
static const struct ax_api* owner_api;
static const struct ax_threads_context_api* threads;
static void* scope;
static void* allocation;
static struct worker* workers;
static struct ax_c_arena foreground_arena;
static ax_i32 libc_mutex;
static ax_u32 active, closing;
static ax_i32 run_worker(void*);

/* These are opaque identity objects. One pre-created recursive native mutex
 * serializes all global newlib locks and all arena metadata. Dynamic FILE
 * locks alias it too; no worker allocates a native mutex or lock object. */
struct __lock {
  ax_u32 unused;
};
struct __lock __lock___sfp_recursive_mutex, __lock___atexit_recursive_mutex;
struct __lock __lock___at_quick_exit_mutex, __lock___malloc_recursive_mutex;
struct __lock __lock___env_recursive_mutex, __lock___tz_mutex;
struct __lock __lock___dd_hash_mutex, __lock___arc4random_mutex;

static void invalid_context(void) __attribute__((noreturn));
static void invalid_context(void) {
  /* A foreign native task is not allowed to borrow foreground errno or jump
   * to its stack. This fail-closed state retains ownership for diagnosis. */
  for (;;) {
  }
}
static struct worker* current_worker(void) {
  if (!active)
    return NULL;
  void* argument = NULL;
  if (threads->current_argument(scope, run_worker, &argument))
    invalid_context();
  if (!argument)
    return NULL;
  uintptr_t first = (uintptr_t)workers, pointer = (uintptr_t)argument;
  if (pointer < first || pointer - first >= sizeof(*workers) * aspex_c_worker_config.workers ||
      (pointer - first) % sizeof(*workers))
    invalid_context();
  return argument;
}
struct _reent* __getreent(void) {
  struct worker* worker = current_worker();
  return worker ? &worker->state : _impure_ptr;
}
int ax_c_profile_foreground(void) {
  return !current_worker();
}
static void job_failure(struct worker* w, ax_status status) __attribute__((noreturn));
static void job_failure(struct worker* w, ax_status status) {
  if (!w || !w->escape_ready)
    invalid_context();
  w->status = status;
  longjmp(w->failure, 1);
}
void ax_c_profile_assert(const char* expression) {
  struct worker* w = current_worker();
  if (w)
    job_failure(w,
                w->state._errno == ENOMEM && expression && !strcmp(expression, "Balloc succeeded")
                    ? AX_E_RESOURCE
                    : AX_E_DIRTY);
  /* The foreground adapter owns its own escape boundary. */
  _exit(ENOMEM);
}
void __assert_func(const char* file, int line, const char* function, const char* expression) {
  (void)file;
  (void)line;
  (void)function;
  ax_c_profile_assert(expression);
}
int ax_c_profile_job_exit(int status) {
  struct worker* w = current_worker();
  if (w) {
    w->value = status;
    job_failure(w, AX_E_CANCELLED);
  }
  return 0;
}
static void lock(void) {
  if (!active)
    invalid_context();
  for (;;) {
    ax_status status = threads->tasks.mutex_lock(scope, libc_mutex, 0);
    if (!status)
      return;
    if (status != AX_E_BUSY || threads->tasks.sleep(scope, 1))
      invalid_context();
    struct worker* w = current_worker();
    ax_u32 stop = 0;
    if (w && !threads->tasks.stop_requested(scope, &stop) && stop)
      job_failure(w, AX_E_CANCELLED);
  }
}
static void unlock(void) {
  if (threads->tasks.mutex_unlock(scope, libc_mutex))
    invalid_context();
}
void __retarget_lock_init(_LOCK_T* p) {
  *p = &__lock___sfp_recursive_mutex;
}
void __retarget_lock_init_recursive(_LOCK_T* p) {
  __retarget_lock_init(p);
}
void __retarget_lock_close(_LOCK_T p) {
  (void)p;
}
void __retarget_lock_close_recursive(_LOCK_T p) {
  (void)p;
}
void __retarget_lock_acquire(_LOCK_T p) {
  (void)p;
  lock();
}
void __retarget_lock_acquire_recursive(_LOCK_T p) {
  (void)p;
  lock();
}
void __retarget_lock_release(_LOCK_T p) {
  (void)p;
  unlock();
}
void __retarget_lock_release_recursive(_LOCK_T p) {
  (void)p;
  unlock();
}
int __retarget_lock_try_acquire(_LOCK_T p) {
  (void)p;
  ax_status status = threads->tasks.mutex_lock(scope, libc_mutex, 0);
  if (status && status != AX_E_BUSY)
    invalid_context();
  return !status;
}
int __retarget_lock_try_acquire_recursive(_LOCK_T p) {
  return __retarget_lock_try_acquire(p);
}

static struct ax_c_arena* error_owner(int* error) {
  if (error == &_impure_ptr->_errno)
    return &foreground_arena;
  for (ax_u32 i = 0; i < aspex_c_worker_config.workers; ++i)
    if (error == &workers[i].state._errno)
      return &workers[i].arena;
  return NULL;
}
static struct ax_c_arena* pointer_owner(void* pointer) {
  if (ax_c_arena_contains(&foreground_arena, pointer))
    return &foreground_arena;
  for (ax_u32 i = 0; i < aspex_c_worker_config.workers; ++i)
    if (ax_c_arena_contains(&workers[i].arena, pointer))
      return &workers[i].arena;
  return NULL;
}
void* ax_c_profile_allocate(int* error, ax_u32 bytes) {
  struct ax_c_arena* arena = active ? error_owner(error) : NULL;
  if (!arena) {
    *error = ENOMEM;
    return NULL;
  }
  lock();
  void* p = ax_c_arena_allocate(arena, bytes);
  unlock();
  if (!p)
    *error = ENOMEM;
  return p;
}
void* ax_c_profile_resize(int* error, void* pointer, ax_u32 bytes) {
  struct ax_c_arena* arena = active ? pointer_owner(pointer) : NULL;
  if (!arena) {
    *error = EINVAL;
    return NULL;
  }
  lock();
  void* p = ax_c_arena_resize(arena, pointer, bytes);
  unlock();
  if (!p && bytes)
    *error = ENOMEM;
  return p;
}
void ax_c_profile_release(void* pointer) {
  if (!pointer)
    return;
  struct ax_c_arena* arena = active ? pointer_owner(pointer) : NULL;
  if (!arena)
    ax_c_profile_assert("free belongs to a live C arena");
  lock();
  ax_status status = ax_c_arena_release(arena, pointer);
  unlock();
  if (status)
    ax_c_profile_assert("free names a live allocation");
}

ax_status ax_c_profile_begin(const struct ax_api* api) {
  const struct aspex_c_worker_config* c = &aspex_c_worker_config;
  if (active || c->size != sizeof(*c) || !c->workers || c->workers > 8 ||
      c->foreground_bytes < 1024 || c->worker_bytes < 1024 ||
      ((c->foreground_bytes | c->worker_bytes) & 7u))
    return AX_E_ARGUMENT;
  struct ax_service service = {.size = sizeof(service)};
  ax_status status =
      aspex_query_service(api, AX_SERVICE_THREADS, AX_THREADS_CONTEXT_VERSION, &service);
  if (status)
    return status;
  const struct ax_threads_context_api* table = service.table;
  if (service.size < sizeof(service) || service.id != AX_SERVICE_THREADS || !service.context ||
      service.version != AX_THREADS_CONTEXT_VERSION || service.flags != AX_SERVICE_EXPERIMENTAL ||
      service.table_bytes < sizeof(*table) || !table || table->tasks.size < sizeof(*table) ||
      !table->current_argument || !table->retire_workers || !table->tasks.create ||
      !table->tasks.join || !table->tasks.sleep || !table->tasks.stop_requested ||
      !table->tasks.mutex_create || !table->tasks.mutex_destroy || !table->tasks.mutex_lock ||
      !table->tasks.mutex_unlock)
    return AX_E_ABI;
  ax_u32 contexts = (sizeof(struct worker) * c->workers + 7u) & ~7u;
  if (c->foreground_bytes > UINT32_MAX - contexts - 7u ||
      c->worker_bytes > (UINT32_MAX - contexts - 7u - c->foreground_bytes) / c->workers)
    return AX_E_RANGE;
  ax_u32 bytes = contexts + c->foreground_bytes + c->worker_bytes * c->workers + 7u;
  allocation = api->mem_alloc(api->context, bytes);
  if (!allocation)
    return AX_E_RESOURCE;
  owner_api = api;
  threads = table;
  scope = service.context;
  workers = (void*)((ax_u8*)allocation + ((0u - (uintptr_t)allocation) & 7u));
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(workers, 0, contexts);
  ax_u8* region = (ax_u8*)workers + contexts;
  (void)ax_c_arena_init(&foreground_arena, region, c->foreground_bytes);
  region += c->foreground_bytes;
  for (ax_u32 i = 0; i < c->workers; ++i) {
    _REENT_INIT_PTR(&workers[i].state);
    (void)ax_c_arena_init(&workers[i].arena, region, c->worker_bytes);
    region += c->worker_bytes;
  }
  status = table->tasks.mutex_create(scope, &libc_mutex);
  if (status) {
    (void)api->mem_free(api->context, allocation);
    allocation = NULL;
    return status;
  }
  closing = 0;
  active = 1;
  return AX_OK;
}
static ax_i32 run_worker(void* argument) {
  struct worker* w = argument;
  if (!setjmp(w->failure)) {
    w->escape_ready = 1;
    w->value = w->function(w->argument);
  }
  w->escape_ready = 0;
  w->phase = SLOT_RETURNED;
  /* The Runtime's existing wrapper releases any remaining native lock
   * recursion and waits for the original scheduler's actual retirement. */
  return w->status;
}
ax_status aspex_c_worker_start(ax_u32 slot, aspex_c_work function, void* argument,
                               ax_u32 stack_bytes, ax_i32* handle) {
  if (!active || !ax_c_profile_foreground())
    return AX_E_HANDLE;
  if (!function || !handle || slot >= aspex_c_worker_config.workers ||
      stack_bytes < AX_THREAD_MIN_STACK || (stack_bytes & 7u))
    return AX_E_ARGUMENT;
  struct worker* w = &workers[slot];
  lock();
  if (closing || (w->phase != SLOT_EMPTY && w->phase != SLOT_JOINED) || w->arena.blocks) {
    unlock();
    return AX_E_BUSY;
  }
  (void)ax_c_arena_init(&w->arena, w->arena.base, w->arena.bytes);
  _REENT_INIT_PTR(&w->state);
  w->function = function;
  w->argument = argument;
  w->status = AX_OK;
  w->value = 0;
  w->phase = SLOT_RUNNING;
  unlock();
  ax_i32 id;
  ax_status status = threads->tasks.create(scope, run_worker, w, stack_bytes, &id);
  if (status) {
    w->phase = SLOT_CREATE_FAILED;
    return status;
  }
  w->handle = id;
  *handle = id;
  return AX_OK;
}
static void reclaim(struct worker* w) {
  w->receipt = (struct aspex_c_worker_result){w->status,           w->value,      w->state._errno,
                                              w->arena.bytes,      w->arena.peak, w->arena.failures,
                                              w->arena.last_failed};
  if (w->status) {
    lock();
    (void)ax_c_arena_init(&w->arena, w->arena.base, w->arena.bytes);
    unlock();
  } else
    _reclaim_reent(&w->state);
  _REENT_INIT_PTR(&w->state);
  w->phase = SLOT_JOINED;
  w->handle = 0;
}
ax_status aspex_c_worker_join(ax_i32 handle, ax_u32 wait, struct aspex_c_worker_result* result) {
  if (!active || !ax_c_profile_foreground())
    return AX_E_HANDLE;
  if (!result || wait == UINT32_MAX)
    return AX_E_ARGUMENT;
  for (ax_u32 i = 0; i < aspex_c_worker_config.workers; ++i) {
    struct worker* w = &workers[i];
    if (handle <= 0 || w->handle != handle ||
        (w->phase != SLOT_RUNNING && w->phase != SLOT_RETURNED))
      continue;
    ax_i32 returned;
    ax_status status = threads->tasks.join(scope, handle, wait, &returned);
    if (status)
      return status;
    if (w->phase != SLOT_RETURNED || returned != w->status)
      w->status = AX_E_DIRTY;
    reclaim(w);
    *result = w->receipt;
    return AX_OK;
  }
  return AX_E_HANDLE;
}
ax_status aspex_c_worker_memory(ax_u32 slot, struct aspex_c_worker_memory* output) {
  if (!active || !ax_c_profile_foreground())
    return AX_E_HANDLE;
  if (!output || slot >= aspex_c_worker_config.workers)
    return AX_E_ARGUMENT;
  lock();
  const struct ax_c_arena* a = &workers[slot].arena;
  *output = (struct aspex_c_worker_memory){a->bytes, a->blocks, a->requested, a->charged, a->peak};
  unlock();
  return AX_OK;
}
int aspex_c_worker_stop_requested(void) {
  ax_u32 stop = 1;
  if (active)
    (void)threads->tasks.stop_requested(scope, &stop);
  return stop != 0;
}
ax_status ax_c_profile_retire(void) {
  if (!active || !ax_c_profile_foreground())
    return AX_E_HANDLE;
  closing = 1;
  ax_status status = threads->retire_workers(scope, 64);
  if (status)
    return status;
  for (ax_u32 i = 0; i < aspex_c_worker_config.workers; ++i) {
    struct worker* w = &workers[i];
    if (w->phase == SLOT_RUNNING || w->phase == SLOT_CREATE_FAILED)
      w->status = AX_E_CANCELLED;
    if (w->phase != SLOT_EMPTY && w->phase != SLOT_JOINED)
      reclaim(w);
  }
  return AX_OK;
}
ax_status ax_c_profile_end(void) {
  if (!active || !closing || !ax_c_profile_foreground())
    return AX_E_HANDLE;
  ax_status status = threads->tasks.mutex_destroy(scope, libc_mutex);
  if (status)
    return status;
  /* All task frames, finalizers and external C pointers are now retired. */
  status = owner_api->mem_free(owner_api->context, allocation);
  if (status)
    return status;
  allocation = NULL;
  workers = NULL;
  active = 0;
  return AX_OK;
}
