/* SPDX-License-Identifier: MIT */
#include "ax_sync.h"
#include <stdint.h>

static int valid(const struct ax_sync_gate* gate) {
  return gate && gate->sync && gate->sync->threads && gate->sync->context && gate->mutex > 0;
}
ax_status ax_sync_init(struct ax_sync* sync, const struct ax_api* api) {
  if (!sync)
    return AX_E_ARGUMENT;
  struct ax_service service;
  service.size = sizeof(service);
  service.id = service.version = service.flags = service.table_bytes = 0;
  service.table = service.context = 0;
  ax_status status = aspex_query_service(api, AX_SERVICE_THREADS, AX_THREADS_VERSION, &service);
  if (status)
    return status;
  if (service.size < sizeof(service) || service.id != AX_SERVICE_THREADS ||
      service.version != AX_THREADS_VERSION || service.flags != AX_SERVICE_EXPERIMENTAL ||
      !service.table || !service.context || service.table_bytes < sizeof(struct ax_threads_api))
    return AX_E_ABI;
  const struct ax_threads_api* threads = service.table;
  if (threads->size < sizeof(*threads) || !threads->create || !threads->join || !threads->sleep ||
      !threads->stop_requested || !threads->mutex_create || !threads->mutex_destroy ||
      !threads->mutex_lock || !threads->mutex_unlock)
    return AX_E_ABI;
  *sync = (struct ax_sync){threads, service.context};
  return AX_OK;
}
static ax_status gate_init(struct ax_sync_gate* gate, const struct ax_sync* sync) {
  if (!gate || !sync || !sync->threads || !sync->context)
    return AX_E_ARGUMENT;
  ax_i32 mutex = 0;
  ax_status status = sync->threads->mutex_create(sync->context, &mutex);
  if (!status)
    *gate = (struct ax_sync_gate){sync, mutex, 0};
  return status;
}
static ax_status pause_wait(const struct ax_sync* sync, ax_u32* remaining) {
  if (!*remaining)
    return AX_E_BUSY;
  --*remaining;
  return sync->threads->sleep(sync->context, 1);
}
typedef ax_status (*attempt)(void*, void*);
static ax_status operate(struct ax_sync_gate* gate, ax_u32 ticks, attempt action, void* argument,
                         int closing) {
  if (!valid(gate))
    return AX_E_HANDLE;
  if (ticks == UINT32_MAX)
    return AX_E_ARGUMENT;
  const struct ax_sync* sync = gate->sync;
  for (;;) {
    ax_u32 stop = 0;
    ax_status status = sync->threads->stop_requested(sync->context, &stop);
    if (status || stop)
      return status ? status : AX_E_CANCELLED;
    status = sync->threads->mutex_lock(sync->context, gate->mutex, 0);
    if (!status) {
      status = gate->closed && !closing ? AX_E_CANCELLED : action(gate, argument);
      ax_status unlocked = sync->threads->mutex_unlock(sync->context, gate->mutex);
      if (unlocked)
        return unlocked;
    }
    if (status != AX_E_BUSY)
      return status;
    status = pause_wait(sync, &ticks);
    if (status)
      return status;
  }
}
static ax_status close_gate(void* object, void* unused) {
  (void)unused;
  ((struct ax_sync_gate*)object)->closed = 1;
  return AX_OK;
}
static ax_status gate_close(struct ax_sync_gate* gate, ax_u32 ticks) {
  return operate(gate, ticks, close_gate, 0, 1);
}
static ax_status gate_destroy(struct ax_sync_gate* gate) {
  if (!valid(gate))
    return AX_E_HANDLE;
  ax_status status = gate->sync->threads->mutex_destroy(gate->sync->context, gate->mutex);
  if (!status)
    *gate = (struct ax_sync_gate){0};
  return status;
}

ax_status ax_sync_semaphore_init(struct ax_sync_semaphore* semaphore, const struct ax_sync* sync,
                                 ax_u32 initial, ax_u32 limit) {
  if (!semaphore || !limit || initial > limit)
    return AX_E_ARGUMENT;
  struct ax_sync_gate gate;
  ax_status status = gate_init(&gate, sync);
  if (!status)
    *semaphore = (struct ax_sync_semaphore){gate, initial, limit};
  return status;
}
static ax_status take(void* object, void* argument) {
  struct ax_sync_semaphore* semaphore = object;
  ax_u32 amount = *(ax_u32*)argument;
  if (semaphore->count < amount)
    return AX_E_BUSY;
  semaphore->count -= amount;
  return AX_OK;
}
static ax_status give(void* object, void* argument) {
  struct ax_sync_semaphore* semaphore = object;
  ax_u32 amount = *(ax_u32*)argument;
  if (amount > semaphore->limit - semaphore->count)
    return AX_E_RANGE;
  semaphore->count += amount;
  return AX_OK;
}
ax_status ax_sync_semaphore_take(struct ax_sync_semaphore* semaphore, ax_u32 amount, ax_u32 ticks) {
  if (!semaphore || !amount || amount > semaphore->limit)
    return AX_E_ARGUMENT;
  return operate(&semaphore->gate, ticks, take, &amount, 0);
}
ax_status ax_sync_semaphore_give(struct ax_sync_semaphore* semaphore, ax_u32 amount, ax_u32 ticks) {
  if (!semaphore || !amount || amount > semaphore->limit)
    return AX_E_ARGUMENT;
  return operate(&semaphore->gate, ticks, give, &amount, 0);
}
ax_status ax_sync_semaphore_close(struct ax_sync_semaphore* semaphore, ax_u32 ticks) {
  return gate_close(semaphore ? &semaphore->gate : 0, ticks);
}
ax_status ax_sync_semaphore_destroy(struct ax_sync_semaphore* semaphore) {
  return gate_destroy(semaphore ? &semaphore->gate : 0);
}

ax_status ax_sync_queue_init(struct ax_sync_queue* queue, const struct ax_sync* sync, void* storage,
                             ax_u32 bytes, ax_u32 capacity, ax_u32 item_bytes) {
  if (!queue || !storage || !capacity || !item_bytes)
    return AX_E_ARGUMENT;
  if (capacity > UINT32_MAX / item_bytes || capacity * item_bytes > bytes)
    return AX_E_RANGE;
  struct ax_sync_gate gate;
  ax_status status = gate_init(&gate, sync);
  if (!status)
    *queue = (struct ax_sync_queue){gate, storage, item_bytes, capacity, 0, 0};
  return status;
}
static void copy_item(ax_u8* destination, const ax_u8* source, ax_u32 bytes) {
  for (ax_u32 i = 0; i < bytes; ++i)
    destination[i] = source[i];
}
static ax_status put(void* object, void* argument) {
  struct ax_sync_queue* queue = object;
  if (queue->count == queue->capacity)
    return AX_E_BUSY;
  /* Addition without overflow even when capacity is near UINT32_MAX. */
  ax_u32 tail = queue->count < queue->capacity - queue->head
                    ? queue->head + queue->count
                    : queue->count - (queue->capacity - queue->head);
  copy_item(queue->storage + tail * queue->item_bytes, argument, queue->item_bytes);
  ++queue->count;
  return AX_OK;
}
static ax_status get(void* object, void* argument) {
  struct ax_sync_queue* queue = object;
  if (!queue->count)
    return AX_E_BUSY;
  copy_item(argument, queue->storage + queue->head * queue->item_bytes, queue->item_bytes);
  queue->head = queue->head == queue->capacity - 1u ? 0 : queue->head + 1u;
  --queue->count;
  return AX_OK;
}
ax_status ax_sync_queue_put(struct ax_sync_queue* queue, const void* item, ax_u32 ticks) {
  if (!item)
    return AX_E_ARGUMENT;
  return operate(queue ? &queue->gate : 0, ticks, put, (void*)item, 0);
}
ax_status ax_sync_queue_get(struct ax_sync_queue* queue, void* item, ax_u32 ticks) {
  if (!item)
    return AX_E_ARGUMENT;
  return operate(queue ? &queue->gate : 0, ticks, get, item, 0);
}
ax_status ax_sync_queue_close(struct ax_sync_queue* queue, ax_u32 ticks) {
  return gate_close(queue ? &queue->gate : 0, ticks);
}
ax_status ax_sync_queue_destroy(struct ax_sync_queue* queue) {
  return gate_destroy(queue ? &queue->gate : 0);
}

ax_status ax_sync_events_init(struct ax_sync_events* events, const struct ax_sync* sync,
                              ax_u32 initial) {
  if (!events)
    return AX_E_ARGUMENT;
  struct ax_sync_gate gate;
  ax_status status = gate_init(&gate, sync);
  if (!status)
    *events = (struct ax_sync_events){gate, initial};
  return status;
}
struct bits_request {
  ax_u32 bits, all, consume, observed;
};
static ax_status set_bits(void* object, void* argument) {
  ((struct ax_sync_events*)object)->bits |= *(ax_u32*)argument;
  return AX_OK;
}
static ax_status clear_bits(void* object, void* argument) {
  ((struct ax_sync_events*)object)->bits &= ~*(ax_u32*)argument;
  return AX_OK;
}
static ax_status test_bits(void* object, void* argument) {
  struct ax_sync_events* events = object;
  struct bits_request* request = argument;
  ax_u32 observed = events->bits & request->bits;
  if (request->all ? observed != request->bits : !observed)
    return AX_E_BUSY;
  request->observed = observed;
  if (request->consume)
    events->bits &= ~observed;
  return AX_OK;
}
ax_status ax_sync_events_set(struct ax_sync_events* events, ax_u32 bits, ax_u32 ticks) {
  if (!bits)
    return AX_E_ARGUMENT;
  return operate(events ? &events->gate : 0, ticks, set_bits, &bits, 0);
}
ax_status ax_sync_events_clear(struct ax_sync_events* events, ax_u32 bits, ax_u32 ticks) {
  if (!bits)
    return AX_E_ARGUMENT;
  return operate(events ? &events->gate : 0, ticks, clear_bits, &bits, 0);
}
ax_status ax_sync_events_wait(struct ax_sync_events* events, ax_u32 mask, ax_u32 all,
                              ax_u32 consume, ax_u32 ticks, ax_u32* output) {
  if (!mask || all > 1 || consume > 1 || !output)
    return AX_E_ARGUMENT;
  struct bits_request request = {mask, all, consume, 0};
  ax_status status = operate(events ? &events->gate : 0, ticks, test_bits, &request, 0);
  if (!status)
    *output = request.observed;
  return status;
}
ax_status ax_sync_events_close(struct ax_sync_events* events, ax_u32 ticks) {
  return gate_close(events ? &events->gate : 0, ticks);
}
ax_status ax_sync_events_destroy(struct ax_sync_events* events) {
  return gate_destroy(events ? &events->gate : 0);
}

static ax_i32 timer_worker(void* argument) {
  struct ax_sync_timer* timer = argument;
  ax_u32 delay = timer->first_ticks;
  for (;;) {
    ax_u32 observed;
    ax_status status = ax_sync_events_wait(&timer->stop, 1, 0, 0, delay, &observed);
    if (status != AX_E_BUSY)
      return status;
    status = ax_sync_events_set(timer->destination, timer->bits, 1);
    if (status || !timer->period_ticks)
      return status;
    delay = timer->period_ticks;
  }
}
ax_status ax_sync_timer_init(struct ax_sync_timer* timer, const struct ax_sync* sync) {
  if (!timer)
    return AX_E_ARGUMENT;
  struct ax_sync_events stop;
  ax_status status = ax_sync_events_init(&stop, sync, 0);
  if (!status) {
    timer->stop = stop;
    timer->destination = 0;
    timer->worker = 0;
    timer->bits = timer->first_ticks = timer->period_ticks = 0;
  }
  return status;
}
ax_status ax_sync_timer_start(struct ax_sync_timer* timer, struct ax_sync_events* destination,
                              ax_u32 bits, ax_u32 first, ax_u32 period, ax_u32 stack_bytes) {
  if (!timer || !destination || destination == &timer->stop || !bits || !first ||
      first == UINT32_MAX || period == UINT32_MAX || stack_bytes < AX_THREAD_MIN_STACK ||
      (stack_bytes & 7u))
    return AX_E_ARGUMENT;
  if (!valid(&timer->stop.gate) || !valid(&destination->gate) ||
      timer->stop.gate.sync != destination->gate.sync)
    return AX_E_HANDLE;
  if (timer->worker)
    return AX_E_BUSY;
  ax_status status = ax_sync_events_clear(&timer->stop, UINT32_MAX, 0);
  if (status)
    return status;
  timer->destination = destination;
  timer->bits = bits;
  timer->first_ticks = first;
  timer->period_ticks = period;
  const struct ax_sync* sync = timer->stop.gate.sync;
  /* Failed native resume can retain an unobservable original task. Do not
   * reuse its argument until native mutex destruction proves all tasks gone. */
  timer->worker = -1;
  ax_i32 handle = 0;
  status = sync->threads->create(sync->context, timer_worker, timer, stack_bytes, &handle);
  if (!status)
    timer->worker = handle;
  return status;
}
ax_status ax_sync_timer_stop(struct ax_sync_timer* timer, ax_u32 ticks) {
  if (!timer)
    return AX_E_ARGUMENT;
  return ax_sync_events_set(&timer->stop, 1, ticks);
}
ax_status ax_sync_timer_join(struct ax_sync_timer* timer, ax_u32 ticks, ax_i32* result) {
  if (!timer || !result || ticks == UINT32_MAX)
    return AX_E_ARGUMENT;
  if (!valid(&timer->stop.gate) || timer->worker <= 0)
    return AX_E_HANDLE;
  const struct ax_sync* sync = timer->stop.gate.sync;
  ax_status status = sync->threads->join(sync->context, timer->worker, ticks, result);
  if (!status)
    timer->worker = 0;
  return status;
}
ax_status ax_sync_timer_destroy(struct ax_sync_timer* timer) {
  if (!timer)
    return AX_E_ARGUMENT;
  if (timer->worker > 0)
    return AX_E_BUSY;
  ax_status status = ax_sync_events_destroy(&timer->stop);
  if (!status)
    timer->worker = 0;
  return status;
}
