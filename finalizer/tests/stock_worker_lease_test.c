#include "ax_stock_worker_lease.h"
#include "stock_worker_native.h"
#include "stock_boot_fixture.h"
#include <assert.h>
#include <stdio.h>

static struct ax_stock_boot_snapshot current;
static uint32_t enters, leaves, samples, suspends, resumes, locked;
static uint32_t fail_sample, fail_suspend, fail_resume, wrong_effect;
static int32_t enter_error;
int32_t ax_sbq_capture(struct ax_stock_boot_snapshot* out) {
  (void)out;
  assert(0);
  return -1;
}
int32_t ax_sbq_wait_one_tick(void) {
  assert(0);
  return -1;
}
int32_t ax_swl_enter(uint32_t* saved) {
  assert(!locked);
  ++enters;
  if (enter_error)
    return enter_error;
  locked = 1;
  *saved = 0x13u;
  return 0;
}
void ax_swl_leave(uint32_t saved) {
  assert(locked && saved == 0x13u);
  locked = 0;
  ++leaves;
}
int32_t ax_swl_capture(struct ax_stock_boot_snapshot* out) {
  assert(locked);
  ++samples;
  if (samples == fail_sample)
    return -1;
  *out = current;
  return 0;
}
static struct ax_stock_boot_task* target(uint32_t address) {
  assert(address == 0x18a34u || address == 0x1f3f8u);
  for (uint32_t i = 0; i < current.count; ++i)
    if (current.tasks[i].address == address)
      return &current.tasks[i];
  assert(0);
  return NULL;
}
int32_t ax_swl_suspend(uint32_t address) {
  assert(locked && resumes == 0 && address == (suspends ? 0x1f3f8u : 0x18a34u));
  ++suspends;
  struct ax_stock_boot_task* task = target(address);
  assert(task->words[13] == 5 && task->words[14] == 0);
  if (suspends == fail_suspend)
    return -1;
  if (suspends != wrong_effect)
    task->words[14] = 1;
  return 0;
}
int32_t ax_swl_resume(uint32_t address) {
  assert(locked && address == (resumes ? 0x18a34u : 0x1f3f8u));
  ++resumes;
  struct ax_stock_boot_task* task = target(address);
  assert(task->words[13] == 5 && task->words[14] == 1);
  if (resumes == fail_resume)
    return 0; /* Original ready-thread resume has a different success code. */
  task->words[14] = 0;
  return 25;
}
static void setup(void) {
  current = boot_ready_fixture();
  enters = leaves = samples = suspends = resumes = locked = 0;
  fail_sample = fail_suspend = fail_resume = wrong_effect = 0;
  enter_error = 0;
}
static void poison(struct ax_stock_worker_lease* s) {
  uint32_t calls = enters + samples + suspends + resumes;
  assert(s->initialized && s->poisoned && !s->ready && !s->busy && !locked);
  assert(ax_stock_worker_acquire(s) == AX_REMOVAL_E_RECOVERY);
  assert(ax_stock_worker_check(s) == AX_REMOVAL_E_RECOVERY);
  assert(ax_stock_worker_release(s) == AX_REMOVAL_E_RECOVERY);
  assert(calls == enters + samples + suspends + resumes);
}
int main(void) {
  setup();
  struct ax_stock_worker_lease lease = {0};
  assert(!ax_stock_worker_acquire(&lease));
  assert(lease.owned == 3 && lease.attempted == 3 && lease.ready && samples == 3);
  assert(enters == 1 && leaves == 1 && suspends == 2 && !resumes);
  assert(!ax_stock_worker_check(&lease) && samples == 4);
  assert(!ax_stock_worker_release(&lease));
  assert(!lease.ready && !lease.owned && !lease.poisoned && samples == 7);
  assert(enters == 3 && leaves == 3 && resumes == 2);
  assert(ax_stock_worker_acquire(&lease) == AX_REMOVAL_E_RECOVERY);
  for (uint32_t i = 0; i < current.count; ++i)
    assert(!current.tasks[i].words[14]);
  for (uint32_t failure = 1; failure <= 3; ++failure) {
    setup();
    lease = (struct ax_stock_worker_lease){0};
    fail_sample = failure;
    assert(ax_stock_worker_acquire(&lease) == AX_REMOVAL_E_IO);
    assert(lease.owned == (failure == 1 ? 0u : failure == 2 ? 1u : 3u));
    assert(leaves == 1 && !resumes);
    poison(&lease);
  }
  for (uint32_t failure = 1; failure <= 2; ++failure) {
    setup();
    lease = (struct ax_stock_worker_lease){0};
    fail_suspend = failure;
    assert(ax_stock_worker_acquire(&lease) == AX_REMOVAL_E_IO);
    assert(lease.owned == (failure == 1 ? 0u : 1u));
    assert(lease.attempted == (failure == 1 ? 1u : 3u) && !resumes);
    poison(&lease);
    setup();
    lease = (struct ax_stock_worker_lease){0};
    wrong_effect = failure;
    assert(ax_stock_worker_acquire(&lease) == AX_REMOVAL_E_CONFLICT);
    assert(lease.owned == (failure == 1 ? 1u : 3u) && !resumes);
    poison(&lease);
  }
  setup();
  lease = (struct ax_stock_worker_lease){0};
  current.tasks[2].words[14] = 1; /* An existing suspension belongs to someone else. */
  assert(ax_stock_worker_acquire(&lease) == AX_REMOVAL_E_CONFLICT && !suspends);
  poison(&lease);
  setup();
  lease = (struct ax_stock_worker_lease){0};
  enter_error = -1;
  assert(ax_stock_worker_acquire(&lease) == AX_REMOVAL_E_IO && !leaves && !samples);
  poison(&lease);
  setup();
  lease = (struct ax_stock_worker_lease){0};
  assert(!ax_stock_worker_acquire(&lease));
  current.queues[1][4] = 1;
  assert(ax_stock_worker_check(&lease) == AX_REMOVAL_E_CONFLICT && !resumes);
  poison(&lease);
  /* Original queue send can deliver straight into a waiting DPC's stack.
   * Its queue still has zero pending words, but the delayed suspension is
   * consumed into state 3 and the receiver leaves the queue wait list. */
  for (uint32_t release = 0; release < 2; ++release) {
    setup();
    lease = (struct ax_stock_worker_lease){0};
    assert(!ax_stock_worker_acquire(&lease));
    struct ax_stock_boot_task* dpc = target(0x18a34u);
    dpc->words[13] = 3;
    dpc->words[14] = dpc->words[20] = dpc->words[27] = 0;
    current.queues[1][10] = current.queues[1][11] = 0;
    assert(!current.queues[1][4]);
    int32_t result = release ? ax_stock_worker_release(&lease) : ax_stock_worker_check(&lease);
    assert(result == AX_REMOVAL_E_CONFLICT && !resumes);
    assert(lease.owned == 3 && lease.attempted == 3 && lease.sequence == 4);
    assert(lease.snapshot.tasks[2].words[13] == 3 && enters == 2 && leaves == 2);
    poison(&lease);
  }
  setup();
  lease = (struct ax_stock_worker_lease){0};
  assert(!ax_stock_worker_acquire(&lease));
  current.tasks[5].words[13] = 3;
  assert(ax_stock_worker_release(&lease) == AX_REMOVAL_E_CONFLICT && !resumes);
  poison(&lease);
  for (uint32_t failure = 1; failure <= 2; ++failure) {
    setup();
    lease = (struct ax_stock_worker_lease){0};
    assert(!ax_stock_worker_acquire(&lease));
    fail_resume = failure;
    assert(ax_stock_worker_release(&lease) == AX_REMOVAL_E_IO);
    assert(lease.owned == (failure == 1 ? 3u : 1u));
    poison(&lease);
  }
  puts("Original worker lease ownership and failure retention passed");
  return 0;
}
