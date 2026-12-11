#include "ax_stock_worker_continuity.h"
#include "stock_boot_fixture.h"
#include "stock_continuity_native.h"
#include "stock_worker_native.h"
#include <assert.h>
#include <stdio.h>

static struct ax_stock_continuity_snapshot current;
static struct ax_stock_worker_continuity* active;
static uint32_t locked, captures, suspends, resumes, waits, drain_after;
static uint32_t bad_capture, bad_suspend, bad_resume, bad_wait;
static struct ax_stock_journal journal;

static void drained(void) {
  for (uint32_t i = 17; i < 62; ++i)
    current.cache[i] = 0;
  current.cache[62] = current.cache[63] = current.cache[64] = 1;
  current.cache[76] = current.cache[77] = UINT32_MAX;
  current.cache[73] = 0;
}
static void retired(void) {
  current.cache[17] = 0x800u;
  current.cache[18] = 0x35100u;
  current.cache[19] = 0x60000u;
  current.cache[20] = 30;
  current.cache[21] = 0x350e8u;
  current.cache[62] = current.cache[63] = current.cache[64] = 2;
  current.cache[76] = 1;
  current.cache[73] = 0x1bd4cu;
  struct ax_stock_cache_allocation* a = &current.allocations[1];
  a->address = 0x1d26cu;
  a->words[2] = a->block_pool = 0x1dc44u;
  a->words[4] = 0x35000u;
  a->words[7] = 1;
  a->words[8] = 0x11u;
  a->pool[0] = 0x42595445u;
  a->block_start = 0x350d8u;
  a->block_end = 0x35908u;
}
static void delivered(void) {
  uint32_t* d = current.boot.tasks[2].words;
  d[13] = 3;
  d[14] = d[20] = d[27] = 0;
  current.boot.queues[1][10] = current.boot.queues[1][11] = 0;
  current.delivered[0] = 0xef339u;
  current.delivered[1] = 0;
  current.dpc_stack[244] = 0xef339u;
  current.dpc_stack[245] = 0;
  current.cache[77] = 1;
  current.cache[73] = 0;
}
static void setup(void) {
  current = (struct ax_stock_continuity_snapshot){0};
  current.boot = boot_ready_fixture();
  current.boot.tasks[2].words[1] = 16;
  current.boot.tasks[2].words[2] = 0x18e88u;
  current.boot.tasks[2].words[32] = 0x18ee0u;
  current.cache[0] = 1;
  current.cache[1] = 0x4d555445u;
  current.cache[12] = 0x19cu;
  current.cache[13] = 0x1fda0u;
  current.cache[65] = 0x4154494du;
  current.cache[69] = 0x24f29u;
  current.fs_pointer = 0x1f84cu;
  current.fs_mutex[0] = current.nand_mutex[0] = current.heap_mutex[0] = 0x4d555445u;
  current.arena[0] = 0x3b000u;
  current.arena[1] = 0x59000u;
  drained();
  locked = captures = suspends = resumes = waits = drain_after = 0;
  bad_capture = bad_suspend = bad_resume = bad_wait = 0;
  journal = (struct ax_stock_journal){0};
  journal.initialized = journal.owner.initialized = 1;
  journal.thread = 0xa3c4u;
}
int32_t ax_swl_enter(uint32_t* saved) {
  assert(!locked);
  locked = 1;
  *saved = 0x13u;
  return 0;
}
void ax_swl_leave(uint32_t saved) {
  assert(locked && saved == 0x13u);
  locked = 0;
}
int32_t ax_swc_capture(struct ax_stock_continuity_snapshot* out) {
  assert(locked);
  if (++captures == bad_capture)
    return -1;
  *out = current;
  return 0;
}
int32_t ax_swl_suspend(uint32_t address) {
  assert(locked && address == ((active && active->power_live) || suspends ? 0x18a34u : 0x1f3f8u));
  if (++suspends == bad_suspend)
    return -1;
  current.boot.tasks[address == 0x18a34u ? 2 : 5].words[14] = 1;
  return 0;
}
int32_t ax_swl_resume(uint32_t address) {
  assert(address == (resumes ? 0x1f3f8u : 0x18a34u));
  assert(active && !active->ready && active->busy && active->release_attempted);
  if (++resumes == bad_resume)
    return -1;
  if (address == 0x1f3f8u) {
    assert(locked && current.boot.tasks[5].words[14] == 1 && current.cache[62] == 1);
    current.boot.tasks[5].words[14] = 0;
    return 25;
  }
  uint32_t* d = current.boot.tasks[2].words;
  if (d[13] == 5) {
    assert(locked && d[14] == 1);
    d[14] = 0;
    return 25;
  }
  assert(!locked && d[13] == 3 && !d[14] && (active->owned & 1u));
  ++d[1];
  d[13] = 5;
  d[20] = UINT32_MAX;
  d[27] = 0x27ffdu;
  current.boot.queues[1][4] = 0;
  current.boot.queues[1][5] = 8;
  current.boot.queues[1][9] = current.boot.queues[1][8];
  current.boot.queues[1][10] = 0x18a34u;
  current.boot.queues[1][11] = 1;
  current.cache[77] = UINT32_MAX;
  if (!drain_after)
    drained();
  else
    current.cache[73] = 0x1bd4cu;
  return 0;
}
int32_t ax_sbq_wait_one_tick(void) {
  assert(!locked && current.boot.tasks[5].words[14] == (active->power_live ? 0u : 1u) &&
         active->owned == (active->power_live ? 0u : 2u));
  if (++waits == bad_wait)
    return -1;
  if (waits == drain_after)
    drained();
  return 0;
}
static void acquire(struct ax_stock_worker_continuity* s) {
  *s = (struct ax_stock_worker_continuity){0};
  active = s;
  assert(!ax_stock_continuity_acquire(s));
  assert(s->owned == 3 && s->attempted == 3 && s->anchored && s->ready && !locked);
}
static void poison(struct ax_stock_worker_continuity* s) {
  uint32_t calls = captures + suspends + resumes + waits;
  assert(s->poisoned && !s->ready && !s->busy && !locked);
  assert(ax_stock_continuity_acquire(s) == AX_REMOVAL_E_RECOVERY);
  assert(ax_stock_continuity_check(s) == AX_REMOVAL_E_RECOVERY);
  assert(ax_stock_continuity_release(s, &journal) == AX_REMOVAL_E_RECOVERY);
  assert(calls == captures + suspends + resumes + waits);
}
int main(void) {
  struct ax_stock_worker_continuity s;
  for (uint32_t delivery = 0; delivery < 2; ++delivery) {
    setup();
    if (delivery)
      retired();
    s = (struct ax_stock_worker_continuity){0};
    active = &s;
    assert(!ax_stock_continuity_acquire_power_live(&s));
    assert(s.power_live == 1 && s.owned == 1 && s.attempted == 1 && suspends == 1 &&
           !current.boot.tasks[5].words[14]);
    ++current.boot.tasks[5].words[1];
    if (delivery) {
      delivered();
      drain_after = 2;
    }
    assert(!ax_stock_continuity_check(&s));
    assert(!ax_stock_continuity_release(&s, &journal));
    assert(!s.owned && s.released == 1 && s.release_attempted == 1 && resumes == 1 &&
           !current.boot.tasks[5].words[14] && waits == (delivery ? 2u : 0u));
    assert(ax_stock_continuity_acquire_power_live(&s) == AX_REMOVAL_E_RECOVERY);
  }
  setup();
  s = (struct ax_stock_worker_continuity){0};
  active = &s;
  assert(!ax_stock_continuity_acquire_power_live(&s));
  current.boot.tasks[5].words[2] ^= 4u;
  assert(ax_stock_continuity_check(&s) == AX_REMOVAL_E_CONFLICT && !resumes);
  poison(&s);
  setup();
  acquire(&s);
  assert(!ax_stock_continuity_check(&s));
  assert(!ax_stock_continuity_release(&s, &journal));
  assert(!s.owned && s.released == 3 && s.release_attempted == 3 && !waits && !s.busy);
  setup();
  retired();
  acquire(&s);
  delivered();
  assert(!ax_stock_continuity_check(&s) && s.delivered_seen);
  drain_after = 2;
  assert(!ax_stock_continuity_release(&s, &journal));
  assert(!s.owned && s.released == 3 && waits == 2 && s.drain_waits == 2);
  /* Every non-delivery TCB word is an immutable ownership anchor, including
   * the run count and saved stack pointer. A ready-and-resuspended task fails. */
  for (uint32_t i = 0; i < 39; ++i) {
    if (i == 13 || i == 14 || i == 20 || i == 27)
      continue;
    setup();
    retired();
    acquire(&s);
    delivered();
    current.boot.tasks[2].words[i] ^= 1u;
    assert(ax_stock_continuity_check(&s) == AX_REMOVAL_E_CONFLICT && !resumes);
    poison(&s);
  }
  /* Full and wrapped rings contain only original collector/zero pairs. */
  for (uint32_t n = 0; n <= 8; ++n) {
    setup();
    retired();
    current.boot.queues[1][8] = current.boot.queues[1][9] = 0x18b00u;
    acquire(&s);
    delivered();
    uint32_t* q = current.boot.queues[1];
    q[4] = n;
    q[5] = 8u - n;
    q[8] = 0x18b00u;
    q[9] = 0x18ad0u + ((48u + n * 8u) & 63u);
    for (uint32_t j = 0; j < 8; ++j)
      current.ring[j * 2u] = 0xef339u;
    assert(!ax_stock_continuity_check(&s));
    if (n) {
      current.ring[13] = 1;
      assert(ax_stock_continuity_check(&s) == AX_REMOVAL_E_CONFLICT);
      poison(&s);
    }
  }
  for (uint32_t i = 0; i < 256; ++i) {
    setup();
    retired();
    acquire(&s);
    delivered();
    current.dpc_stack[i] ^= 1;
    assert(ax_stock_continuity_check(&s) == AX_REMOVAL_E_CONFLICT);
    poison(&s);
  }
  for (uint32_t fault = 0; fault < 12; ++fault) {
    setup();
    retired();
    acquire(&s);
    delivered();
    if (fault == 0)
      current.delivered[0] ^= 2;
    else if (fault == 1)
      current.delivered[1] = 1;
    else if (fault == 2)
      current.boot.queues[1][11] = 1;
    else if (fault == 3)
      current.cache[3] = 1;
    else if (fault == 4)
      current.heap_mutex[2] = 1;
    else if (fault == 5)
      current.allocations[1].pool[10] = 1;
    else if (fault == 6)
      current.allocations[1].words[4] = current.arena[0];
    else if (fault == 7)
      current.allocations[1].block_end = current.cache[18] + 1;
    else if (fault == 8)
      current.heap_debug = 1;
    else if (fault == 9)
      current.boot.tasks[5].words[13] = 3;
    else if (fault == 10)
      current.boot.tasks[2].words[14] = 1;
    else
      current.boot.queues[1][4] = 9;
    assert(ax_stock_continuity_check(&s) == AX_REMOVAL_E_CONFLICT);
    poison(&s);
  }
  for (uint32_t fault = 0; fault < 5; ++fault) {
    setup();
    acquire(&s);
    if (fault == 0)
      current.fs_mutex[2] = 1;
    else if (fault == 1)
      current.nand_mutex[2] = 1;
    else if (fault == 2)
      journal.lease_owned = 1;
    else if (fault == 3)
      journal.owner.physical_live = 1;
    else
      journal.thread = 0x18a34u;
    assert(ax_stock_continuity_release(&s, &journal) < 0 && !resumes && s.owned == 3);
    poison(&s);
  }
  for (uint32_t i = 1; i <= 3; ++i) {
    setup();
    s = (struct ax_stock_worker_continuity){0};
    bad_capture = i;
    assert(ax_stock_continuity_acquire(&s) == AX_REMOVAL_E_IO);
    assert(s.owned == (i == 1 ? 0u : i == 2 ? 2u : 3u));
    poison(&s);
  }
  for (uint32_t i = 1; i <= 2; ++i) {
    setup();
    s = (struct ax_stock_worker_continuity){0};
    bad_suspend = i;
    assert(ax_stock_continuity_acquire(&s) == AX_REMOVAL_E_IO);
    assert(s.owned == (i == 1 ? 0u : 2u));
    poison(&s);
    setup();
    retired();
    acquire(&s);
    delivered();
    bad_resume = i;
    assert(ax_stock_continuity_release(&s, &journal) == AX_REMOVAL_E_IO);
    assert(s.owned == (i == 1 ? 3u : 2u));
    poison(&s);
  }
  setup();
  retired();
  acquire(&s);
  delivered();
  drain_after = 65;
  assert(ax_stock_continuity_release(&s, &journal) == AX_REMOVAL_E_BUSY);
  assert(s.owned == 2 && s.released == 1 && waits == 64 && resumes == 1);
  poison(&s);
  setup();
  retired();
  acquire(&s);
  delivered();
  drain_after = 2;
  bad_wait = 1;
  assert(ax_stock_continuity_release(&s, &journal) == AX_REMOVAL_E_IO);
  assert(s.owned == 2 && resumes == 1);
  poison(&s);
  puts("Anchored worker continuity, collector release and failure retention passed");
  return 0;
}
