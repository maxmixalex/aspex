#include "threads.h"
#include <stddef.h>
#include <stdint.h>

#ifdef ASPEX_EXPERIMENTAL_THREADS
struct ax_scope_thread {
  struct ax_scope_thread* next;
  struct ax_service_scope* scope;
  void* allocation;
  void* control;
  ax_thread_entry entry;
  void* argument;
  ax_i32 token, result;
  ax_u32 returned, release_failed;
};
struct ax_scope_mutex {
  struct ax_scope_mutex* next;
  void* allocation;
  void* control;
  ax_i32 token;
};
static void zero(void* pointer, ax_u32 bytes) {
  for (ax_u32 i = 0; i < bytes; ++i)
    ((ax_u8*)pointer)[i] = 0;
}
static ax_u32 aligned(ax_u32 bytes) {
  return (bytes + 7u) & ~7u;
}
static ax_i32 token(struct ax_service_scope* s) {
  ax_u32* next = s->session_tokens ? s->session_tokens : &s->next_token;
  if (!*next || *next > 0x7fffffffu)
    return 0;
  return (ax_i32)(*next)++;
}
static struct ax_service_scope* foreground(void* context) {
  struct ax_service_scope* s = ax_resource_scope(context);
  return s && s->thread_backend && !s->child_scopes ? s : (void*)0;
}
static struct ax_service_scope* participant(void* context) {
  struct ax_service_scope* s = ax_resource_scope_any(context);
  if (!s || !s->thread_backend || s->child_scopes)
    return (void*)0;
  const struct ax_thread_backend* b = s->thread_backend;
  void* current = b->current();
  if (current == s->foreground_thread)
    return s;
  ax_u32 saved = b->enter();
  struct ax_scope_thread* at = s->threads;
  while (at && at->control != current)
    at = at->next;
  b->leave(saved);
  return at ? s : (void*)0;
}
ax_status ax_threads_enable(struct ax_service_scope* s, const struct ax_thread_backend* b) {
  if (!ax_resource_scope(s) || !b || !s->backend || !s->backend->allocate || !s->backend->release ||
      !b->control_bytes || b->control_bytes > 4096 || !b->mutex_bytes || b->mutex_bytes > 4096 ||
      !b->current || !b->priority || !b->create || !b->resume || !b->abort_unstarted ||
      !b->retired || !b->destroy || !b->sleep || !b->enter || !b->leave || !b->mutex_create ||
      !b->mutex_destroy || !b->mutex_lock || !b->mutex_unlock || !b->mutex_owner || !b->mutex_idle)
    return AX_E_ARGUMENT;
  if (s->thread_backend)
    return s->thread_backend == b ? AX_OK : AX_E_BUSY;
  ax_u32 priority;
  void* current = b->current();
  if (!current || b->priority(current, &priority) || priority >= 32)
    return AX_E_UNAVAILABLE;
  s->foreground_thread = current;
  s->thread_backend = b;
  return AX_OK;
}
/* The original task return wrapper may enter with SP == 4 (mod 8). Its
 * contract predates the AAPCS alignment needed by double/int64 varargs.
 * Preserve that original frame exactly and align only our C call boundary.
 * This is not a scheduler hook and does not change the original stack range. */
#if defined(__arm__)
#if defined(__GNUC__) && !defined(__clang__)
#define WORKER_BODY __attribute__((used, noipa, visibility("hidden")))
#else
#define WORKER_BODY __attribute__((used, noinline, visibility("hidden")))
#endif
WORKER_BODY void ax_thread_worker_body(void* context);
static __attribute__((naked, target("arm"))) void worker(void* context __attribute__((unused))) {
  __asm__ volatile("stmdb sp!, {r4, lr}\n"
                   "mov r4, sp\n"
                   "bic sp, sp, #7\n"
                   "bl ax_thread_worker_body\n"
                   "mov sp, r4\n"
                   "ldmia sp!, {r4, lr}\n"
                   "bx lr\n");
}
#else
#define WORKER_BODY static
#define ax_thread_worker_body worker
#endif
WORKER_BODY void ax_thread_worker_body(void* context) {
  struct ax_scope_thread* t = context;
  struct ax_service_scope* s = t->scope;
  const struct ax_thread_backend* b = s->thread_backend;
  ax_i32 result = t->entry(t->argument);
  /* The list is immutable until every worker has been joined. The original
   * old return wrapper does not release held mutexes itself. */
  for (struct ax_scope_mutex* m = s->mutexes; m; m = m->next)
    while (b->mutex_owner(m->control) == t->control)
      if (b->mutex_unlock(m->control)) {
        t->release_failed = 1;
        break;
      }
  ax_u32 saved = b->enter();
  t->result = result;
  t->returned = 1;
  b->leave(saved);
  /* Returning is only the first half of exit. The original scheduler must
   * retire its return frame before the foreground can delete this object. */
}
static ax_status create(void* context, ax_thread_entry entry, void* argument, ax_u32 stack_bytes,
                        ax_i32* output) {
  struct ax_service_scope* s = foreground(context);
  if (!s)
    return AX_E_HANDLE;
  if (!entry || !output || stack_bytes < AX_THREAD_MIN_STACK || (stack_bytes & 7u))
    return AX_E_ARGUMENT;
  if (s->threads_closing)
    return AX_E_BUSY;
  const struct ax_thread_backend* b = s->thread_backend;
  ax_u32 overhead = aligned(sizeof(struct ax_scope_thread)) + aligned(b->control_bytes) + 7u;
  if (stack_bytes > 0x7fffffffu - overhead)
    return AX_E_RANGE;
  ax_u32 priority;
  ax_status status = b->priority(s->foreground_thread, &priority);
  if (status || priority >= 32)
    return AX_E_UNAVAILABLE;
  ax_i32 id = token(s);
  if (!id)
    return AX_E_RESOURCE;
  void* allocation = s->backend->allocate(overhead + stack_bytes);
  if (!allocation)
    return AX_E_RESOURCE;
  struct ax_scope_thread* t = (void*)((ax_u8*)allocation + ((0u - (uintptr_t)allocation) & 7u));
  zero(t, aligned(sizeof(*t)) + aligned(b->control_bytes));
  t->scope = s;
  t->allocation = allocation;
  t->control = (ax_u8*)t + aligned(sizeof(*t));
  t->entry = entry;
  t->argument = argument;
  t->token = id;
  void* stack = (ax_u8*)t->control + aligned(b->control_bytes);
  status = b->create(t->control, worker, t, stack, stack_bytes, priority);
  if (status) {
    s->backend->release(allocation);
    return status;
  }
  ax_u32 saved = b->enter();
  t->next = s->threads;
  s->threads = t;
  b->leave(saved);
  status = b->resume(t->control);
  if (status) {
    /* A failed resume must still be retired through the original OS. Keep
     * an unobservable node pinned if native cleanup cannot prove retirement. */
    if (!b->abort_unstarted(t->control) && b->retired(t->control) && !b->destroy(t->control)) {
      saved = b->enter();
      s->threads = t->next;
      b->leave(saved);
      s->backend->release(allocation);
    }
    return status;
  }
  *output = id;
  return AX_OK;
}
static ax_status join(void* context, ax_i32 id, ax_u32 wait, ax_i32* output) {
  struct ax_service_scope* s = foreground(context);
  if (!s)
    return AX_E_HANDLE;
  if (!output || wait == 0xffffffffu)
    return AX_E_ARGUMENT;
  struct ax_scope_thread** link = &s->threads;
  while (*link && (*link)->token != id)
    link = &(*link)->next;
  if (!*link)
    return AX_E_HANDLE;
  struct ax_scope_thread* t = *link;
  const struct ax_thread_backend* b = s->thread_backend;
  while (!b->retired(t->control)) {
    if (!wait--)
      return AX_E_BUSY;
    ax_status status = b->sleep(1);
    if (status)
      return status;
  }
  if (t->release_failed)
    return AX_E_BUSY;
  ax_status status = b->destroy(t->control);
  if (status)
    return status;
  ax_i32 result = t->returned ? t->result : AX_E_CANCELLED;
  ax_u32 saved = b->enter();
  *link = t->next;
  b->leave(saved);
  s->backend->release(t->allocation);
  *output = result;
  return AX_OK;
}
static ax_status sleep_ticks(void* context, ax_u32 ticks) {
  struct ax_service_scope* s = participant(context);
  if (!s)
    return AX_E_HANDLE;
  if (!ticks || ticks == 0xffffffffu)
    return AX_E_ARGUMENT;
  return s->thread_backend->sleep(ticks);
}
static ax_status stop_requested(void* context, ax_u32* output) {
  struct ax_service_scope* s = participant(context);
  if (!s)
    return AX_E_HANDLE;
  if (!output)
    return AX_E_ARGUMENT;
  ax_u32 saved = s->thread_backend->enter();
  *output = s->threads_closing;
  s->thread_backend->leave(saved);
  return AX_OK;
}
static struct ax_scope_mutex* mutex(struct ax_service_scope* s, ax_i32 id) {
  struct ax_scope_mutex* at = s->mutexes;
  while (at && at->token != id)
    at = at->next;
  return at;
}
static ax_status mutex_create(void* context, ax_i32* output) {
  struct ax_service_scope* s = foreground(context);
  if (!s)
    return AX_E_HANDLE;
  if (!output)
    return AX_E_ARGUMENT;
  if (s->threads || s->threads_closing)
    return AX_E_BUSY;
  ax_i32 id = token(s);
  if (!id)
    return AX_E_RESOURCE;
  const struct ax_thread_backend* b = s->thread_backend;
  ax_u32 bytes = aligned(sizeof(struct ax_scope_mutex)) + b->mutex_bytes;
  void* allocation = s->backend->allocate(bytes + 7u);
  if (!allocation)
    return AX_E_RESOURCE;
  struct ax_scope_mutex* m = (void*)((ax_u8*)allocation + ((0u - (uintptr_t)allocation) & 7u));
  zero(m, bytes);
  m->control = (ax_u8*)m + aligned(sizeof(*m));
  ax_status status = b->mutex_create(m->control);
  if (status) {
    s->backend->release(allocation);
    return status;
  }
  m->allocation = allocation;
  m->token = id;
  m->next = s->mutexes;
  s->mutexes = m;
  *output = id;
  return AX_OK;
}
static ax_status mutex_destroy(void* context, ax_i32 id) {
  struct ax_service_scope* s = foreground(context);
  if (!s)
    return AX_E_HANDLE;
  if (s->threads)
    return AX_E_BUSY;
  struct ax_scope_mutex** link = &s->mutexes;
  while (*link && (*link)->token != id)
    link = &(*link)->next;
  if (!*link)
    return AX_E_HANDLE;
  struct ax_scope_mutex* m = *link;
  const struct ax_thread_backend* b = s->thread_backend;
  if (!b->mutex_idle(m->control))
    return AX_E_BUSY;
  ax_status status = b->mutex_destroy(m->control);
  if (status)
    return status;
  *link = m->next;
  s->backend->release(m->allocation);
  return AX_OK;
}
static ax_status mutex_lock(void* context, ax_i32 id, ax_u32 wait) {
  struct ax_service_scope* s = participant(context);
  if (!s)
    return AX_E_HANDLE;
  if (wait == 0xffffffffu)
    return AX_E_ARGUMENT;
  struct ax_scope_mutex* m = mutex(s, id);
  return m ? s->thread_backend->mutex_lock(m->control, wait) : AX_E_HANDLE;
}
static ax_status mutex_unlock(void* context, ax_i32 id) {
  struct ax_service_scope* s = participant(context);
  if (!s)
    return AX_E_HANDLE;
  struct ax_scope_mutex* m = mutex(s, id);
  return m ? s->thread_backend->mutex_unlock(m->control) : AX_E_HANDLE;
}
static ax_status current_argument(void* context, ax_thread_entry expected, void** output) {
  struct ax_service_scope* s = ax_resource_scope_any(context);
  if (!s || !s->thread_backend || s->child_scopes)
    return AX_E_HANDLE;
  if (!expected || !output)
    return AX_E_ARGUMENT;
  const struct ax_thread_backend* b = s->thread_backend;
  ax_u32 saved = b->enter();
  void* current = b->current();
  ax_status status = AX_OK;
  if (current == s->foreground_thread)
    *output = 0;
  else {
    struct ax_scope_thread* at = s->threads;
    while (at && at->control != current)
      at = at->next;
    if (!at || at->entry != expected)
      status = AX_E_HANDLE;
    else
      *output = at->argument;
  }
  b->leave(saved);
  return status;
}
static ax_status retire_workers(void* context, ax_u32 wait) {
  struct ax_service_scope* s = foreground(context);
  if (!s)
    return AX_E_HANDLE;
  if (wait == 0xffffffffu)
    return AX_E_ARGUMENT;
  const struct ax_thread_backend* b = s->thread_backend;
  ax_u32 saved = b->enter();
  s->threads_closing = 1;
  b->leave(saved);
  /* A returning foreground caller may still own a mutex on which a worker
   * is waiting. Release its recursion before waiting for worker retirement. */
  for (struct ax_scope_mutex* m = s->mutexes; m; m = m->next)
    while (b->mutex_owner(m->control) == s->foreground_thread)
      if (b->mutex_unlock(m->control))
        return AX_E_BUSY;
  while (s->threads) {
    ax_i32 result;
    ax_status status = join(s, s->threads->token, 0, &result);
    if (status == AX_E_BUSY && wait) {
      --wait;
      status = b->sleep(1);
    }
    if (status)
      return status;
  }
  return AX_OK;
}
ax_status ax_threads_end(struct ax_service_scope* s) {
  if (!s->thread_backend)
    return AX_OK;
  if (retire_workers(s, 0))
    return AX_E_BUSY;
  const struct ax_thread_backend* b = s->thread_backend;
  while (s->mutexes) {
    void* control = s->mutexes->control;
    while (b->mutex_owner(control) == s->foreground_thread)
      if (b->mutex_unlock(control))
        return AX_E_BUSY;
    if (mutex_destroy(s, s->mutexes->token))
      return AX_E_BUSY;
  }
  return AX_OK;
}
const struct ax_threads_api ax_thread_services = {sizeof(ax_thread_services),
                                                  create,
                                                  join,
                                                  sleep_ticks,
                                                  stop_requested,
                                                  mutex_create,
                                                  mutex_destroy,
                                                  mutex_lock,
                                                  mutex_unlock};
const struct ax_threads_context_api ax_thread_context_services = {
    {sizeof(struct ax_threads_context_api), create, join, sleep_ticks, stop_requested, mutex_create,
     mutex_destroy, mutex_lock, mutex_unlock},
    current_argument,
    retire_workers};
ax_status ax_threads_query(void* context, struct ax_service* result) {
  struct ax_service_scope* s = ax_resource_scope(context);
  if (!s)
    return AX_E_HANDLE;
  if (!result || result->size < sizeof(*result))
    return AX_E_ARGUMENT;
  if (s->child_scopes || s->threads_closing)
    return AX_E_BUSY;
  ax_status status = ax_threads_enable(s, &ax_stock_threads);
  if (status)
    return status;
  *result = (struct ax_service){sizeof(*result),
                                AX_SERVICE_THREADS,
                                AX_THREADS_VERSION,
                                AX_SERVICE_EXPERIMENTAL,
                                sizeof(ax_thread_services),
                                &ax_thread_services,
                                s};
  return AX_OK;
}
ax_status ax_threads_context_query(void* context, struct ax_service* result) {
  ax_status status = ax_threads_query(context, result);
  if (!status) {
    result->version = AX_THREADS_CONTEXT_VERSION;
    result->table_bytes = sizeof(ax_thread_context_services);
    result->table = &ax_thread_context_services;
  }
  return status;
}
#endif
