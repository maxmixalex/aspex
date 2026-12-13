/* SPDX-License-Identifier: MIT. C++ views; allocation and UI remain foreground. */
#include "aspex_sync.hpp"
#include <new>
#include "ax_ui.h"
#include "aspex_display.h"
#include "aspex_sdk.h"

#define CHUNKS 128u
#define CHUNK_STEPS 8192u
#define QUEUE_ITEMS 4u
#define DATA_READY 1u
#define REFRESH_READY 2u
struct progress {
  ax_u32 worker, completed, checksum;
};
struct calculation;
struct worker {
  struct calculation* shared;
  ax_u32 index;
};
struct calculation {
  struct ax_sync sync;
  struct ax_sync_semaphore start;
  struct ax_sync_queue updates;
  struct ax_sync_events events;
  struct ax_sync_timer timer;
  struct progress storage[QUEUE_ITEMS];
  struct worker workers[2];
  ax_i32 handles[2];
};

static ax_i32 calculate(void* argument) {
  auto* worker = static_cast<struct worker*>(argument);
  struct calculation* work = worker->shared;
  ax_status status = aspex::semaphore(work->start).take(1, 1024);
  if (status)
    return status;
  ax_u32 value = 0x13579bdfu + worker->index;
  for (ax_u32 chunk = 0; chunk < CHUNKS; ++chunk) {
    for (ax_u32 step = 0; step < CHUNK_STEPS; ++step) {
      value ^= value << 13;
      value ^= value >> 17;
      value ^= value << 5;
    }
    struct progress message = {worker->index, chunk + 1, value};
    status = aspex::queue<progress>(work->updates).put(message, 1024);
    if (!status)
      status = aspex::events(work->events).set(DATA_READY, 128);
    if (!status)
      status = work->sync.threads->sleep(work->sync.context, 1);
    if (status)
      return status;
  }
  return AX_OK;
}
static void number(char text[18], ax_u32 current) {
  char reverse[10];
  ax_u32 count = 0, used = 0;
  do {
    reverse[count++] = (char)('0' + current % 10u);
    current /= 10u;
  } while (current);
  while (count)
    text[used++] = reverse[--count];
  text[used++] = ' ';
  text[used++] = '/';
  text[used++] = ' ';
  text[used++] = '1';
  text[used++] = '2';
  text[used++] = '8';
  text[used] = 0;
}
static ax_status frame(struct axui* ui, const ax_u32 completed[2], int finished, int cancelled) {
  char count[18];
  axui_begin(ui, axui_label(ui, "C++ background tasks", "C++ 后台任务"));
  number(count, completed[0]);
  axui_row(ui, 21, axui_label(ui, "Worker 1", "任务一"), count, 0);
  axui_progress(ui, 38, completed[0], CHUNKS);
  number(count, completed[1]);
  axui_row(ui, 57, axui_label(ui, "Worker 2", "任务二"), count, 0);
  axui_progress(ui, 74, completed[1], CHUNKS);
  axui_text(ui, 5, 94, 246,
            finished ? axui_label(ui, cancelled ? "Cancelled" : "Completed",
                                  cancelled ? "已取消" : "已完成")
                     : axui_label(ui, "Keys remain responsive", "可随时取消"),
            AX_LCD_DARK);
  const char* labels[6] = {
      "", "", "", "", "", axui_label(ui, finished ? "Back" : "Cancel", finished ? "返回" : "取消")};
  axui_softkeys(ui, labels);
  if (ui->status)
    return ui->status;
  ax_status status = aspex_display_present(ui->api);
  return status == AX_E_UNAVAILABLE ? AX_OK : status;
}

static void keep_error(ax_status* first, ax_status status) {
  if (!*first && status)
    *first = status;
}
/* Bounded foreground teardown. On any failure the scope keeps the complete
 * argument owner and remaining native handles; Core's return barrier requests
 * Runtime stop, joins retired tasks, and only then releases buffers and code. */
static ax_status finish(const struct ax_api* api, struct calculation* work) {
  ax_status status = AX_OK;
  if (work->timer.stop.gate.mutex)
    keep_error(&status, aspex::timer(work->timer).stop(8));
  if (work->start.gate.mutex)
    keep_error(&status, aspex::semaphore(work->start).close(8));
  if (work->updates.gate.mutex)
    keep_error(&status, aspex::queue<progress>(work->updates).close(8));
  if (work->events.gate.mutex)
    keep_error(&status, aspex::events(work->events).close(8));
  if (status)
    return status;
  for (ax_u32 i = 0; i < 2; ++i) {
    if (!work->handles[i])
      continue;
    ax_i32 result;
    status = work->sync.threads->join(work->sync.context, work->handles[i], 256, &result);
    if (status)
      return status;
    work->handles[i] = 0;
  }
  if (work->timer.worker > 0) {
    ax_i32 result;
    status = aspex::timer(work->timer).join(256, result);
    if (status)
      return status;
  }
  if (work->timer.stop.gate.mutex)
    keep_error(&status, aspex::timer(work->timer).destroy());
  if (work->start.gate.mutex)
    keep_error(&status, aspex::semaphore(work->start).destroy());
  if (work->updates.gate.mutex)
    keep_error(&status, aspex::queue<progress>(work->updates).destroy());
  if (work->events.gate.mutex)
    keep_error(&status, aspex::events(work->events).destroy());
  if (status)
    return status;
  work->~calculation();
  return api->mem_free(api->context, work);
}

extern "C" int aspex_cpp_sync_example(void) {
  const struct ax_api* api = aspex_api();
  if (!api || !api->mem_alloc || !api->mem_free || !api->managed_surface || !api->key_wait)
    return AX_E_ARGUMENT;
  void* allocation = api->mem_alloc(api->context, sizeof(calculation));
  if (!allocation)
    return AX_E_RESOURCE;
  auto* work = new (allocation) calculation{};
  ax_status status = ax_sync_init(&work->sync, api);
  if (!status)
    status = aspex::semaphore(work->start).initialize(work->sync, 0, 2);
  if (!status)
    status = aspex::queue<progress>(work->updates).initialize(work->sync, work->storage);
  if (!status)
    status = aspex::events(work->events).initialize(work->sync);
  if (!status)
    status = aspex::timer(work->timer).initialize(work->sync);
  struct axui ui;
  ax_u32 completed[2] = {0, 0}, checksums[2] = {0, 0};
  if (!status) {
    void* surface = api->managed_surface(api->context);
    status = surface ? axui_init(&ui, api, surface) : AX_E_RESOURCE;
  }
  if (!status)
    status = frame(&ui, completed, 0, 0);
  for (ax_u32 i = 0; !status && i < 2; ++i) {
    work->workers[i] = worker{work, i};
    status = work->sync.threads->create(work->sync.context, calculate, &work->workers[i], 4096,
                                        &work->handles[i]);
  }
  if (!status)
    status =
        aspex::timer(work->timer).start(aspex::events(work->events), REFRESH_READY, 1, 4, 4096);
  if (!status)
    status = aspex::semaphore(work->start).give(2, 8);
  int cancelled = 0;
  ax_u32 timer_retries = 0;
  while (!status) {
    /* Establish producer retirement before testing an empty FIFO. A failed
     * queue try-lock while a producer is still running also reports BUSY. */
    for (ax_u32 i = 0; !status && i < 2; ++i) {
      if (!work->handles[i])
        continue;
      ax_i32 result;
      ax_status joined = work->sync.threads->join(work->sync.context, work->handles[i], 0, &result);
      if (!joined) {
        work->handles[i] = 0;
        status = result;
      } else if (joined != AX_E_BUSY)
        status = joined;
    }
    if (status)
      break;
    int empty = 0;
    /* Bounded drain keeps key input responsive even while both workers post. */
    for (ax_u32 i = 0; i < QUEUE_ITEMS; ++i) {
      struct progress message;
      status = aspex::queue<progress>(work->updates).get(message);
      if (status == AX_E_BUSY) {
        status = AX_OK;
        empty = 1;
        break;
      }
      if (status)
        break;
      if (message.worker > 1 || message.completed != completed[message.worker] + 1) {
        status = AX_E_IO;
        break;
      }
      completed[message.worker] = message.completed;
      checksums[message.worker] = message.checksum;
    }
    if (status || (empty && !work->handles[0] && !work->handles[1]))
      break;
    ax_i32 timer_result;
    ax_status joined = aspex::timer(work->timer).join(0, timer_result);
    if (!joined) {
      /* A contended event post can exhaust the notifier's short budget. The
       * completed join has released its task, so a bounded restart is safe.
       * Progress records remain in the FIFO; event bits are only hints. */
      if (timer_result == AX_E_BUSY && timer_retries++ < 8)
        status =
            aspex::timer(work->timer).start(aspex::events(work->events), REFRESH_READY, 1, 4, 4096);
      else
        status = timer_result ? timer_result : AX_E_IO;
      if (status)
        break;
    } else if (joined != AX_E_BUSY) {
      status = joined;
      break;
    }
    ax_u32 notifications;
    status =
        aspex::events(work->events).wait(DATA_READY | REFRESH_READY, false, true, 0, notifications);
    if (status == AX_E_BUSY)
      status = AX_OK;
    else if (!status && (notifications & REFRESH_READY))
      status = frame(&ui, completed, 0, 0);
    if (status)
      break;
    ax_u32 key = api->key_wait(20);
    if (key == AX_KEY_F6 || key == AX_KEY_ON_C) {
      cancelled = 1;
      break;
    }
  }
  if (!status && !cancelled &&
      (completed[0] != CHUNKS || completed[1] != CHUNKS || checksums[0] != 0xc69479f8u ||
       checksums[1] != 0xaa03e4b6u))
    status = AX_E_IO;
  ax_status cleaned = finish(api, work);
  if (status || cleaned)
    return status ? status : cleaned;
  status = frame(&ui, completed, 1, cancelled);
  if (status)
    return status;
  for (;;) {
    ax_u32 key = api->key_wait(100);
    if (key == AX_KEY_F6 || key == AX_KEY_ON_C)
      return AX_OK;
  }
}

#ifndef ASPEX_CPP_SYNC_NO_ENTRY
int main(void) {
  return aspex_cpp_sync_example();
}
#endif
