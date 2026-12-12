#include "threads.h"
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* Deterministic scheduler boundary: a returned callback is deliberately kept
 * inside the original return transition until finish_transition() is called. */
struct task {
  void (*entry)(void*);
  void* argument;
  unsigned state, suspending, run_count;
};
struct mutex {
  void* owner;
  unsigned count;
};
static struct task main_task, stranger;
static void* running = &main_task;
static void* executing;
static struct task* pending;
static unsigned live_allocations, created, deleted, mutexes;
static unsigned fail_allocate, fail_create, fail_resume, fail_delete;
static unsigned critical_depth, progress_on_sleep;
static void* allocate(ax_u32 bytes) {
  if (fail_allocate)
    return NULL;
  void* p = malloc(bytes);
  assert(p);
  ++live_allocations;
  return p;
}
static void release(void* p) {
  assert(live_allocations && !critical_depth);
  --live_allocations;
  free(p);
}
static void* current(void) {
  return running;
}
static ax_status priority(void* control, ax_u32* out) {
  assert(control == &main_task);
  *out = 20;
  return AX_OK;
}
static ax_status create(void* control, void (*entry)(void*), void* argument, void* stack,
                        ax_u32 bytes, ax_u32 level) {
  assert(!pending && level == 20 && bytes >= 4096 && !((uintptr_t)stack & 7));
  if (fail_create)
    return AX_E_IO;
  struct task* t = control;
  *t = (struct task){entry, argument, 3, 0, 0};
  ++created;
  pending = t;
  return AX_OK;
}
static ax_status resume(void* control) {
  assert(control == pending);
  if (fail_resume)
    return AX_E_IO;
  pending->state = 0;
  return AX_OK;
}
static ax_status abort_unstarted(void* control) {
  struct task* t = control;
  assert(t->state == 3 && !t->run_count);
  t->state = 2;
  return AX_OK;
}
static int retired(void* control) {
  const struct task* t = control;
  return (t->state == 1 || t->state == 2) && !t->suspending && control != running &&
         control != executing;
}
static ax_status destroy(void* control) {
  assert(retired(control));
  if (fail_delete)
    return AX_E_IO;
  assert(control == pending);
  pending = NULL;
  ++deleted;
  return AX_OK;
}
static void run_worker(void) {
  struct task* t = pending;
  assert(t && !t->run_count && t->state == 0 && running == &main_task);
  running = executing = t;
  ++t->run_count;
  t->entry(t->argument);
  t->state = 1;
  t->suspending = 1;
  running = &main_task;
}
static void finish_transition(void) {
  assert(pending && pending->state == 1);
  pending->suspending = 0;
  executing = NULL;
}
static ax_status sleep_ticks(ax_u32 ticks) {
  assert(ticks && ticks != UINT32_MAX);
  if (progress_on_sleep) {
    if (!pending->run_count)
      run_worker();
    else
      finish_transition();
  }
  return AX_OK;
}
static ax_u32 enter(void) {
  return critical_depth++;
}
static void leave(ax_u32 saved) {
  assert(critical_depth == saved + 1);
  critical_depth = saved;
}
static ax_status mutex_create(void* control) {
  *(struct mutex*)control = (struct mutex){0};
  ++mutexes;
  return AX_OK;
}
static ax_status mutex_destroy(void* control) {
  assert(!((struct mutex*)control)->count && mutexes);
  --mutexes;
  return AX_OK;
}
static ax_status mutex_lock(void* control, ax_u32 wait) {
  struct mutex* m = control;
  assert(wait != UINT32_MAX);
  if (m->count && m->owner != running)
    return AX_E_BUSY;
  m->owner = running;
  ++m->count;
  return AX_OK;
}
static ax_status mutex_unlock(void* control) {
  struct mutex* m = control;
  if (!m->count || m->owner != running)
    return AX_E_HANDLE;
  if (!--m->count)
    m->owner = NULL;
  return AX_OK;
}
static void* mutex_owner(void* control) {
  return ((struct mutex*)control)->owner;
}
static int mutex_idle(void* control) {
  return !((struct mutex*)control)->count;
}
const struct ax_thread_backend ax_stock_threads = {sizeof(struct task),
                                                   sizeof(struct mutex),
                                                   current,
                                                   priority,
                                                   create,
                                                   resume,
                                                   abort_unstarted,
                                                   retired,
                                                   destroy,
                                                   sleep_ticks,
                                                   enter,
                                                   leave,
                                                   mutex_create,
                                                   mutex_destroy,
                                                   mutex_lock,
                                                   mutex_unlock,
                                                   mutex_owner,
                                                   mutex_idle};
static const struct ax_resource_backend resources = {.allocate = allocate, .release = release};
static const struct ax_threads_api* const api = &ax_thread_services;
static const struct ax_threads_context_api* const extended = &ax_thread_context_services;
struct work {
  struct ax_service_scope* scope;
  void* owned;
  ax_i32 mutex;
  ax_u32 expected_stop;
  unsigned called;
};
static ax_i32 different_entry(void* argument) {
  (void)argument;
  return 0;
}
static ax_i32 compute(void* argument) {
  struct work* work = argument;
  struct ax_service_scope* s = work->scope;
  assert(!ax_resource_scope(s) && ax_resource_scope_any(s) == s);
  assert(!ax_app_mem_alloc(s, 8));
  assert(ax_resource_owned_memory(s, work->owned, 1) == AX_E_HANDLE);
  ax_i32 unchanged = 1234;
  assert(api->create(s, compute, work, 4096, &unchanged) == AX_E_HANDLE);
  assert(api->join(s, 1, 0, &unchanged) == AX_E_HANDLE && unchanged == 1234);
  void* local = &unchanged;
  assert(extended->current_argument(s, different_entry, &local) == AX_E_HANDLE &&
         local == &unchanged);
  assert(extended->current_argument(s, compute, &local) == AX_OK && local == argument);
  assert(extended->retire_workers(s, 0) == AX_E_HANDLE);
  ax_u32 stop = 9;
  assert(api->stop_requested(s, &stop) == AX_OK && stop == work->expected_stop);
  if (work->mutex) {
    assert(api->mutex_lock(s, work->mutex, 0) == AX_OK);
    assert(api->mutex_lock(s, work->mutex, 0) == AX_OK);
    /* The Runtime wrapper must release both levels before original return. */
  }
  ++work->called;
  return 42;
}
static void begin(struct ax_service_scope* scope) {
  ax_resource_scope_begin(scope, 7, &resources);
  struct ax_service query = {.size = sizeof(query)};
  assert(ax_threads_query(scope, &query) == AX_OK && query.table == api);
  assert(query.version == 1 && query.table_bytes == sizeof(*api));
  assert(query.flags == AX_SERVICE_EXPERIMENTAL && query.context == scope);
  assert(ax_threads_context_query(scope, &query) == AX_OK && query.table == extended);
  assert(query.version == 2 && query.table_bytes == sizeof(*extended));
  assert(extended->tasks.create == api->create && extended->tasks.join == api->join);
  void* local = scope;
  assert(extended->current_argument(scope, compute, &local) == AX_OK && !local);
}
static void check_exit_barrier(void) {
  struct ax_service_scope scope;
  begin(&scope);
  struct work work = {&scope, ax_app_mem_alloc(&scope, 32), 0, 1, 0};
  assert(work.owned && api->mutex_create(&scope, &work.mutex) == AX_OK);
  assert(api->mutex_lock(&scope, work.mutex, 0) == AX_OK);
  assert(api->mutex_lock(&scope, work.mutex, 0) == AX_OK);
  ax_i32 thread = 0, result = 99;
  assert(api->create(&scope, compute, &work, 4096, &thread) == AX_OK && thread > 0);
  assert(api->mutex_destroy(&scope, work.mutex) == AX_E_BUSY);
  assert(api->mutex_create(&scope, &result) == AX_E_BUSY && result == 99);
  assert(api->join(&scope, thread, 0, &result) == AX_E_BUSY && result == 99);
  unsigned live = live_allocations;
  assert(ax_services_end(&scope) == AX_E_BUSY && live_allocations == live);
  assert(ax_resource_owned_memory(&scope, work.owned, 32) == AX_OK);
  assert(api->create(&scope, compute, &work, 4096, &result) == AX_E_BUSY);
  run_worker();
  assert(work.called == 1);
  assert(ax_services_end(&scope) == AX_E_BUSY && live_allocations == live);
  pending->suspending = 0; /* Still held by the original execute pointer. */
  assert(ax_services_end(&scope) == AX_E_BUSY && live_allocations == live);
  finish_transition();
  fail_delete = 1;
  assert(ax_services_end(&scope) == AX_E_BUSY && live_allocations == live);
  fail_delete = 0;
  assert(ax_services_end(&scope) == AX_OK && !live_allocations && !mutexes);
  assert(created == deleted && !ax_resource_scope_any(&scope));
}
static void check_join_and_failures(void) {
  struct ax_service_scope scope, foreign;
  begin(&scope);
  begin(&foreign);
  struct work work = {&scope, ax_app_mem_alloc(&scope, 8), 0, 0, 0};
  ax_i32 thread = 1234, result = 99;
  assert(api->create(&scope, compute, &work, 4095, &thread) == AX_E_ARGUMENT);
  assert(api->create(&scope, compute, &work, UINT32_MAX - 7, &thread) == AX_E_RANGE);
  fail_allocate = 1;
  assert(api->create(&scope, compute, &work, 4096, &thread) == AX_E_RESOURCE);
  fail_allocate = 0;
  fail_create = 1;
  assert(api->create(&scope, compute, &work, 4096, &thread) == AX_E_IO);
  fail_create = 0;
  fail_resume = 1;
  assert(api->create(&scope, compute, &work, 4096, &thread) == AX_E_IO);
  fail_resume = 0;
  assert(thread == 1234 && live_allocations == 1 && !scope.threads);
  assert(api->create(&scope, compute, &work, 4096, &thread) == AX_OK);
  assert(api->join(&foreign, thread, 0, &result) == AX_E_HANDLE);
  running = &stranger;
  ax_u32 stop = 99;
  void* local = &stop;
  assert(extended->current_argument(&scope, compute, &local) == AX_E_HANDLE && local == &stop);
  assert(api->stop_requested(&scope, &stop) == AX_E_HANDLE && stop == 99);
  assert(!ax_app_mem_alloc(&scope, 4));
  running = &main_task;
  progress_on_sleep = 1;
  assert(api->join(&scope, thread, 1, &result) == AX_E_BUSY && result == 99);
  assert(api->join(&scope, thread, 1, &result) == AX_OK && result == 42);
  progress_on_sleep = 0;
  assert(api->join(&scope, thread, 0, &result) == AX_E_HANDLE);
  assert(ax_services_end(&scope) == AX_OK && ax_services_end(&foreign) == AX_OK);
  assert(!live_allocations && created == deleted && !critical_depth);
}
static void check_context_retirement(void) {
  struct ax_service_scope scope;
  begin(&scope);
  struct work work = {&scope, ax_app_mem_alloc(&scope, 16), 0, 1, 0};
  ax_i32 thread;
  assert(api->mutex_create(&scope, &work.mutex) == AX_OK);
  assert(api->mutex_lock(&scope, work.mutex, 0) == AX_OK);
  assert(api->mutex_lock(&scope, work.mutex, 0) == AX_OK);
  assert(extended->retire_workers(&scope, UINT32_MAX) == AX_E_ARGUMENT && !scope.threads_closing);
  assert(api->create(&scope, compute, &work, 4096, &thread) == AX_OK);
  unsigned before = live_allocations;
  assert(extended->retire_workers(&scope, 0) == AX_E_BUSY && live_allocations == before);
  assert(scope.threads_closing && mutexes == 1);
  progress_on_sleep = 1;
  assert(extended->retire_workers(&scope, 1) == AX_E_BUSY && work.called == 1);
  assert(live_allocations == before && pending && pending->suspending);
  assert(extended->retire_workers(&scope, 1) == AX_OK && !pending);
  progress_on_sleep = 0;
  assert(mutexes == 1 && live_allocations == before - 1);
  assert(ax_resource_owned_memory(&scope, work.owned, 16) == AX_OK);
  /* newlib finalizers can still use their original recursive mutex. */
  assert(api->mutex_lock(&scope, work.mutex, 0) == AX_OK);
  assert(api->mutex_unlock(&scope, work.mutex) == AX_OK);
  assert(api->mutex_destroy(&scope, work.mutex) == AX_OK);
  assert(extended->retire_workers(&scope, 0) == AX_OK);
  assert(ax_services_end(&scope) == AX_OK && !live_allocations && !mutexes);
}
int main(void) {
  check_exit_barrier();
  check_join_and_failures();
  check_context_retirement();
  puts("PASS: task return/scheduler barrier, scope retention, foreground guards, mutex recursion, "
       "timed join and failures");
  return 0;
}
