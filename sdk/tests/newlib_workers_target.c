/* Exact ARM SDK/newlib under a synthetic preempting scheduler. No stock OS. */
#include "aspex_c_workers.h"
#include "aspex_sdk.h"
#include "threads.h"
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <reent.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

const struct aspex_c_worker_config aspex_c_worker_config = {sizeof(struct aspex_c_worker_config),
                                                            8192, 4096, 2};
struct task {
  void (*entry)(void*);
  void* argument;
  void* stack;
  ax_u32 bytes, state, suspending, priority, generation;
};
struct mutex {
  void* owner;
  ax_u32 recursion;
};
struct task fixture_foreground, fixture_stranger;
struct task* fixture_current = &fixture_foreground;
struct task* fixture_executing = &fixture_foreground;
struct task* fixture_tasks[8];
ax_u32 fixture_critical, fixture_generation, fixture_mode, fixture_assert_line;
ax_u32 fixture_live, fixture_created, fixture_deleted, fixture_finalized, fixture_file_calls;
ax_u32 fixture_sleep_calls, fixture_loop;
static _Alignas(8) unsigned char raw_storage[131072];
static ax_u32 raw_used;
static struct ax_service_scope invocation;
extern ax_status axf_app_entry(const struct ax_api*, const struct ax_call*, struct ax_result*);
extern ssize_t _write(int, const void*, size_t);

void fixture_fail(ax_u32 line) __attribute__((noreturn, noinline));
void fixture_fail(ax_u32 line) {
  fixture_assert_line = line;
  for (;;) {
  }
}
#define CHECK(condition)                                                                           \
  do {                                                                                             \
    if (!(condition))                                                                              \
      fixture_fail(__LINE__);                                                                      \
  } while (0)
static void* raw_allocate(ax_u32 bytes) {
  ax_u32 aligned = (bytes + 7u) & ~7u;
  if (!aligned || aligned > sizeof(raw_storage) - raw_used)
    return NULL;
  void* p = raw_storage + raw_used;
  raw_used += aligned;
  ++fixture_live;
  return p;
}
static void raw_release(void* p) {
  CHECK(p && fixture_live && !fixture_critical);
  --fixture_live;
}
static void* current(void) {
  return fixture_current;
}
static ax_status priority(void* task, ax_u32* value) {
  CHECK(task == &fixture_foreground);
  *value = 20;
  return AX_OK;
}
static ax_status create(void* control, void (*entry)(void*), void* argument, void* stack,
                        ax_u32 bytes, ax_u32 level) {
  CHECK(!fixture_critical && level == 20 && bytes >= 4096 && !((uintptr_t)stack & 7));
  for (unsigned i = 0; i < 8; ++i)
    if (!fixture_tasks[i]) {
      struct task* t = control;
      *t = (struct task){entry, argument, stack, bytes, 3, 0, level, ++fixture_generation};
      fixture_tasks[i] = t;
      ++fixture_created;
      return AX_OK;
    }
  return AX_E_RESOURCE;
}
static ax_status resume(void* p) {
  ((struct task*)p)->state = 0;
  return AX_OK;
}
static ax_status abort_unstarted(void* p) {
  ((struct task*)p)->state = 2;
  return AX_OK;
}
static int retired(void* p) {
  struct task* t = p;
  return (t->state == 1 || t->state == 2) && !t->suspending && p != fixture_current &&
         p != fixture_executing;
}
static ax_status destroy(void* p) {
  CHECK(retired(p));
  for (unsigned i = 0; i < 8; ++i)
    if (fixture_tasks[i] == p) {
      fixture_tasks[i] = NULL;
      ++fixture_deleted;
      return AX_OK;
    }
  return AX_E_HANDLE;
}
static ax_status sleep_ticks(ax_u32 ticks) {
  CHECK(ticks && ticks != UINT32_MAX && !fixture_critical);
  ++fixture_sleep_calls;
  return AX_OK;
}
static ax_u32 enter(void) {
  return fixture_critical++;
}
static void leave(ax_u32 saved) {
  CHECK(fixture_critical == saved + 1);
  fixture_critical = saved;
}
static ax_status mutex_create(void* p) {
  *(struct mutex*)p = (struct mutex){0};
  return AX_OK;
}
static ax_status mutex_destroy(void* p) {
  return ((struct mutex*)p)->recursion ? AX_E_BUSY : AX_OK;
}
static ax_status mutex_lock(void* p, ax_u32 wait) {
  (void)wait;
  struct mutex* m = p;
  ax_u32 saved = enter();
  ax_status status = AX_E_BUSY;
  if (!m->recursion || m->owner == fixture_current) {
    m->owner = fixture_current;
    ++m->recursion;
    status = AX_OK;
  }
  leave(saved);
  return status;
}
static ax_status mutex_unlock(void* p) {
  struct mutex* m = p;
  ax_u32 saved = enter();
  ax_status status = AX_E_HANDLE;
  if (m->recursion && m->owner == fixture_current) {
    if (!--m->recursion)
      m->owner = NULL;
    status = AX_OK;
  }
  leave(saved);
  return status;
}
static void* mutex_owner(void* p) {
  return ((struct mutex*)p)->owner;
}
static int mutex_idle(void* p) {
  return !((struct mutex*)p)->recursion;
}
const struct ax_thread_backend ax_stock_threads = {
    156,        44,           current,     priority,  create, resume,       abort_unstarted,
    retired,    destroy,      sleep_ticks, enter,     leave,  mutex_create, mutex_destroy,
    mutex_lock, mutex_unlock, mutex_owner, mutex_idle};
static const struct ax_resource_backend backend = {.allocate = raw_allocate,
                                                   .release = raw_release};
static ax_status query(void* context, ax_u32 id, ax_u32 version, struct ax_service* out) {
  if (id != AX_SERVICE_THREADS)
    return AX_E_UNAVAILABLE;
  return version == 2 ? ax_threads_context_query(context, out) : ax_threads_query(context, out);
}
static ax_i32 open_named(void* c, const char* n, ax_u32 f) {
  (void)c;
  (void)n;
  (void)f;
  ++fixture_file_calls;
  return AX_E_UNAVAILABLE;
}
static ax_i32 read_file(void* c, ax_i32 f, void* p, ax_u32 n) {
  (void)c;
  (void)f;
  (void)p;
  (void)n;
  ++fixture_file_calls;
  return AX_E_UNAVAILABLE;
}
static ax_i32 write_file(void* c, ax_i32 f, const void* p, ax_u32 n) {
  (void)c;
  (void)f;
  (void)p;
  (void)n;
  ++fixture_file_calls;
  return AX_E_UNAVAILABLE;
}
static ax_status close_file(void* c, ax_i32 f) {
  (void)c;
  (void)f;
  ++fixture_file_calls;
  return AX_E_UNAVAILABLE;
}
static char extreme[1024];
static unsigned char* published;
static ax_i32 numeric(void* argument) {
  int expected = (int)(uintptr_t)argument;
  CHECK(!aspex_api());
  errno = expected;
  for (unsigned round = 0; round < 8; ++round) {
    char text[80];
    char* end;
    CHECK(strtol("17", &end, 10) == 17 && !*end && errno == expected);
    CHECK(strtol("17", &end, 1) == 0 && errno == EINVAL);
    errno = 0;
    CHECK(strtoul("999999999999999999999", &end, 10) == ULONG_MAX && errno == ERANGE);
    errno = expected;
    double value = _strtod_r(__getreent(), "0.125", &end);
    CHECK(value == 0.125 && !*end && errno == expected);
    /* Exercise libc with the full capacity of this local output array. */
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    CHECK(snprintf(text, sizeof(text), "%lld/%.3f", 1234567890123LL, value) == 19);
    CHECK(!strcmp(text, "1234567890123/0.125"));
    unsigned char* memory = calloc(19, 3);
    CHECK(memory && !memory[56]);
    memory[0] = 0x71;
    memory = realloc(memory, 300);
    CHECK(memory && memory[0] == 0x71 && !memory[299]);
    free(memory);
    CHECK(_write(1, "x", 1) == -1 && errno == ENOTSUP && !fixture_file_calls);
    errno = expected;
  }
  return expected;
}
static ax_i32 produce(void* ignored) {
  (void)ignored;
  published = malloc(96);
  CHECK(published);
  /* The preceding checked allocation owns exactly these 96 bytes. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(published, 0x63, 96);
  return 31;
}
static ax_i32 consume(void* pointer) {
  unsigned char* p = pointer;
  for (unsigned i = 0; i < 96; ++i)
    CHECK(p[i] == 0x63);
  free(p);
  return 32;
}
static ax_i32 exhaust(void* ignored) {
  (void)ignored;
  void* held = malloc(3800);
  CHECK(held);
  char* end;
  volatile double value = _strtod_r(__getreent(), extreme, &end);
  (void)value;
  fixture_fail(__LINE__); /* eBalloc must reach this job's private failure boundary. */
}
static ax_i32 worker_exit(void* ignored) {
  (void)ignored;
  exit(9);
}
static ax_i32 cooperative(void* ignored) {
  (void)ignored;
  while (fixture_mode || !aspex_c_worker_stop_requested())
    ++fixture_loop;
  return 45;
}
static struct aspex_c_worker_result join_job(ax_i32 handle) {
  struct aspex_c_worker_result result;
  ax_status status;
  do {
    status = aspex_c_worker_join(handle, 1, &result);
  } while (status == AX_E_BUSY);
  CHECK(status == AX_OK);
  return result;
}
static void finalizer(void) {
  CHECK(fixture_created == fixture_deleted && !fixture_critical);
  void* p = malloc(32);
  CHECK(p);
  free(p);
  ++fixture_finalized;
}
int main(void) {
  CHECK(atexit(finalizer) == 0);
  ax_i32 first, second;
  if (fixture_mode) {
    CHECK(aspex_c_worker_start(0, cooperative, NULL, 8192, &first) == AX_OK);
    return 0;
  }
  extreme[0] = '0';
  extreme[1] = '.';
  for (unsigned i = 2; i < sizeof(extreme) - 1; ++i)
    extreme[i] = (char)('1' + i % 9);
  extreme[sizeof(extreme) - 1] = 0;
  errno = 57;
  CHECK(aspex_c_worker_start(0, numeric, (void*)111, 8192, &first) == AX_OK);
  CHECK(aspex_c_worker_start(1, numeric, (void*)222, 8192, &second) == AX_OK);
  struct aspex_c_worker_result r = join_job(first), other = join_job(second);
  CHECK(!r.status && r.value == 111 && !other.status && other.value == 222 && errno == 57);
  CHECK(aspex_c_worker_start(0, produce, NULL, 8192, &first) == AX_OK);
  r = join_job(first);
  CHECK(!r.status && r.value == 31 && published);
  CHECK(aspex_c_worker_start(0, numeric, (void*)111, 8192, &first) == AX_E_BUSY);
  CHECK(aspex_c_worker_start(1, consume, published, 8192, &second) == AX_OK);
  ax_status restarted;
  do {
    restarted = aspex_c_worker_start(0, numeric, (void*)111, 8192, &first);
  } while (restarted == AX_E_BUSY);
  CHECK(restarted == AX_OK);
  r = join_job(second);
  CHECK(!r.status && r.value == 32);
  r = join_job(first);
  CHECK(!r.status && r.value == 111);
  struct aspex_c_worker_memory memory;
  CHECK(aspex_c_worker_memory(0, &memory) == AX_OK && !memory.live_blocks);
  CHECK(aspex_c_worker_start(0, exhaust, NULL, 8192, &first) == AX_OK);
  CHECK(aspex_c_worker_start(1, numeric, (void*)222, 8192, &second) == AX_OK);
  r = join_job(first);
  other = join_job(second);
  CHECK(r.status == AX_E_RESOURCE && r.error == ENOMEM && r.failed_requests &&
        r.last_failed_request);
  CHECK(!other.status && other.value == 222 && errno == 57);
  CHECK(aspex_c_worker_memory(0, &memory) == AX_OK && !memory.live_blocks);
  CHECK(aspex_c_worker_start(0, numeric, (void*)111, 8192, &first) == AX_OK);
  r = join_job(first);
  CHECK(!r.status && r.value == 111);
  CHECK(aspex_c_worker_start(0, worker_exit, NULL, 8192, &first) == AX_OK);
  r = join_job(first);
  CHECK(r.status == AX_E_CANCELLED && r.value == 9 && !fixture_finalized);
  CHECK(aspex_c_worker_start(0, cooperative, NULL, 8192, &first) == AX_OK);
  return 0;
}
ax_u32 newlib_workers_test_entry(void) {
  ax_resource_scope_begin(&invocation, 9, &backend);
  struct ax_api api = {.magic = AX_API_MAGIC,
                       .major = 1,
                       .minor = 8,
                       .size = sizeof(api),
                       .capabilities = AX_CAP_MEMORY | AX_CAP_APP_FILES | AX_CAP_NAMED_FILES |
                                       AX_CAP_REALLOC | AX_CAP_SYSTEM_SERVICES,
                       .context = &invocation,
                       .mem_alloc = ax_app_mem_alloc,
                       .mem_realloc = ax_app_mem_realloc,
                       .mem_free = ax_app_mem_free,
                       .file_open_named = open_named,
                       .file_read = read_file,
                       .file_write = write_file,
                       .file_close = close_file,
                       .query_service = query};
  struct ax_result result = {0};
  struct ax_call call = {0};
  ax_status status = axf_app_entry(&api, &call, &result);
  if (fixture_mode) {
    CHECK(status == AX_E_BUSY && fixture_live >= 3 && !fixture_finalized);
    CHECK(invocation.blocks && invocation.threads && invocation.mutexes);
  } else {
    CHECK(status == AX_OK && result.value.number == 0 && fixture_finalized == 1);
    CHECK(!invocation.blocks && !invocation.threads && !invocation.mutexes);
    CHECK(ax_services_end(&invocation) == AX_OK && !fixture_live && !fixture_file_calls);
  }
  return 0;
}
