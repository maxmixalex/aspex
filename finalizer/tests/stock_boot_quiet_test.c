#include "ax_stock_boot_quiet.h"
#include "stock_boot_quiet_native.h"
#include "stock_boot_fixture.h"
#include <assert.h>
#include <stdio.h>

static struct ax_stock_boot_snapshot ready, pending, actual;
static uint32_t calls, sleeps, settle_after;
static int32_t capture_error, sleep_error;
int32_t ax_sbq_capture(struct ax_stock_boot_snapshot* out) {
  ++calls;
  *out = sleeps >= settle_after ? actual : pending;
  return capture_error;
}
int32_t ax_sbq_wait_one_tick(void) {
  ++sleeps;
  return sleep_error;
}
static void links(struct ax_stock_boot_snapshot* s) {
  for (uint32_t i = 0; i < s->count; ++i) {
    s->tasks[i].words[36] = s->tasks[(i + 1u) % s->count].address;
    s->tasks[i].words[37] = s->tasks[(i + s->count - 1u) % s->count].address;
  }
}
static void fixture(void) {
  ready = boot_ready_fixture();
  pending = ready;
  pending.count = 8;
  pending.tasks[7].address = 0x35010u;
  pending.tasks[7].words[0] = 0x54485244u;
  pending.tasks[7].words[18] = 0xf4847u;
  pending.tasks[7].words[19] = 0xf7f88u;
  pending.tasks[7].words[13] = 1;
  pending.tasks[2].words[13] = 4;
  pending.queues[1][10] = pending.queues[1][11] = 0;
  links(&pending);
  actual = ready;
  calls = sleeps = settle_after = 0;
  capture_error = sleep_error = 0;
}
static void rejection(uint32_t* at) {
  uint32_t previous = *at;
  *at ^= 1u;
  assert(ax_stock_boot_quiet_assess(&actual) == AX_REMOVAL_E_CONFLICT);
  *at = previous;
}
int main(void) {
  fixture();
  assert(!ax_stock_boot_quiet_assess(&ready));
  assert(ax_stock_boot_quiet_assess(&pending) == AX_REMOVAL_E_BUSY);
  uint32_t* rejected[] = {&actual.head,         &actual.count,     &actual.current,
                          &actual.execute,      &actual.manager,   &actual.worker_count,
                          &actual.worker_queue, &actual.msc_ready, &actual.mode,
                          &actual.msc_pointer,  &actual.irq_flags};
  for (uint32_t i = 0; i < sizeof(rejected) / sizeof(rejected[0]); ++i)
    rejection(rejected[i]);
  for (uint32_t i = 0; i < 4; ++i) {
    rejection(&actual.irq_slots[i]);
    rejection(&actual.power[i]);
  }
  for (uint32_t i = 0; i < 5; ++i)
    rejection(&actual.flags[i]);
  for (uint32_t i = 0; i < 22; ++i)
    rejection(&actual.timers[i]);
  for (uint32_t i = 0; i < 39; ++i)
    rejection(&actual.msc_task[i]);
  for (uint32_t i = 0; i < 27; ++i)
    rejection(&actual.completion[i]);
  for (uint32_t i = 0; i < 13; ++i)
    rejection(&actual.event[i]);
  static const uint32_t fields[] = {0, 3, 4, 5, 12, 13, 15, 16, 18, 19, 28, 36, 37};
  for (uint32_t i = 0; i < 7; ++i) {
    rejection(&actual.tasks[i].address);
    for (uint32_t j = 0; j < sizeof(fields) / sizeof(fields[0]); ++j)
      rejection(&actual.tasks[i].words[fields[j]]);
  }
  for (uint32_t i = 0; i < 5; ++i) {
    for (uint32_t field = 2; field <= 11; ++field)
      rejection(&actual.queues[i][field]);
    rejection(&actual.queues[i][0]);
  }
  /* An empty queue with a dequeued callback is never READY. */
  actual.tasks[2].words[13] = 4;
  actual.queues[1][10] = actual.queues[1][11] = 0;
  assert(ax_stock_boot_quiet_assess(&actual) == AX_REMOVAL_E_CONFLICT);
  fixture();
  struct ax_stock_boot_quiet s = {0};
  settle_after = 3;
  assert(!ax_stock_boot_quiet_begin(&s));
  assert(s.ready && !s.poisoned && s.waits == 3 && calls == 4 && sleeps == 3);
  assert(!ax_stock_boot_quiet_check(&s) && s.sequence == 5);
  actual.completion[4] = 0x3b661du;
  assert(ax_stock_boot_quiet_check(&s) == AX_REMOVAL_E_CONFLICT);
  assert(s.poisoned && !s.ready && s.first_status == AX_REMOVAL_E_CONFLICT);
  actual = ready;
  assert(ax_stock_boot_quiet_check(&s) == AX_REMOVAL_E_RECOVERY);
  assert(ax_stock_boot_quiet_begin(&s) == AX_REMOVAL_E_RECOVERY);
  fixture();
  s = (struct ax_stock_boot_quiet){0};
  settle_after = 100;
  assert(ax_stock_boot_quiet_begin(&s) == AX_REMOVAL_E_BUSY);
  assert(s.poisoned && s.waits == 32 && sleeps == 32 && calls == 33);
  fixture();
  s = (struct ax_stock_boot_quiet){0};
  settle_after = 3;
  sleep_error = -1;
  assert(ax_stock_boot_quiet_begin(&s) == AX_REMOVAL_E_IO && s.poisoned && sleeps == 1);
  fixture();
  s = (struct ax_stock_boot_quiet){0};
  capture_error = -1;
  assert(ax_stock_boot_quiet_begin(&s) == AX_REMOVAL_E_IO && s.poisoned && !sleeps);
  puts("Original boot queue retirement fixture passed");
  return 0;
}
