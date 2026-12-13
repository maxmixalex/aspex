/* SPDX-License-Identifier: MIT. Workers use only the scoped thread table. */
#include "aspex_threads.h"
#include "aspex_display.h"
#include "aspex_sdk.h"
#include "ax_ui.h"

#define CHUNKS 128u
#define CHUNK_STEPS 8192u
struct calculation;
struct worker {
  struct calculation* shared;
  ax_u32 index, chunks, checksum;
};
struct calculation {
  const struct ax_threads_api* threads;
  void* context;
  ax_i32 mutex;
  ax_u32 cancel;
  struct worker workers[2];
};

static ax_status lock(struct calculation* work) {
  for (;;) {
    ax_u32 stop = 0;
    ax_status status = work->threads->stop_requested(work->context, &stop);
    if (status || stop)
      return status ? status : AX_E_CANCELLED;
    status = work->threads->mutex_lock(work->context, work->mutex, 1);
    if (status != AX_E_BUSY)
      return status;
  }
}
static ax_i32 calculate(void* argument) {
  struct worker* worker = argument;
  struct calculation* work = worker->shared;
  ax_u32 value = 0x13579bdfu + worker->index;
  for (ax_u32 chunk = 0; chunk < CHUNKS; ++chunk) {
    ax_status status = lock(work);
    if (status)
      return status;
    ax_u32 cancel = work->cancel;
    status = work->threads->mutex_unlock(work->context, work->mutex);
    if (status || cancel)
      return status ? status : AX_E_CANCELLED;
    for (ax_u32 step = 0; step < CHUNK_STEPS; ++step) {
      value ^= value << 13;
      value ^= value >> 17;
      value ^= value << 5;
    }
    status = lock(work);
    if (status)
      return status;
    worker->checksum = value;
    worker->chunks = chunk + 1;
    status = work->threads->mutex_unlock(work->context, work->mutex);
    if (!status)
      status = work->threads->sleep(work->context, 1);
    if (status)
      return status;
  }
  return AX_OK;
}
static void progress_number(char text[18], ax_u32 current) {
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
static ax_status frame(struct axui* ui, const ax_u32 completed[2], int cancelling, int finished) {
  char count[18];
  axui_begin(ui, axui_label(ui, "Background calculation", "后台计算"));
  progress_number(count, completed[0]);
  axui_row(ui, 21, axui_label(ui, "Worker 1", "任务一"), count, 0);
  axui_progress(ui, 38, completed[0], CHUNKS);
  progress_number(count, completed[1]);
  axui_row(ui, 57, axui_label(ui, "Worker 2", "任务二"), count, 0);
  axui_progress(ui, 74, completed[1], CHUNKS);
  axui_text(ui, 5, 94, 246,
            finished ? axui_label(ui, cancelling ? "Cancelled" : "Completed",
                                  cancelling ? "已取消" : "已完成")
                     : axui_label(ui, cancelling ? "Stopping workers..." : "Keys remain responsive",
                                  cancelling ? "正在停止任务" : "可随时取消"),
            AX_LCD_DARK);
  const char* labels[6] = {
      "", "", "", "", "", axui_label(ui, finished ? "Back" : "Cancel", finished ? "返回" : "取消")};
  axui_softkeys(ui, labels);
  if (ui->status)
    return ui->status;
  ax_status status = aspex_display_present(ui->api);
  return status == AX_E_UNAVAILABLE ? AX_OK : status;
}
int main(void) {
  const struct ax_api* api = aspex_api();
  if (!api || !api->mem_alloc || !api->mem_free || !api->managed_surface || !api->managed_redraw ||
      !api->key_wait)
    return AX_E_ARGUMENT;
  struct ax_service service;
  service.size = sizeof(service);
  ax_status status = aspex_query_service(api, AX_SERVICE_THREADS, AX_THREADS_VERSION, &service);
  if (status)
    return status;
  if (!service.table || service.table_bytes < sizeof(struct ax_threads_api))
    return AX_E_ABI;
  struct calculation* work = api->mem_alloc(api->context, sizeof(*work));
  if (!work)
    return AX_E_RESOURCE;
  work->threads = service.table;
  work->context = service.context;
  work->cancel = 0;
  work->mutex = 0;
  for (ax_u32 i = 0; i < 2; ++i) {
    work->workers[i].shared = work;
    work->workers[i].index = i;
    work->workers[i].chunks = 0;
    work->workers[i].checksum = 0;
  }
  status = work->threads->mutex_create(work->context, &work->mutex);
  if (status)
    return status;
  struct axui ui;
  void* surface = api->managed_surface(api->context);
  if (!surface)
    return AX_E_RESOURCE;
  status = axui_init(&ui, api, surface);
  if (status)
    return status;
  ax_i32 handles[2], returned[2] = {0, 0};
  ax_u32 joined[2] = {0, 0}, completed[2] = {0, 0};
  for (ax_u32 i = 0; i < 2; ++i) {
    status = work->threads->create(work->context, calculate, &work->workers[i], 4096, &handles[i]);
    if (status)
      return status;
  }
  int cancelling = 0;
  for (;;) {
    status = lock(work);
    if (status)
      return status;
    for (ax_u32 i = 0; i < 2; ++i)
      completed[i] = work->workers[i].chunks;
    status = work->threads->mutex_unlock(work->context, work->mutex);
    if (status)
      return status;
    for (ax_u32 i = 0; i < 2; ++i) {
      if (joined[i])
        continue;
      status = work->threads->join(work->context, handles[i], 0, &returned[i]);
      if (status == AX_OK)
        joined[i] = 1;
      else if (status != AX_E_BUSY)
        return status;
    }
    if (joined[0] && joined[1])
      break;
    status = frame(&ui, completed, cancelling, 0);
    if (status)
      return status;
    ax_u32 key = api->key_wait(20);
    if (key == AX_KEY_F6 || key == AX_KEY_ON_C) {
      status = lock(work);
      if (status)
        return status;
      work->cancel = 1;
      cancelling = 1;
      status = work->threads->mutex_unlock(work->context, work->mutex);
      if (status)
        return status;
    }
  }
  /* Both joins consumed retired original tasks; no callback can use work. */
  completed[0] = work->workers[0].chunks;
  completed[1] = work->workers[1].chunks;
  const ax_u32 expected[2] = {0xc69479f8u, 0xaa03e4b6u};
  for (ax_u32 i = 0; i < 2; ++i) {
    if (returned[i] && !(cancelling && returned[i] == AX_E_CANCELLED))
      return returned[i];
    if ((!cancelling && completed[i] != CHUNKS) ||
        (completed[i] == CHUNKS && work->workers[i].checksum != expected[i]))
      return AX_E_IO;
  }
  status = work->threads->mutex_destroy(work->context, work->mutex);
  if (status)
    return status;
  status = api->mem_free(api->context, work);
  if (status)
    return status;
  status = frame(&ui, completed, cancelling, 1);
  if (status)
    return status;
  for (;;) {
    ax_u32 key = api->key_wait(100);
    if (key == AX_KEY_F6 || key == AX_KEY_ON_C)
      break;
  }
  return api->managed_redraw(api->context);
}
