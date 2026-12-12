#include "stock_profile.h"
#include "ax_stock_boot_quiet.h"
#include "stock_boot_quiet_native.h"

struct task_shape {
  uint32_t address, entry, input, stack, bytes, priority, state, queue;
};
static const struct task_shape tasks[] = {
    {0x1bdccu, 0x2814du, 0x4154494du, 0x1be68u, 1024, 4, 3, 0},
    {0x181ccu, AX_STOCK(TIMER_THREAD_ENTRY), 0x18194u, 0x184e8u, 1300, 5, 5, 0x18194u},
    {0x18a34u, 0x26ed1u, 0x189fcu, 0x18b10u, 1024, 15, 5, 0x189fcu},
    {0x1d014u, 0x2aa79u, 0, 0x1cae8u, 512, 0, 5, 0x1cf40u},
    {0x1cf78u, 0x2ab91u, 0, 0x1cd08u, 512, 1, 5, 0x1cf08u},
    {0x1f3f8u, AX_STOCK(PMI_THREAD_ENTRY), 0, 0x1f164u, 512, 3, 5, 0x1f3c0u},
    {AX_STOCK(MAIN_THREAD), AX_STOCK(MAIN_THREAD_ENTRY), 0, 0xa460u, 28672, 20, 0, 0},
};
struct queue_shape {
  uint32_t words, capacity, start, end;
};
static const struct queue_shape queues[] = {
    {2, 80, 0x18268u, 0x184e8u}, {2, 8, 0x18ad0u, 0x18b10u}, {1, 8, 0x1d184u, 0x1d1a4u},
    {1, 8, 0x1cce8u, 0x1cd08u},  {4, 4, 0x1f364u, 0x1f3a4u},
};
static uint32_t nonzero(const uint32_t* words, uint32_t count) {
  uint32_t bits = 0;
  for (uint32_t i = 0; i < count; ++i)
    bits |= words[i];
  return bits;
}
int32_t ax_stock_boot_quiet_assess(const struct ax_stock_boot_snapshot* s) {
  if (!s)
    return AX_REMOVAL_E_ARGUMENT;
  if (s->manager || s->current != AX_STOCK(MAIN_THREAD) || s->execute != s->current ||
      s->head != 0x1bdccu || (s->count != 7 && s->count != 8) || s->worker_count != 1 ||
      s->worker_queue != 0x189fcu || s->msc_ready != 1 || s->mode || s->msc_pointer ||
      s->irq_flags || s->irq_slots[0] != AX_STOCK(DEFAULT_IRQ_HANDLER) || s->irq_slots[1] ||
      s->irq_slots[2] != AX_STOCK(DEFAULT_IRQ_HANDLER) || s->irq_slots[3] || nonzero(s->flags, 3) ||
      s->flags[3] != 0x44acu || s->flags[4] || nonzero(s->timers, 22) || nonzero(s->msc_task, 39) ||
      nonzero(s->completion, 27) || nonzero(s->power, 4))
    return AX_REMOVAL_E_CONFLICT;
  for (uint32_t i = 0; i < 13; ++i)
    if (s->event[i] != (i == 0 ? 1u : (i == 5 || i == 11) ? 255u : 0u))
      return AX_REMOVAL_E_CONFLICT;
  uint32_t found = 0, sdk = 0, dpc_waiting = 0;
  for (uint32_t i = 0; i < s->count; ++i) {
    const struct ax_stock_boot_task* node = &s->tasks[i];
    const uint32_t* w = node->words;
    uint32_t previous = s->tasks[i ? i - 1u : s->count - 1u].address;
    uint32_t next = s->tasks[i + 1u < s->count ? i + 1u : 0].address;
    if (w[0] != 0x54485244u || w[36] != next || w[37] != previous ||
        (i == 0 && node->address != s->head) || w[15])
      return AX_REMOVAL_E_CONFLICT;
    uint32_t selected = 7;
    for (uint32_t j = 0; j < 7; ++j)
      if (node->address == tasks[j].address)
        selected = j;
    if (selected == 7) {
      if (sdk || s->count != 8 || node->address < 0x30000u || node->address > 0x80000u - 156u ||
          (node->address & 3u) || w[18] != AX_STOCK(SDK_THREAD_ENTRY) ||
          w[19] != AX_STOCK(SDK_THREAD_INPUT) || (w[13] != 1 && w[13] != 2))
        return AX_REMOVAL_E_CONFLICT;
      sdk = node->address;
      continue;
    }
    const struct task_shape* expected = &tasks[selected];
    if ((found & (1u << selected)) || w[18] != expected->entry || w[19] != expected->input ||
        w[3] != expected->stack || w[4] != expected->stack + expected->bytes - 1u ||
        w[5] != expected->bytes || w[12] != expected->priority || w[16] != expected->priority)
      return AX_REMOVAL_E_CONFLICT;
    found |= 1u << selected;
    if (selected == 2 && s->count == 8 && w[13] == 4) {
      dpc_waiting = 1;
      continue;
    }
    if (w[13] != expected->state || w[28] != expected->queue ||
        (expected->queue && (w[29] != node->address || w[30] != node->address ||
                             w[20] != 0xffffffffu || w[27] != 0x27ffdu)))
      return AX_REMOVAL_E_CONFLICT;
  }
  if (found != 127u || (s->count == 8 && (!sdk || !dpc_waiting)))
    return AX_REMOVAL_E_CONFLICT;
  for (uint32_t i = 0; i < AX_STOCK_BOOT_QUEUES; ++i) {
    const uint32_t* q = s->queues[i];
    const struct queue_shape* shape = &queues[i];
    if (q[0] != 0x51554555u || q[2] != shape->words || q[3] != shape->capacity || q[4] ||
        q[5] != shape->capacity || q[6] != shape->start || q[7] != shape->end || q[8] != q[9] ||
        q[8] < shape->start || q[8] >= shape->end ||
        ((q[8] - shape->start) & (shape->words * 4u - 1u)))
      return AX_REMOVAL_E_CONFLICT;
    uint32_t waiting = !(i == 1 && dpc_waiting);
    if (q[10] != (waiting ? tasks[i + 1u].address : 0) || q[11] != waiting)
      return AX_REMOVAL_E_CONFLICT;
  }
  return sdk ? AX_REMOVAL_E_BUSY : AX_REMOVAL_OK;
}
static int32_t failed(struct ax_stock_boot_quiet* s, int32_t status) {
  if (!s->poisoned)
    s->first_status = status;
  s->poisoned = 1;
  s->busy = s->ready = 0;
  return status;
}
static int32_t capture(struct ax_stock_boot_quiet* s) {
  int32_t result = ax_sbq_capture(&s->snapshot);
  if (result)
    return AX_REMOVAL_E_IO;
  ++s->sequence;
  return ax_stock_boot_quiet_assess(&s->snapshot);
}
int32_t ax_stock_boot_quiet_begin(struct ax_stock_boot_quiet* s) {
  if (!s)
    return AX_REMOVAL_E_ARGUMENT;
  if (s->initialized || s->busy || s->poisoned || s->ready || s->waits || s->sequence)
    return AX_REMOVAL_E_RECOVERY;
  s->initialized = s->busy = 1;
  for (;;) {
    int32_t result = capture(s);
    if (!result) {
      s->ready = 1;
      s->busy = 0;
      return AX_REMOVAL_OK;
    }
    if (result != AX_REMOVAL_E_BUSY)
      return failed(s, result);
    if (s->waits == AX_STOCK_BOOT_WAIT_TICKS)
      return failed(s, AX_REMOVAL_E_BUSY);
    ++s->waits;
    if (ax_sbq_wait_one_tick())
      return failed(s, AX_REMOVAL_E_IO);
  }
}
int32_t ax_stock_boot_quiet_check(struct ax_stock_boot_quiet* s) {
  if (!s)
    return AX_REMOVAL_E_ARGUMENT;
  if (!s->initialized || !s->ready || s->busy || s->poisoned)
    return AX_REMOVAL_E_RECOVERY;
  s->busy = 1;
  int32_t result = capture(s);
  if (result)
    return failed(s, result);
  s->busy = 0;
  return AX_REMOVAL_OK;
}
