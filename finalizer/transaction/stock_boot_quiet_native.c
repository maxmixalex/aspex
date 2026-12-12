#include "stock_profile.h"
#include "stock_boot_quiet_native.h"

static uint32_t word(uint32_t address) {
  // NOLINTNEXTLINE(clang-analyzer-core.FixedAddressDereference,performance-no-int-to-ptr)
  return *(volatile const uint32_t*)(uintptr_t)address;
}
static void words(uint32_t* output, uint32_t address, uint32_t count) {
  for (uint32_t i = 0; i < count; ++i)
    output[i] = word(address + i * 4u);
}
int32_t ax_sbq_capture_locked(struct ax_stock_boot_snapshot* s) {
  if (!s)
    return -1;
  s->head = word(0x1bb94u);
  s->count = word(0x1bb7cu);
  s->current = word(0x1bb90u);
  s->execute = word(0x1bb8cu);
  s->manager = word(0x91a4u);
  if (!s->count || s->count > AX_STOCK_BOOT_TASKS)
    return -1;
  uint32_t address = s->head;
  for (uint32_t i = 0; i < s->count; ++i) {
    if (address < 0x1000u || address > 0x80000u - 156u || (address & 3u))
      return -1;
    for (uint32_t j = 0; j < i; ++j)
      if (s->tasks[j].address == address)
        return -1;
    s->tasks[i].address = address;
    words(s->tasks[i].words, address, 39);
    address = s->tasks[i].words[36];
  }
  if (address != s->head)
    return -1;
  s->worker_count = word(0x1c3acu);
  s->worker_queue = word(0x1c3b0u);
  s->msc_ready = word(0x193a8u);
  s->mode = word(0x11488u);
  s->msc_pointer = word(0x1abd4u);
  s->irq_flags = (word(0x1c3c4u) >> 24) | (word(0x1c3c8u) & 255u) << 8;
  words(s->irq_slots, 0x1c454u, 4);
  words(s->flags, 0x1abc0u, 5);
  words(s->timers, 0x114e0u, 22);
  words(s->msc_task, 0x1afe0u, 39);
  words(s->completion, 0x1fcd4u, 27);
  words(s->power, 0x1b0b8u, 2);
  words(s->power + 2, 0x22494u, 2);
  words(s->event, 0x1fca0u, 13);
  static const uint32_t addresses[] = {0x18194u, 0x189fcu, 0x1cf40u, 0x1cf08u, 0x1f3c0u};
  for (uint32_t i = 0; i < AX_STOCK_BOOT_QUEUES; ++i)
    words(s->queues[i], addresses[i], 14);
  return 0;
}
int32_t ax_sbq_capture(struct ax_stock_boot_snapshot* s) {
  if (!s)
    return -1;
  uint32_t saved = ((uint32_t (*)(void))AX_STOCK(CRITICAL_ENTER))();
  __asm__ volatile("" ::: "memory");
  int32_t result = -1;
  if ((saved & 31u) == 19u && !(saved & 128u))
    result = ax_sbq_capture_locked(s);
  __asm__ volatile("" ::: "memory");
  ((void (*)(uint32_t))AX_STOCK(CRITICAL_LEAVE))(saved);
  return result;
}
int32_t ax_sbq_wait_one_tick(void) {
  return ((int32_t (*)(uint32_t))AX_STOCK(SLEEP_TICKS))(1);
}
