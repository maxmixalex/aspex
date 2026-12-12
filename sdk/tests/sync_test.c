/* SPDX-License-Identifier: MIT. Concurrent host ID6 contract adapter. */
#define _POSIX_C_SOURCE 200809L
#include "ax_sync.h"
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

struct host_mutex {
  pthread_mutex_t native;
  ax_i32 token;
};
struct host_task {
  pthread_t native;
  ax_thread_entry entry;
  void* argument;
  ax_i32 token, result;
  atomic_uint done, sleeps;
};
struct host {
  pthread_t foreground;
  struct host_mutex mutexes[16];
  struct host_task tasks[8];
  ax_i32 next_token;
  unsigned handles, hidden_task, created, destroyed;
  unsigned fail_create, fail_mutex_create, fail_destroy;
  atomic_uint closing, sleeps, locks, forced_busy, fail_sleep, fail_unlock;
  ax_i32 busy_mutex;
  const struct host_task* busy_task;
};
static struct host host;
static _Thread_local struct host_task* current_task;
static _Thread_local unsigned local_sleeps;
static unsigned invalid_descriptor;
static const void* short_table;
static ax_u32 short_bytes;
static void foreground(void* context) {
  assert(context == &host && pthread_equal(pthread_self(), host.foreground));
}
static ax_status sleep_ticks(void* context, ax_u32 ticks) {
  assert(context == &host && ticks == 1);
  atomic_fetch_add(&host.sleeps, ticks);
  local_sleeps += ticks;
  if (current_task)
    atomic_fetch_add(&current_task->sleeps, ticks);
  if (atomic_exchange(&host.fail_sleep, 0))
    return AX_E_IO;
  struct timespec delay = {0, 100000}; /* Host pacing, not a device tick calibration. */
  while (nanosleep(&delay, &delay) && errno == EINTR) {
  }
  return AX_OK;
}
static ax_status stop_requested(void* context, ax_u32* out) {
  assert(context == &host && out);
  *out = atomic_load(&host.closing);
  return AX_OK;
}
static void* trampoline(void* argument) {
  struct host_task* task = argument;
  current_task = task;
  task->result = task->entry(task->argument);
  atomic_store(&task->done, 1);
  return NULL;
}
static ax_status create(void* context, ax_thread_entry entry, void* argument, ax_u32 stack,
                        ax_i32* out) {
  foreground(context);
  assert(entry && out && stack >= AX_THREAD_MIN_STACK && !(stack & 7));
  if (host.fail_create) {
    host.fail_create = 0;
    return AX_E_RESOURCE;
  }
  for (unsigned i = 0; i < 8; ++i) {
    struct host_task* task = &host.tasks[i];
    if (task->token)
      continue;
    task->token = ++host.next_token;
    task->entry = entry;
    task->argument = argument;
    atomic_store(&task->done, 0);
    atomic_store(&task->sleeps, 0);
    assert(!pthread_create(&task->native, NULL, trampoline, task));
    ++host.handles;
    *out = task->token;
    return AX_OK;
  }
  return AX_E_RESOURCE;
}
static ax_status join(void* context, ax_i32 token, ax_u32 ticks, ax_i32* out) {
  foreground(context);
  assert(out && ticks != UINT32_MAX);
  for (unsigned i = 0; i < 8; ++i) {
    struct host_task* task = &host.tasks[i];
    if (task->token != token)
      continue;
    while (!atomic_load(&task->done)) {
      if (!ticks--)
        return AX_E_BUSY;
      ax_status status = sleep_ticks(context, 1);
      if (status)
        return status;
    }
    assert(!pthread_join(task->native, NULL));
    *out = task->result;
    task->token = 0;
    --host.handles;
    return AX_OK;
  }
  return AX_E_HANDLE;
}
static struct host_mutex* mutex(ax_i32 token) {
  for (unsigned i = 0; i < 16; ++i)
    if (host.mutexes[i].token == token)
      return &host.mutexes[i];
  return NULL;
}
static ax_status mutex_create(void* context, ax_i32* out) {
  foreground(context);
  if (host.handles || host.hidden_task)
    return AX_E_BUSY;
  if (host.fail_mutex_create) {
    host.fail_mutex_create = 0;
    return AX_E_RESOURCE;
  }
  for (unsigned i = 0; i < 16; ++i) {
    struct host_mutex* item = &host.mutexes[i];
    if (item->token)
      continue;
    assert(!pthread_mutex_init(&item->native, NULL));
    item->token = ++host.next_token;
    ++host.created;
    *out = item->token;
    return AX_OK;
  }
  return AX_E_RESOURCE;
}
static ax_status mutex_destroy(void* context, ax_i32 token) {
  foreground(context);
  if (host.handles || host.hidden_task)
    return AX_E_BUSY;
  struct host_mutex* item = mutex(token);
  if (!item)
    return AX_E_HANDLE;
  if (host.fail_destroy) {
    host.fail_destroy = 0;
    return AX_E_IO;
  }
  if (pthread_mutex_destroy(&item->native))
    return AX_E_BUSY;
  item->token = 0;
  ++host.destroyed;
  return AX_OK;
}
static ax_status mutex_lock(void* context, ax_i32 token, ax_u32 ticks) {
  assert(context == &host && ticks == 0); /* Library never adds a second wait budget. */
  atomic_fetch_add(&host.locks, 1);
  unsigned left = atomic_load(&host.forced_busy);
  if ((!host.busy_mutex || token == host.busy_mutex) &&
      (!host.busy_task || current_task == host.busy_task)) {
    while (left && !atomic_compare_exchange_weak(&host.forced_busy, &left, left - 1)) {
    }
    if (left)
      return AX_E_BUSY;
  }
  struct host_mutex* item = mutex(token);
  assert(item);
  int result = pthread_mutex_trylock(&item->native);
  return !result ? AX_OK : result == EBUSY ? AX_E_BUSY : AX_E_IO;
}
static ax_status mutex_unlock(void* context, ax_i32 token) {
  assert(context == &host);
  struct host_mutex* item = mutex(token);
  assert(item && !pthread_mutex_unlock(&item->native));
  return atomic_exchange(&host.fail_unlock, 0) ? AX_E_IO : AX_OK;
}
static struct ax_threads_api threads = {sizeof(threads), create,         join,
                                        sleep_ticks,     stop_requested, mutex_create,
                                        mutex_destroy,   mutex_lock,     mutex_unlock};
static ax_status query(void* context, ax_u32 id, ax_u32 version, struct ax_service* out) {
  foreground(context);
  assert(id == AX_SERVICE_THREADS && version == AX_THREADS_VERSION);
  *out = (struct ax_service){sizeof(*out),
                             id,
                             version,
                             AX_SERVICE_EXPERIMENTAL,
                             short_table ? short_bytes : sizeof(threads),
                             short_table ? short_table : &threads,
                             context};
  if (invalid_descriptor == 1)
    out->size = 0;
  if (invalid_descriptor == 2)
    out->id = AX_SERVICE_TEXT;
  if (invalid_descriptor == 3)
    out->version = 2;
  if (invalid_descriptor == 4)
    out->flags |= AX_SERVICE_UI_THREAD;
  if (invalid_descriptor == 5)
    out->table = NULL;
  if (invalid_descriptor == 6)
    out->context = NULL;
  if (invalid_descriptor == 7)
    --out->table_bytes;
  return AX_OK;
}
static struct ax_api api = {.magic = AX_API_MAGIC,
                            .major = 1,
                            .minor = 8,
                            .size = sizeof(api),
                            .capabilities = AX_CAP_SYSTEM_SERVICES,
                            .context = &host,
                            .query_service = query};

static void discovery(void) {
  struct ax_sync sync = {0};
  for (invalid_descriptor = 1; invalid_descriptor <= 7; ++invalid_descriptor) {
    assert(ax_sync_init(&sync, &api) == AX_E_ABI);
    assert(!sync.threads && !sync.context);
  }
  invalid_descriptor = 0;
  for (ax_u32 bytes = 4; bytes <= sizeof(threads); ++bytes) {
    void* allocated = malloc(bytes);
    assert(allocated);
    /* Exact extent deliberately catches a claimed short native table overread. */
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    memcpy(allocated, &threads, bytes);
    ((ax_u32*)allocated)[0] = bytes;
    short_table = allocated;
    short_bytes = bytes;
    assert(ax_sync_init(&sync, &api) == (bytes < sizeof(threads) ? AX_E_ABI : AX_OK));
    free(allocated);
  }
  short_table = NULL;
  threads.sleep = NULL;
  assert(ax_sync_init(&sync, &api) == AX_E_ABI);
  threads.sleep = sleep_ticks;
  assert(ax_sync_init(NULL, &api) == AX_E_ARGUMENT);
  assert(ax_sync_init(&sync, &api) == AX_OK && !host.created && !host.handles);
}

static void boundaries(struct ax_sync* sync) {
  struct ax_sync_semaphore semaphore = {0};
  assert(ax_sync_semaphore_init(&semaphore, sync, 2, 1) == AX_E_ARGUMENT);
  host.fail_mutex_create = 1;
  assert(ax_sync_semaphore_init(&semaphore, sync, 0, 3) == AX_E_RESOURCE && !semaphore.gate.mutex);
  assert(ax_sync_semaphore_init(&semaphore, sync, 0, 3) == AX_OK);
  unsigned slept = local_sleeps, locks = atomic_load(&host.locks);
  assert(ax_sync_semaphore_take(&semaphore, 1, 0) == AX_E_BUSY && local_sleeps == slept);
  assert(atomic_load(&host.locks) == locks + 1);
  atomic_store(&host.forced_busy, 2);
  assert(ax_sync_semaphore_take(&semaphore, 1, 3) == AX_E_BUSY && local_sleeps == slept + 3);
  assert(ax_sync_semaphore_take(&semaphore, 1, UINT32_MAX) == AX_E_ARGUMENT);
  assert(ax_sync_semaphore_give(&semaphore, 3, 0) == AX_OK);
  assert(ax_sync_semaphore_give(&semaphore, 1, 0) == AX_E_RANGE && semaphore.count == 3);
  assert(ax_sync_semaphore_take(&semaphore, 2, 0) == AX_OK && semaphore.count == 1);
  atomic_store(&host.fail_sleep, 1);
  assert(ax_sync_semaphore_take(&semaphore, 2, 3) == AX_E_IO && semaphore.count == 1);
  atomic_store(&host.fail_unlock, 1);
  assert(ax_sync_semaphore_take(&semaphore, 1, 0) == AX_E_IO && !semaphore.count);
  assert(ax_sync_semaphore_close(&semaphore, 0) == AX_OK);
  assert(ax_sync_semaphore_close(&semaphore, 0) == AX_OK);
  assert(ax_sync_semaphore_give(&semaphore, 1, 0) == AX_E_CANCELLED);
  host.fail_destroy = 1;
  assert(ax_sync_semaphore_destroy(&semaphore) == AX_E_IO && semaphore.gate.mutex);
  assert(ax_sync_semaphore_destroy(&semaphore) == AX_OK);

  struct {
    ax_u32 before;
    unsigned char bytes[9];
    ax_u32 after;
  } guarded = {0x12345678, {0}, 0xabcdef01};
  struct ax_sync_queue queue = {0};
  assert(ax_sync_queue_init(&queue, sync, guarded.bytes, 9, UINT32_MAX, 3) == AX_E_RANGE);
  assert(ax_sync_queue_init(&queue, sync, guarded.bytes, 8, 3, 3) == AX_E_RANGE);
  assert(ax_sync_queue_init(&queue, sync, guarded.bytes, 9, 3, 3) == AX_OK);
  for (unsigned round = 0; round < 100; ++round) {
    for (unsigned i = 0; i < 3; ++i) {
      unsigned char item[3] = {(unsigned char)round, (unsigned char)i, 255};
      assert(ax_sync_queue_put(&queue, item, 0) == AX_OK);
    }
    unsigned char item[3] = {42, 42, 42};
    assert(ax_sync_queue_put(&queue, item, 2) == AX_E_BUSY);
    for (unsigned i = 0; i < 3; ++i) {
      assert(ax_sync_queue_get(&queue, item, 0) == AX_OK);
      assert(item[0] == round && item[1] == i && item[2] == 255);
    }
    unsigned char expected[3] = {item[0], item[1], item[2]};
    assert(ax_sync_queue_get(&queue, item, 0) == AX_E_BUSY && !memcmp(item, expected, 3));
  }
  assert(guarded.before == 0x12345678 && guarded.after == 0xabcdef01);
  assert(ax_sync_queue_close(&queue, 0) == AX_OK);
  assert(ax_sync_queue_destroy(&queue) == AX_OK);

  struct ax_sync_events events;
  assert(ax_sync_events_init(&events, sync, 3) == AX_OK);
  ax_u32 found = 99;
  assert(ax_sync_events_wait(&events, 7, 1, 1, 2, &found) == AX_E_BUSY && found == 99);
  assert(ax_sync_events_wait(&events, 5, 0, 1, 0, &found) == AX_OK && found == 1);
  assert(events.bits == 2);
  assert(ax_sync_events_set(&events, 5, 0) == AX_OK);
  assert(ax_sync_events_set(&events, 5, 0) == AX_OK && events.bits == 7);
  assert(ax_sync_events_wait(&events, 7, 1, 0, 0, &found) == AX_OK && found == 7);
  assert(ax_sync_events_clear(&events, 3, 0) == AX_OK && events.bits == 4);
  assert(ax_sync_events_close(&events, 0) == AX_OK);
  found = 99;
  assert(ax_sync_events_wait(&events, 4, 0, 1, 0, &found) == AX_E_CANCELLED && found == 99);
  assert(ax_sync_events_destroy(&events) == AX_OK);
}

struct waiting {
  unsigned kind;
  void* object;
  ax_u32 output;
};
static ax_i32 wait_for_close(void* argument) {
  struct waiting* waiter = argument;
  if (waiter->kind == 0)
    return ax_sync_semaphore_take(waiter->object, 1, 100000);
  if (waiter->kind == 1)
    return ax_sync_queue_get(waiter->object, &waiter->output, 100000);
  return ax_sync_events_wait(waiter->object, 1, 0, 1, 100000, &waiter->output);
}
static void wait_until_sleeping(ax_i32 token) {
  for (unsigned tries = 0; tries < 10000; ++tries) {
    for (unsigned i = 0; i < 8; ++i)
      if (host.tasks[i].token == token && atomic_load(&host.tasks[i].sleeps))
        return;
    assert(sleep_ticks(&host, 1) == AX_OK);
  }
  assert(0 && "worker did not enter a finite blocking operation");
}
static void cancelled_waits(struct ax_sync* sync) {
  struct ax_sync_semaphore semaphore;
  struct ax_sync_queue queue;
  struct ax_sync_events events;
  ax_u32 storage[2];
  assert(ax_sync_semaphore_init(&semaphore, sync, 0, 1) == AX_OK);
  assert(ax_sync_queue_init(&queue, sync, storage, sizeof(storage), 2, sizeof(storage[0])) ==
         AX_OK);
  assert(ax_sync_events_init(&events, sync, 0) == AX_OK);
  struct waiting waiting[3] = {{0, &semaphore, 99}, {1, &queue, 99}, {2, &events, 99}};
  ax_i32 workers[3];
  for (unsigned i = 0; i < 3; ++i)
    assert(create(&host, wait_for_close, &waiting[i], 4096, &workers[i]) == AX_OK);
  for (unsigned i = 0; i < 3; ++i)
    wait_until_sleeping(workers[i]);
  assert(ax_sync_semaphore_destroy(&semaphore) == AX_E_BUSY && semaphore.gate.mutex);
  assert(ax_sync_queue_destroy(&queue) == AX_E_BUSY && queue.gate.mutex);
  assert(ax_sync_events_destroy(&events) == AX_E_BUSY && events.gate.mutex);
  assert(ax_sync_semaphore_close(&semaphore, 100) == AX_OK);
  assert(ax_sync_queue_close(&queue, 100) == AX_OK);
  assert(ax_sync_events_close(&events, 100) == AX_OK);
  for (unsigned i = 0; i < 3; ++i) {
    ax_i32 result = 99;
    assert(join(&host, workers[i], 10000, &result) == AX_OK && result == AX_E_CANCELLED);
    assert(waiting[i].output == 99);
  }
  assert(ax_sync_semaphore_destroy(&semaphore) == AX_OK);
  assert(ax_sync_queue_destroy(&queue) == AX_OK);
  assert(ax_sync_events_destroy(&events) == AX_OK);

  assert(ax_sync_semaphore_init(&semaphore, sync, 0, 1) == AX_OK);
  assert(create(&host, wait_for_close, &waiting[0], 4096, &workers[0]) == AX_OK);
  wait_until_sleeping(workers[0]);
  atomic_store(&host.closing, 1);
  ax_i32 result;
  assert(join(&host, workers[0], 10000, &result) == AX_OK && result == AX_E_CANCELLED);
  atomic_store(&host.closing, 0);
  assert(ax_sync_semaphore_destroy(&semaphore) == AX_OK);
}

#define MESSAGES 1000u
struct message {
  ax_u32 producer, sequence, checksum;
};
static atomic_uint seen[2][MESSAGES];
struct stream {
  struct ax_sync_queue* queue;
  struct ax_sync_semaphore* start;
  ax_u32 producer, identity;
};
static ax_i32 stream_worker(void* argument) {
  struct stream* stream = argument;
  ax_status status = ax_sync_semaphore_take(stream->start, 1, 10000);
  if (status)
    return status;
  for (ax_u32 i = 0; i < MESSAGES; ++i) {
    struct message message = {stream->identity, i, stream->identity ^ i ^ 0x91abcdefu};
    if (stream->producer) {
      status = ax_sync_queue_put(stream->queue, &message, 10000);
    } else {
      status = ax_sync_queue_get(stream->queue, &message, 10000);
      if (!status) {
        assert(message.producer < 2 && message.sequence < MESSAGES);
        assert(message.checksum == (message.producer ^ message.sequence ^ 0x91abcdefu));
        assert(atomic_fetch_add(&seen[message.producer][message.sequence], 1) == 0);
      }
    }
    if (status)
      return status;
  }
  return MESSAGES;
}
struct permits {
  struct ax_sync_semaphore* semaphore;
  atomic_uint active;
};
static ax_i32 permit_worker(void* argument) {
  struct permits* permits = argument;
  for (unsigned i = 0; i < 50; ++i) {
    ax_status status = ax_sync_semaphore_take(permits->semaphore, 1, 10000);
    if (status)
      return status;
    assert(atomic_fetch_add(&permits->active, 1) < 2);
    assert(sleep_ticks(&host, 1) == AX_OK);
    assert(atomic_fetch_sub(&permits->active, 1) > 0);
    status = ax_sync_semaphore_give(permits->semaphore, 1, 10000);
    if (status)
      return status;
  }
  return AX_OK;
}
static void contention(struct ax_sync* sync) {
  struct ax_sync_queue queue;
  struct ax_sync_semaphore start;
  struct {
    ax_u32 before;
    struct message items[3];
    ax_u32 after;
  } buffer = {.before = 17, .after = 71};
  assert(ax_sync_queue_init(&queue, sync, buffer.items, sizeof(buffer.items), 3,
                            sizeof(buffer.items[0])) == AX_OK);
  assert(ax_sync_semaphore_init(&start, sync, 0, 4) == AX_OK);
  struct stream arguments[4] = {{&queue, &start, 1, 0},
                                {&queue, &start, 1, 1},
                                {&queue, &start, 0, 0},
                                {&queue, &start, 0, 0}};
  ax_i32 workers[4];
  for (unsigned i = 0; i < 4; ++i)
    assert(create(&host, stream_worker, &arguments[i], 4096, &workers[i]) == AX_OK);
  assert(ax_sync_semaphore_give(&start, 4, 1000) == AX_OK);
  for (unsigned i = 0; i < 4; ++i) {
    ax_i32 result;
    assert(join(&host, workers[i], 100000, &result) == AX_OK && result == MESSAGES);
  }
  for (unsigned producer = 0; producer < 2; ++producer)
    for (unsigned sequence = 0; sequence < MESSAGES; ++sequence)
      assert(atomic_load(&seen[producer][sequence]) == 1);
  assert(!queue.count && buffer.before == 17 && buffer.after == 71);
  assert(ax_sync_queue_destroy(&queue) == AX_OK);
  assert(ax_sync_semaphore_destroy(&start) == AX_OK);

  struct ax_sync_semaphore semaphore;
  assert(ax_sync_semaphore_init(&semaphore, sync, 2, 2) == AX_OK);
  struct permits permits = {.semaphore = &semaphore};
  for (unsigned i = 0; i < 4; ++i)
    assert(create(&host, permit_worker, &permits, 4096, &workers[i]) == AX_OK);
  for (unsigned i = 0; i < 4; ++i) {
    ax_i32 result;
    assert(join(&host, workers[i], 10000, &result) == AX_OK && result == AX_OK);
  }
  assert(!atomic_load(&permits.active) && semaphore.count == 2);
  assert(ax_sync_semaphore_destroy(&semaphore) == AX_OK);
}

static void timers(struct ax_sync* sync) {
  struct ax_sync_events events;
  struct ax_sync_timer timer;
  assert(ax_sync_events_init(&events, sync, 0) == AX_OK);
  assert(ax_sync_timer_init(&timer, sync) == AX_OK && !host.handles);
  assert(ax_sync_timer_start(&timer, &events, 8, 0, 0, 4096) == AX_E_ARGUMENT);
  assert(ax_sync_timer_start(&timer, &events, 8, 3, UINT32_MAX, 4096) == AX_E_ARGUMENT);
  assert(ax_sync_timer_start(&timer, &events, 8, 3, 0, 4096) == AX_OK);
  assert(ax_sync_timer_start(&timer, &events, 8, 3, 0, 4096) == AX_E_BUSY);
  assert(ax_sync_timer_destroy(&timer) == AX_E_BUSY);
  assert(ax_sync_events_destroy(&events) == AX_E_BUSY);
  ax_i32 result = 99;
  assert(ax_sync_timer_join(&timer, 1000, &result) == AX_OK && result == AX_OK);
  assert(events.bits == 8 && !timer.worker && !host.handles);
  assert(atomic_load(&host.tasks[0].sleeps) == 3);
  assert(ax_sync_events_clear(&events, UINT32_MAX, 0) == AX_OK);

  assert(ax_sync_timer_start(&timer, &events, 8, 1, 2, 4096) == AX_OK);
  ax_u32 observed;
  assert(ax_sync_events_wait(&events, 8, 0, 0, 1000, &observed) == AX_OK && observed == 8);
  unsigned slept = local_sleeps;
  assert(ax_sync_events_wait(&events, 8, 0, 0, 0, &observed) == AX_OK && local_sleeps == slept);
  assert(ax_sync_timer_stop(&timer, 1000) == AX_OK);
  assert(ax_sync_timer_stop(&timer, 1000) == AX_OK);
  assert(ax_sync_timer_join(&timer, 1000, &result) == AX_OK && result == AX_OK);

  assert(ax_sync_events_clear(&events, UINT32_MAX, 0) == AX_OK);
  host.busy_mutex = events.gate.mutex;
  atomic_store(&host.forced_busy, 2);
  assert(ax_sync_timer_start(&timer, &events, 8, 1, 0, 4096) == AX_OK);
  assert(ax_sync_timer_join(&timer, 1000, &result) == AX_OK && result == AX_E_BUSY);
  assert(!events.bits && atomic_load(&host.forced_busy) == 0);
  host.busy_mutex = 0;

  assert(ax_sync_events_close(&events, 0) == AX_OK);
  assert(ax_sync_timer_start(&timer, &events, 8, 1, 0, 4096) == AX_OK);
  assert(ax_sync_timer_join(&timer, 1000, &result) == AX_OK && result == AX_E_CANCELLED);
  assert(ax_sync_timer_destroy(&timer) == AX_OK);
  assert(ax_sync_events_destroy(&events) == AX_OK);

  assert(ax_sync_events_init(&events, sync, 0) == AX_OK);
  assert(ax_sync_timer_init(&timer, sync) == AX_OK);
  host.fail_create = host.hidden_task = 1;
  assert(ax_sync_timer_start(&timer, &events, 1, 1, 0, 4096) == AX_E_RESOURCE);
  assert(timer.worker == -1 && timer.destination == &events);
  assert(ax_sync_timer_start(&timer, &events, 2, 2, 0, 4096) == AX_E_BUSY && timer.bits == 1);
  assert(ax_sync_timer_destroy(&timer) == AX_E_BUSY && timer.worker == -1);
  assert(ax_sync_timer_stop(&timer, 0) == AX_OK);
  host.hidden_task = 0; /* Provider has now proved retirement and removed its hidden owner. */
  assert(ax_sync_timer_destroy(&timer) == AX_OK);
  assert(ax_sync_events_destroy(&events) == AX_OK);
}

int main(void) {
  host.foreground = pthread_self();
  discovery();
  struct ax_sync sync;
  assert(ax_sync_init(&sync, &api) == AX_OK);
  boundaries(&sync);
  cancelled_waits(&sync);
  contention(&sync);
  timers(&sync);
  assert(host.created == host.destroyed && !host.handles && !host.hidden_task);
  printf("PASS: ID6 sync; 2000 concurrent FIFO items, 200 permit acquisitions, finite budgets, "
         "close/stop, timer notifications and retained ownership; mutexes=%u sleeps=%u\n",
         host.created, atomic_load(&host.sleeps));
  return 0;
}
