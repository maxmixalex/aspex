#include "stock_profile.h"
#include "ax_stock_worker_continuity.h"
#include "stock_boot_quiet_native.h"
#include "stock_continuity_native.h"
#include "stock_worker_native.h"

static uint32_t equal(const uint32_t* a, const uint32_t* b, uint32_t count) {
  for (uint32_t i = 0; i < count; ++i)
    if (a[i] != b[i])
      return 0;
  return 1;
}
static uint32_t disjoint(uint32_t start, uint32_t end, const uint32_t arena[2]) {
  return start < end && (end <= arena[0] || start >= arena[1]);
}
static uint32_t task_index(const struct ax_stock_boot_snapshot* s, uint32_t address) {
  for (uint32_t i = 0; i < s->count && i < AX_STOCK_BOOT_TASKS; ++i)
    if (s->tasks[i].address == address)
      return i;
  return AX_STOCK_BOOT_TASKS;
}
static int32_t cache_assess(const struct ax_stock_continuity_snapshot* s, uint32_t closed) {
  const uint32_t* c = s->cache;
  if (s->arena[0] < 0x30000u || s->arena[1] > 0x80000u || s->arena[0] >= s->arena[1] || c[0] != 1 ||
      c[1] != 0x4d555445u || c[3] || c[62] > 10 || !c[62] || c[63] > c[62] || c[64] > c[63] ||
      c[65] != 0x4154494du || c[69] != 0x24f29u || c[70] || c[68] ||
      (c[76] != UINT32_MAX && c[76] >= c[62]) || (c[77] != UINT32_MAX && c[77] >= c[62]) ||
      s->heap_debug || s->heap_mutex[0] != 0x4d555445u || s->heap_mutex[2])
    return AX_REMOVAL_E_CONFLICT;
  for (uint32_t i = 76; i <= 77; ++i)
    if (c[i] != UINT32_MAX && (!c[i] || c[14u + 5u * c[i]] != 0x60000u))
      return AX_REMOVAL_E_CONFLICT;
  if ((c[76] == UINT32_MAX && c[73]) ||
      (c[73] && (c[73] < 0x1bd4cu || c[73] > 0x1bdc8u || (c[73] & 3u))))
    return AX_REMOVAL_E_CONFLICT;
  if (closed && (s->fs_pointer != AX_STOCK(FS_MUTEX) || s->fs_mutex[0] != 0x4d555445u ||
                 s->fs_mutex[2] || s->nand_mutex[0] != 0x4d555445u || s->nand_mutex[2]))
    return AX_REMOVAL_E_CONFLICT;
  uint32_t records = 0, available = 0;
  for (uint32_t i = 0; i < 10; ++i) {
    const uint32_t* r = c + 12u + 5u * i;
    if (!r[1]) {
      static const uint32_t zero[5] = {0};
      if (!equal(r, zero, 5))
        return AX_REMOVAL_E_CONFLICT;
      continue;
    }
    if (i >= c[62])
      return AX_REMOVAL_E_CONFLICT;
    ++records;
    if (!(r[2] & 0x10000u))
      ++available;
    if (!i) {
      if (r[0] != 0x19cu || r[1] != 0x1fda0u || r[3] || r[4] || (r[2] && r[2] != 0x10000u) ||
          (closed && r[2]))
        return AX_REMOVAL_E_CONFLICT;
      continue;
    }
    if (!r[0] || (r[2] != 0x60000u && r[2] != 0x70000u) || (closed && r[2] != 0x60000u) ||
        (r[2] == 0x70000u && r[3]) || (r[2] == 0x60000u && !r[3]))
      return AX_REMOVAL_E_CONFLICT;
    const struct ax_stock_cache_allocation* a = &s->allocations[i];
    uint32_t start = a->words[4], pages = a->words[7] & 65535u;
    if (!pages || pages > 128u || start < 0x1000u || start > 0x80000u - pages * 4096u ||
        !disjoint(start, start + pages * 4096u, s->arena) || a->address < 0x1000u ||
        a->address > 0x80000u - 44u || (a->words[8] & 0x60u) || a->pool[0] != 0x42595445u ||
        a->pool[9] || a->pool[10] || a->block_pool != a->words[2] || a->block_start < start ||
        a->block_start >= r[4] || r[4] > r[1] || a->block_end > start + pages * 4096u ||
        r[1] >= a->block_end || r[0] > a->block_end - r[1])
      return AX_REMOVAL_E_CONFLICT;
    for (uint32_t j = 1; j < i; ++j)
      if (c[13u + 5u * j] &&
          !disjoint(a->block_start, a->block_end,
                    (uint32_t[2]){s->allocations[j].block_start, s->allocations[j].block_end}))
        return AX_REMOVAL_E_CONFLICT;
  }
  return records == c[63] && available == c[64] ? 0 : AX_REMOVAL_E_CONFLICT;
}
int32_t ax_stock_continuity_assess(const struct ax_stock_worker_continuity* owner,
                                   const struct ax_stock_continuity_snapshot* s, uint32_t owned,
                                   uint32_t closed) {
  if (!owner || !s || owned > 3 || closed > 1 || owner->power_live > 1 ||
      (owner->power_live && (owned & 2u)))
    return AX_REMOVAL_E_ARGUMENT;
  struct ax_stock_boot_snapshot projected = s->boot;
  uint32_t d = task_index(&s->boot, 0x18a34u), p = task_index(&s->boot, 0x1f3f8u);
  if (d == AX_STOCK_BOOT_TASKS || p == AX_STOCK_BOOT_TASKS)
    return AX_REMOVAL_E_CONFLICT;
  const uint32_t* task = s->boot.tasks[d].words;
  uint32_t delivered = task[13] == 3;
  const uint32_t* q = s->boot.queues[1];
  if (delivered) {
    if (!(owned & 1u) || !owner->anchored || task[14] || task[20] || task[27] ||
        task[32] != 0x18ee0u || s->delivered[0] != AX_STOCK(DELAYED_FREE_CALLBACK) ||
        s->delivered[1] || q[4] > 8 || q[5] != 8u - q[4] || q[10] || q[11] || q[8] < 0x18ad0u ||
        q[8] >= 0x18b10u || q[9] < 0x18ad0u || q[9] >= 0x18b10u || ((q[8] | q[9]) & 7u) ||
        ((q[9] - q[8]) & 63u) != ((q[4] * 8u) & 63u))
      return AX_REMOVAL_E_CONFLICT;
    for (uint32_t i = 0; i < q[4]; ++i) {
      uint32_t at = (((q[8] - 0x18ad0u) / 8u + i) & 7u) * 2u;
      if (s->ring[at] != AX_STOCK(DELAYED_FREE_CALLBACK) || s->ring[at + 1u])
        return AX_REMOVAL_E_CONFLICT;
    }
    /* A local validation projection only. Every changed word has its exact
     * direct-delivery meaning checked first; original RAM is never written. */
    projected.tasks[d].words[13] = 5;
    projected.tasks[d].words[14] = 1;
    projected.tasks[d].words[20] = UINT32_MAX;
    projected.tasks[d].words[27] = 0x27ffdu;
    projected.queues[1][4] = 0;
    projected.queues[1][5] = 8;
    projected.queues[1][9] = q[8];
    projected.queues[1][10] = 0x18a34u;
    projected.queues[1][11] = 1;
  } else if ((owned & 1u) && owner->delivered_seen) {
    return AX_REMOVAL_E_CONFLICT;
  }
  if (ax_stock_boot_quiet_assess(&projected))
    return AX_REMOVAL_E_CONFLICT;
  for (uint32_t i = 0; i < s->boot.count; ++i) {
    uint32_t flag = i == d ? owned & 1u : i == p ? (owned >> 1) & 1u : 0;
    if (projected.tasks[i].words[14] != flag)
      return AX_REMOVAL_E_CONFLICT;
  }
  if (owner->anchored && (owned & 1u)) {
    for (uint32_t i = 0; i < 14; ++i)
      if (i != 4 && i != 5 && i != 9 && i != 10 && i != 11 && q[i] != owner->queue_anchor[i])
        return AX_REMOVAL_E_CONFLICT;
    for (uint32_t i = 0; i < 256; ++i)
      if (!(delivered && (i == 244 || i == 245)) && s->dpc_stack[i] != owner->stack_anchor[i])
        return AX_REMOVAL_E_CONFLICT;
    if (s->dpc_stack[244] != s->delivered[0] || s->dpc_stack[245] != s->delivered[1])
      return AX_REMOVAL_E_CONFLICT;
    for (uint32_t i = 0; i < 39; ++i)
      if (i != 13 && i != 14 && i != 20 && i != 27 && task[i] != owner->dpc_anchor[i])
        return AX_REMOVAL_E_CONFLICT;
    if (!delivered && !equal(task, owner->dpc_anchor, 39))
      return AX_REMOVAL_E_CONFLICT;
  }
  if (owner->anchored && (owned & 2u) && !equal(s->boot.tasks[p].words, owner->pmi_anchor, 39))
    return AX_REMOVAL_E_CONFLICT;
  if (owner->anchored && owner->power_live) {
    /* The original PMI may run, but must have returned to its identical
     * receive frame at every Main-thread boundary. Its run count is the only
     * TCB word permitted to advance. Event sources/subscribers are bound by
     * the enclosing producer profile; this alone is not producer admission. */
    const uint32_t* live = s->boot.tasks[p].words;
    if (live[1] < owner->pmi_anchor[1])
      return AX_REMOVAL_E_CONFLICT;
    for (uint32_t i = 0; i < 39; ++i)
      if (i != 1 && live[i] != owner->pmi_anchor[i])
        return AX_REMOVAL_E_CONFLICT;
  }
  return cache_assess(s, closed);
}
static int32_t fail(struct ax_stock_worker_continuity* s, int32_t result) {
  if (!s->poisoned)
    s->first_status = result;
  s->poisoned = 1;
  s->busy = s->ready = 0;
  return result;
}
static int32_t sample(struct ax_stock_worker_continuity* s, uint32_t owned, uint32_t closed) {
  if (ax_swc_capture(&s->snapshot))
    return AX_REMOVAL_E_IO;
  ++s->sequence;
  int32_t status = ax_stock_continuity_assess(s, &s->snapshot, owned, closed);
  if (!status && (owned & 1u)) {
    uint32_t d = task_index(&s->snapshot.boot, 0x18a34u);
    if (d == AX_STOCK_BOOT_TASKS)
      return AX_REMOVAL_E_CONFLICT;
    s->delivered_seen |= s->snapshot.boot.tasks[d].words[13] == 3;
  }
  return status;
}
static int32_t acquire(struct ax_stock_worker_continuity* s, uint32_t power_live) {
  if (!s)
    return AX_REMOVAL_E_ARGUMENT;
  if (s->initialized || s->busy || s->ready || s->poisoned || s->owned || s->attempted ||
      s->sequence || s->anchored || s->delivered_seen || s->release_attempted || s->released ||
      s->drain_waits || s->power_live)
    return AX_REMOVAL_E_RECOVERY;
  s->initialized = s->busy = 1;
  s->power_live = power_live;
  uint32_t saved;
  if (ax_swl_enter(&saved))
    return fail(s, AX_REMOVAL_E_IO);
  int32_t status = sample(s, 0, 0);
  for (uint32_t i = 0; i < 2 && !status; ++i) {
    if (!i && power_live)
      continue;
    uint32_t bit = i ? 1u : 2u, target = i ? 0x18a34u : 0x1f3f8u;
    s->attempted |= bit;
    if (ax_swl_suspend(target))
      status = AX_REMOVAL_E_IO;
    else {
      s->owned |= bit;
      status = sample(s, s->owned, 0);
    }
  }
  if (!status) {
    uint32_t d = task_index(&s->snapshot.boot, 0x18a34u);
    uint32_t p = task_index(&s->snapshot.boot, 0x1f3f8u);
    if (d == AX_STOCK_BOOT_TASKS || p == AX_STOCK_BOOT_TASKS) {
      ax_swl_leave(saved);
      return fail(s, AX_REMOVAL_E_CONFLICT);
    }
    for (uint32_t i = 0; i < 39; ++i) {
      s->dpc_anchor[i] = s->snapshot.boot.tasks[d].words[i];
      s->pmi_anchor[i] = s->snapshot.boot.tasks[p].words[i];
    }
    for (uint32_t i = 0; i < 14; ++i)
      s->queue_anchor[i] = s->snapshot.boot.queues[1][i];
    for (uint32_t i = 0; i < 256; ++i)
      s->stack_anchor[i] = s->snapshot.dpc_stack[i];
    s->anchored = 1;
  }
  ax_swl_leave(saved);
  if (status)
    return fail(s, status);
  s->busy = 0;
  s->ready = 1;
  return 0;
}
int32_t ax_stock_continuity_acquire(struct ax_stock_worker_continuity* s) {
  return acquire(s, 0);
}
int32_t ax_stock_continuity_acquire_power_live(struct ax_stock_worker_continuity* s) {
  return acquire(s, 1);
}
static int32_t start(struct ax_stock_worker_continuity* s, uint32_t* saved) {
  if (!s)
    return AX_REMOVAL_E_ARGUMENT;
  uint32_t required = s->power_live ? 1u : 3u;
  if (s->power_live > 1 || !s->initialized || !s->ready || s->busy || s->poisoned ||
      s->owned != required || s->attempted != required || !s->anchored || s->release_attempted ||
      s->released)
    return AX_REMOVAL_E_RECOVERY;
  s->busy = 1;
  return ax_swl_enter(saved) ? fail(s, AX_REMOVAL_E_IO) : 0;
}
int32_t ax_stock_continuity_check(struct ax_stock_worker_continuity* s) {
  uint32_t saved;
  int32_t status = start(s, &saved);
  if (status)
    return status;
  status = sample(s, s->owned, 0);
  ax_swl_leave(saved);
  if (status)
    return fail(s, status);
  s->busy = 0;
  return 0;
}
int32_t ax_stock_continuity_release(struct ax_stock_worker_continuity* s,
                                    const struct ax_stock_journal* journal) {
  uint32_t saved;
  int32_t status = start(s, &saved);
  if (status)
    return status;
  if (!journal || !ax_stock_journal_quiescent(journal) || journal->lease_owned ||
      journal->thread != 0xa3c4u)
    status = AX_REMOVAL_E_RECOVERY;
  if (!status)
    status = sample(s, s->owned, 1);
  if (status) {
    ax_swl_leave(saved);
    return fail(s, status);
  }
  uint32_t d = task_index(&s->snapshot.boot, 0x18a34u);
  if (d == AX_STOCK_BOOT_TASKS) {
    ax_swl_leave(saved);
    return fail(s, AX_REMOVAL_E_CONFLICT);
  }
  uint32_t delivered = s->snapshot.boot.tasks[d].words[13] == 3;
  s->ready = 0;
  s->release_attempted = 1;
  if (!delivered) {
    /* No scheduling path: keep the check and return-25 operation atomic. */
    if (ax_swl_resume(0x18a34u) != 25)
      status = AX_REMOVAL_E_IO;
  }
  /* State-3 resume may run the original DPC before returning. Publish the
   * attempted responsibility before leaving our bounded masked IRQ scope. */
  ax_swl_leave(saved);
  if (delivered && ax_swl_resume(0x18a34u) != 0)
    status = AX_REMOVAL_E_IO;
  if (status)
    return fail(s, status);
  s->owned &= ~1u;
  s->released |= 1u;
  for (;;) {
    if (ax_swl_enter(&saved))
      return fail(s, AX_REMOVAL_E_IO);
    status = sample(s, s->owned, 1);
    uint32_t drained = !status && s->snapshot.cache[62] == 1 &&
                       s->snapshot.cache[76] == UINT32_MAX && s->snapshot.cache[77] == UINT32_MAX &&
                       !s->snapshot.cache[73];
    if (drained) {
      if (!s->power_live) {
        s->release_attempted |= 2u;
        if (ax_swl_resume(0x1f3f8u) != 25)
          status = AX_REMOVAL_E_IO;
        else {
          s->owned &= ~2u;
          s->released |= 2u;
        }
      }
      if (!status)
        status = sample(s, 0, 1);
    }
    ax_swl_leave(saved);
    if (status)
      return fail(s, status);
    if (drained) {
      s->busy = 0;
      return 0;
    }
    if (s->drain_waits == AX_STOCK_CONTINUITY_DRAIN_TICKS)
      return fail(s, AX_REMOVAL_E_BUSY);
    ++s->drain_waits;
    if (ax_sbq_wait_one_tick())
      return fail(s, AX_REMOVAL_E_IO);
  }
}
