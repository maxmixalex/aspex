/* SPDX-License-Identifier: MIT. Public ARM allocation/exit fixture only.
 * No original code or scheduler runs. Native control extents use the already
 * documented ID6 sizes; callbacks run synchronously only after cancel/stop. */
#include "threads.h"
#include <stddef.h>
#include <stdint.h>
#ifdef AX_SYNC_BASELINE
#define main example_entry
#include "../examples/thread-progress/main.c"
#else
#define main example_entry
#include "../examples/sync-progress/main.c"
#endif
#undef main

struct ownership_counts {
  ax_u32 status, cleanup, attempts, allocated, released, peak, live;
  ax_u32 peak_tasks, peak_mutexes, work_bytes, task_bytes, mutex_bytes;
  ax_u32 retained_blocks, retained_threads, restored, error;
};
struct ownership_counts ax_sync_counts;
struct fixture_task {
  void (*entry)(void*);
  void* argument;
  ax_u32 state;
};
struct fixture_mutex {
  void* owner;
  ax_u32 count;
};
static union {
  uint64_t alignment;
  ax_u8 bytes[32768];
} pool;
static ax_u32 cursor, fail_at, task_count, mutex_count, critical, hold_return, key_calls, painted;
static struct fixture_task foreground_task;
static void* running;
static struct fixture_task* pending[3];
static struct ax_service_scope scope;
static struct ax_api api;
static ax_u32 surface_cookie;
static void failed(ax_u32 line) {
  ax_sync_counts.error = line;
  __builtin_trap();
}
#define CHECK(condition)                                                                           \
  do {                                                                                             \
    if (!(condition))                                                                              \
      failed(__LINE__);                                                                            \
  } while (0)
struct allocation_header {
  ax_u32 bytes, live;
};
static void* raw_allocate(ax_u32 bytes) {
  CHECK(!critical);
  if (++ax_sync_counts.attempts == fail_at)
    return 0;
  ax_u32 occupied = (bytes + sizeof(struct allocation_header) + 4u + 7u) & ~7u;
  CHECK(occupied <= sizeof(pool.bytes) - cursor);
  struct allocation_header* header = (void*)(pool.bytes + cursor);
  header->bytes = bytes;
  header->live = 1;
  ax_u8* data = (void*)(header + 1);
  for (ax_u32 i = 0; i < 4; ++i)
    data[bytes + i] = 0xa5;
  cursor += occupied;
  ++ax_sync_counts.allocated;
  ax_sync_counts.live += bytes;
  if (ax_sync_counts.live > ax_sync_counts.peak)
    ax_sync_counts.peak = ax_sync_counts.live;
  if (bytes >= 4096)
    ax_sync_counts.task_bytes = bytes;
  else if (ax_sync_counts.attempts > 1)
    ax_sync_counts.mutex_bytes = bytes;
  return data;
}
static void raw_release(void* data) {
  CHECK(!critical && data);
  struct allocation_header* header = (struct allocation_header*)data - 1;
  CHECK(header->live && header->bytes <= ax_sync_counts.live);
  for (ax_u32 i = 0; i < 4; ++i)
    CHECK(((ax_u8*)data)[header->bytes + i] == 0xa5);
  if (header->bytes == sizeof(struct ax_scope_block) + sizeof(struct calculation))
    CHECK(!task_count && !mutex_count);
  header->live = 0;
  ax_sync_counts.live -= header->bytes;
  ++ax_sync_counts.released;
}
static void* current(void) {
  return running;
}
static ax_status priority(void* object, ax_u32* out) {
  CHECK(object == &foreground_task);
  *out = 20;
  return AX_OK;
}
static ax_status native_create(void* object, void (*entry)(void*), void* argument, void* stack,
                               ax_u32 bytes, ax_u32 level) {
  CHECK(task_count < 3 && bytes == 4096 && level == 20 && !((uintptr_t)stack & 7));
  struct fixture_task* task = object;
  *task = (struct fixture_task){entry, argument, 3};
  for (ax_u32 i = 0; i < 3; ++i)
    if (!pending[i]) {
      pending[i] = task;
      break;
    }
  ++task_count;
  if (task_count > ax_sync_counts.peak_tasks)
    ax_sync_counts.peak_tasks = task_count;
  return AX_OK;
}
static ax_status resume(void* object) {
  ((struct fixture_task*)object)->state = 0;
  return AX_OK;
}
static ax_status abort_unstarted(void* object) {
  ((struct fixture_task*)object)->state = 2;
  return AX_OK;
}
static int retired(void* object) {
  return ((struct fixture_task*)object)->state == 2 && running != object;
}
static ax_status native_destroy(void* object) {
  CHECK(retired(object) && task_count);
  for (ax_u32 i = 0; i < 3; ++i)
    if (pending[i] == object)
      pending[i] = 0;
  --task_count;
  return AX_OK;
}
static void run_cancelled(void) {
  CHECK(running == &foreground_task);
  for (ax_u32 i = 0; i < 3; ++i) {
    struct fixture_task* task = pending[i];
    if (!task || task->state != 0)
      continue;
    running = task;
    task->entry(task->argument);
    task->state = 2;
    running = &foreground_task;
  }
}
static ax_status native_sleep(ax_u32 ticks) {
  CHECK(ticks == 1 && running == &foreground_task);
  if (!hold_return)
    run_cancelled();
  return AX_OK;
}
static ax_u32 enter(void) {
  return critical++;
}
static void leave(ax_u32 saved) {
  CHECK(critical == saved + 1);
  critical = saved;
}
static ax_status native_mutex_create(void* object) {
  *(struct fixture_mutex*)object = (struct fixture_mutex){0};
  ++mutex_count;
  if (mutex_count > ax_sync_counts.peak_mutexes)
    ax_sync_counts.peak_mutexes = mutex_count;
  return AX_OK;
}
static ax_status native_mutex_destroy(void* object) {
  CHECK(!((struct fixture_mutex*)object)->count && mutex_count && !task_count);
  --mutex_count;
  return AX_OK;
}
static ax_status native_lock(void* object, ax_u32 ticks) {
  struct fixture_mutex* mutex = object;
  CHECK(ticks < UINT32_MAX);
  if (mutex->count && mutex->owner != running)
    return AX_E_BUSY;
  mutex->owner = running;
  ++mutex->count;
  return AX_OK;
}
static ax_status native_unlock(void* object) {
  struct fixture_mutex* mutex = object;
  CHECK(mutex->count && mutex->owner == running);
  if (!--mutex->count)
    mutex->owner = 0;
  return AX_OK;
}
static void* owner(void* object) {
  return ((struct fixture_mutex*)object)->owner;
}
static int idle(void* object) {
  return !((struct fixture_mutex*)object)->count;
}
const struct ax_thread_backend ax_stock_threads = {156,
                                                   44,
                                                   current,
                                                   priority,
                                                   native_create,
                                                   resume,
                                                   abort_unstarted,
                                                   retired,
                                                   native_destroy,
                                                   native_sleep,
                                                   enter,
                                                   leave,
                                                   native_mutex_create,
                                                   native_mutex_destroy,
                                                   native_lock,
                                                   native_unlock,
                                                   owner,
                                                   idle};
static void* surface(void) {
  return &surface_cookie;
}
static void redraw(void* value) {
  CHECK(value == &surface_cookie && !ax_sync_counts.live && !task_count && !mutex_count);
  ++ax_sync_counts.restored;
}
static const struct ax_resource_backend resources = {
    .allocate = raw_allocate, .release = raw_release, .surface = surface, .redraw = redraw};
static void pixel(void* value, ax_i32 x, ax_i32 y, ax_u32 shade) {
  CHECK(running == &foreground_task && value == &surface_cookie && x >= 0 && x < 256 && y >= 0 &&
        y < 127 && shade <= 7);
  ++painted;
}
static void line(void* value, ax_i32 x, ax_i32 y, ax_i32 right, ax_i32 bottom, ax_u32 shade) {
  CHECK(x <= right && right < 256 && y == bottom);
  pixel(value, x, y, shade);
}
static ax_status present(void* context) {
  CHECK(context == &scope && painted);
  painted = 0;
  return AX_OK;
}
static const struct ax_display_api display = {sizeof(display), present};
static ax_status query(void* context, ax_u32 id, ax_u32 version, struct ax_service* out) {
  CHECK(context == &scope && version == 1);
  if (id == AX_SERVICE_THREADS)
    return ax_threads_query(context, out);
  if (id == AX_SERVICE_DISPLAY) {
    *out = (struct ax_service){sizeof(*out),    id,       version, AX_SERVICE_UI_THREAD,
                               sizeof(display), &display, context};
    return AX_OK;
  }
  return AX_E_UNAVAILABLE;
}
static ax_u32 key(ax_u32 ticks) {
  CHECK(!painted && (ticks == 20 || ticks == 100));
  if (++key_calls > 1 && !hold_return)
    run_cancelled();
  return AX_KEY_F6;
}
const struct ax_api* aspex_api(void) {
  return &api;
}

ax_u32 ax_fixture_sync_ownership(ax_u32 mode) {
  fail_at = mode & 255u;
  hold_return = mode & 256u;
  running = &foreground_task;
  ax_sync_counts.work_bytes = sizeof(struct calculation);
  ax_resource_scope_begin(&scope, 1, &resources);
  api = (struct ax_api){.magic = AX_API_MAGIC,
                        .major = 1,
                        .minor = 8,
                        .size = sizeof(api),
                        .capabilities = AX_CAP_SYSTEM_SERVICES,
                        .context = &scope,
                        .mem_alloc = ax_app_mem_alloc,
                        .mem_free = ax_app_mem_free,
                        .managed_surface = ax_app_managed_surface,
                        .managed_redraw = ax_app_managed_redraw,
                        .pixel = pixel,
                        .line = line,
                        .key_wait = key,
                        .query_service = query};
  ax_sync_counts.status = (ax_u32)example_entry();
  ax_sync_counts.retained_blocks = scope.blocks != 0;
  ax_sync_counts.retained_threads = task_count;
  struct ax_display_restore restore = {0};
  ax_status status = ax_services_end_deferred(&scope, &restore);
  if (status == AX_E_BUSY) {
    CHECK(scope.blocks && task_count && !restore.surface);
    hold_return = 0;
    run_cancelled();
    status = ax_services_end_deferred(&scope, &restore);
  }
  ax_sync_counts.cleanup = (ax_u32)status;
  CHECK(!status && !ax_sync_counts.live && !task_count && !mutex_count);
  ax_services_restore_display(&restore);
  return ax_sync_counts.status;
}
