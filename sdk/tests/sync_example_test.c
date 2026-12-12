/* SPDX-License-Identifier: MIT. Real example + concurrent host ID6 adapter. */
#define main sync_library_contract_main
#include "sync_test.c"
#undef main
#ifdef ASPEX_TEST_CPP_SYNC
#include "aspex_display.h"
#include "aspex_sdk.h"
extern int aspex_cpp_sync_example(void);
#define sync_example_main aspex_cpp_sync_example
#else
#define main sync_example_main
#include "../examples/sync-progress/main.c"
#undef main
#endif

static unsigned acquisition, fail_acquisition, cancel_after, key_calls;
static unsigned live_bytes, peak_bytes, peak_mutexes, peak_tasks, presents, drawings;
static unsigned fail_present, fail_join_once, hide_failed_create;
static unsigned fail_first_notification;
static void* allocation;
static unsigned char pixels[127][256];
static unsigned active_mutexes(void) {
  unsigned count = 0;
  for (unsigned i = 0; i < 16; ++i)
    count += host.mutexes[i].token != 0;
  return count;
}
static int fail_next_acquisition(void) {
  return ++acquisition == fail_acquisition;
}
static void* app_allocate(void* context, ax_u32 bytes) {
  foreground(context);
  assert(!allocation);
  if (fail_next_acquisition())
    return NULL;
  allocation = malloc(bytes);
  assert(allocation);
  live_bytes = bytes;
  if (live_bytes > peak_bytes)
    peak_bytes = live_bytes;
  return allocation;
}
static ax_status app_free(void* context, void* pointer) {
  foreground(context);
  assert(pointer == allocation && live_bytes && !host.handles && !host.hidden_task);
  assert(!active_mutexes()); /* No argument release before every native owner is gone. */
  free(pointer);
  allocation = NULL;
  live_bytes = 0;
  return AX_OK;
}
static ax_status example_mutex_create(void* context, ax_i32* out) {
  if (fail_next_acquisition())
    return AX_E_RESOURCE;
  ax_status status = mutex_create(context, out);
  if (active_mutexes() > peak_mutexes)
    peak_mutexes = active_mutexes();
  if (!status && fail_first_notification && active_mutexes() == 3) {
    /* Configure before any worker starts. Only the third task's event post
     * sees the fault; computation workers and foreground calls do not. */
    host.busy_mutex = *out;
    host.busy_task = &host.tasks[2];
    atomic_store(&host.forced_busy, 2);
  }
  return status;
}
static ax_status example_create(void* context, ax_thread_entry entry, void* argument, ax_u32 stack,
                                ax_i32* out) {
  if (fail_next_acquisition()) {
    host.hidden_task = hide_failed_create;
    return AX_E_RESOURCE;
  }
  ax_status status = create(context, entry, argument, stack, out);
  if (host.handles > peak_tasks)
    peak_tasks = host.handles;
  return status;
}
static ax_status example_join(void* context, ax_i32 token, ax_u32 ticks, ax_i32* out) {
  if (ticks == 256 && fail_join_once) {
    fail_join_once = 0;
    return AX_E_BUSY;
  }
  return join(context, token, ticks, out);
}
static void* app_surface(void* context) {
  foreground(context);
  return pixels;
}
static void app_pixel(void* surface, ax_i32 x, ax_i32 y, ax_u32 shade) {
  foreground(&host);
  assert(surface == pixels && x >= 0 && x < 256 && y >= 0 && y < 127 && shade <= 7);
  pixels[y][x] = (unsigned char)shade;
  ++drawings;
}
static void app_line(void* surface, ax_i32 x, ax_i32 y, ax_i32 right, ax_i32 bottom, ax_u32 shade) {
  assert(y == bottom && x <= right);
  for (; x <= right; ++x)
    app_pixel(surface, x, y, shade);
}
static ax_status app_present(void* context) {
  foreground(context);
  assert(drawings);
  drawings = 0;
  ++presents;
  return fail_present ? AX_E_IO : AX_OK;
}
static const struct ax_display_api display = {sizeof(display), app_present};
static ax_status example_query(void* context, ax_u32 id, ax_u32 version, struct ax_service* out) {
  foreground(context);
  if (id == AX_SERVICE_THREADS)
    return query(context, id, version, out);
  if (id == AX_SERVICE_DISPLAY) {
    *out = (struct ax_service){sizeof(*out),    id,       version, AX_SERVICE_UI_THREAD,
                               sizeof(display), &display, context};
    return AX_OK;
  }
  return AX_E_UNAVAILABLE;
}
static ax_u32 app_key(ax_u32 wait) {
  foreground(&host);
  assert(!drawings && presents); /* Drawing must be submitted before input. */
  if (wait == 100)
    return AX_KEY_F6;
  assert(wait == 20);
  ++key_calls;
  assert(sleep_ticks(&host, 1) == AX_OK);
  return cancel_after && key_calls >= cancel_after ? AX_KEY_F6 : 0;
}
const struct ax_api* aspex_api(void) {
  return &api;
}
static void cleanup_retained(void) {
  /* Model the Core's already-tested barrier: request stop, join, then release.
   * No fake success is returned to the app's failed cleanup attempt. */
  atomic_store(&host.closing, 1);
  host.hidden_task = 0;
  for (unsigned i = 0; i < 8; ++i) {
    if (!host.tasks[i].token)
      continue;
    ax_i32 result;
    assert(join(&host, host.tasks[i].token, 10000, &result) == AX_OK);
  }
  for (unsigned i = 0; i < 16; ++i)
    if (host.mutexes[i].token)
      assert(mutex_destroy(&host, host.mutexes[i].token) == AX_OK);
  assert(app_free(&host, allocation) == AX_OK);
  atomic_store(&host.closing, 0);
}
static void reset_example(void) {
  assert(!host.handles && !host.hidden_task && !active_mutexes() && !allocation);
  acquisition = key_calls = presents = drawings = 0;
  fail_acquisition = cancel_after = fail_present = fail_join_once = hide_failed_create = 0;
  fail_first_notification = 0;
  host.busy_task = NULL;
  host.busy_mutex = 0;
}
int main(void) {
  host.foreground = pthread_self();
  threads.create = example_create;
  threads.join = example_join;
  threads.mutex_create = example_mutex_create;
  api.mem_alloc = app_allocate;
  api.mem_free = app_free;
  api.managed_surface = app_surface;
  api.pixel = app_pixel;
  api.line = app_line;
  api.key_wait = app_key;
  api.query_service = example_query;
  reset_example();
  ax_status completed = sync_example_main();
  if (completed) {
    /* Fixed format and foreground-owned numeric values only. */
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    fprintf(stderr, "example status=%d; keys=%u frames=%u\n", completed, key_calls, presents);
  }
  assert(completed == AX_OK);
  assert(!allocation && presents > 1 && key_calls && peak_tasks == 3 && peak_mutexes == 4);
  reset_example();
  fail_first_notification = 1;
  assert(sync_example_main() == AX_OK && !allocation && acquisition >= 9 && acquisition <= 16);
  assert(!atomic_load(&host.forced_busy));
  reset_example();
  cancel_after = 2;
  assert(sync_example_main() == AX_OK && !allocation && key_calls == 2);
  for (unsigned at = 1; at <= 8; ++at) {
    reset_example();
    fail_acquisition = at;
    assert(sync_example_main() == AX_E_RESOURCE);
    assert(!allocation && !host.handles && !active_mutexes());
  }
  reset_example();
  fail_present = 1;
  assert(sync_example_main() == AX_E_IO && !allocation && !host.handles);
  reset_example();
  cancel_after = 1;
  fail_join_once = 1;
  assert(sync_example_main() == AX_E_BUSY && allocation && host.handles && active_mutexes() == 4);
  cleanup_retained();
  reset_example();
  fail_acquisition = 8;
  hide_failed_create = 1;
  assert(sync_example_main() == AX_E_RESOURCE && allocation && host.hidden_task);
  cleanup_retained();
  reset_example();
  assert(host.created == host.destroyed);
  printf("PASS: sync-progress completion/cancel, 8 acquisition failures, display failure, "
         "retained join/create; measured host application=%u B, peak owned mutexes=%u tasks=%u\n",
         peak_bytes, peak_mutexes, peak_tasks);
  return 0;
}
