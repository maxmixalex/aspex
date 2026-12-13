#include "ax_stock_producer_fence.h"
#include "stock_boot_fixture.h"
#include "stock_continuity_native.h"
#include "stock_producer_native.h"
#include "stock_worker_native.h"
#include <assert.h>
#include <stdio.h>

static struct ax_stock_producer_snapshot current;
static struct ax_stock_worker_continuity worker;
static struct ax_stock_producer_fence fence;
static struct ax_stock_journal journal;
static uint32_t locked, captures, writes, suspends, resumes, waits, drain_after;
static uint32_t fail_enter, fail_capture, fail_write, latched_after_write, timer_after_write;
static uint32_t lcd_after_write, lcd_other_change, lcd_worker_change, lcd_after_restore_change;
static uint32_t source_log[128], value_log[128];
static const uint32_t enabled[] = {0, 3, 45, 46, 63};

static void priority(uint32_t source, uint32_t value) {
  uint32_t shift = (source & 3u) * 8u;
  current.priority[source / 4u] =
      (current.priority[source / 4u] & ~(255u << shift)) | (value << shift);
}
static uint32_t priority_value(uint32_t source) {
  return (current.priority[source / 4u] >> ((source & 3u) * 8u)) & 255u;
}
static void setup(void) {
  current = (struct ax_stock_producer_snapshot){0};
  worker = (struct ax_stock_worker_continuity){0};
  fence = (struct ax_stock_producer_fence){0};
  journal = (struct ax_stock_journal){0};
  journal.initialized = journal.owner.initialized = 1;
  journal.thread = 0xa3c4u;
  struct ax_stock_continuity_snapshot* w = &current.workers;
  w->boot = boot_ready_fixture();
  w->boot.tasks[2].words[1] = 16;
  w->boot.tasks[2].words[2] = 0x18e88u;
  w->boot.tasks[2].words[32] = 0x18ee0u;
  w->fs_pointer = 0x1f84cu;
  w->fs_mutex[0] = w->nand_mutex[0] = w->heap_mutex[0] = 0x4d555445u;
  w->arena[0] = 0x3b000u;
  w->arena[1] = 0x59000u;
  w->cache[0] = 1;
  w->cache[1] = 0x4d555445u;
  w->cache[12] = 0x19cu;
  w->cache[13] = 0x1fda0u;
  w->cache[62] = w->cache[63] = w->cache[64] = 1;
  w->cache[76] = w->cache[77] = UINT32_MAX;
  current.control = 0x50000u;
  const uint32_t required[] = {13, 21, 28};
  const uint32_t functions[] = {0x2552du, 0x2557fu, 0x2e6c1u};
  for (uint32_t i = 0; i < 3; ++i) {
    uint32_t source = required[i];
    priority(source, i == 2 ? 7 : 4);
    current.irq_handlers[source * 2u] = functions[i];
    current.irq_handlers[source * 2u + 1u] = i == 2 ? 0x1c610u : 0x22024u;
  }
  for (uint32_t i = 0; i < 5; ++i)
    priority(enabled[i], 5);
  current.timer_globals[0] = 0x1bdccu;
  current.timer_globals[1] = 1024;
  current.timer_globals[2] = 0x1be68u;
  current.timer_globals[7] = 3;
  current.timer_globals[8] = 0x20044u;
  current.timer_globals[9] = current.timer_globals[10] = 0x1bd4cu;
  const uint32_t times[] = {0, 3, 200}, callbacks[] = {0x24f29u, 0x2bab5u, 0x3ab47du};
  const uint32_t addresses[] = {0x20044u, 0x1f0e0u, 0x1a688u};
  for (uint32_t i = 0; i < 3; ++i) {
    uint32_t* t = current.timers[i];
    t[0] = 0x4154494du;
    t[1] = 0x6b8368u + i * 4u;
    t[2] = t[3] = times[i];
    t[4] = callbacks[i];
    t[5] = i == 2;
    t[9] = addresses[(i + 1u) % 3u];
    t[10] = addresses[(i + 2u) % 3u];
  }
  for (uint32_t i = 0; i < 11; ++i)
    w->cache[65u + i] = current.timers[0][i];
  for (uint32_t c = 0; c < 2; ++c)
    for (uint32_t channel = 0; channel < 8; ++channel)
      current.dma[c][channel][2] = 0xa00000u;
  current.dma_control[0] = 0x3100u;
  current.dma_config[1] = 0xc0000000u;
  current.gpmi = 0x1800001u;
  current.ecc = 0x100u;
  current.lcd[1] = 0x90000000u;
  current.usb[0] = 0x80000u;
  current.usb[9] = 0x800080u;
  current.usb[17] = 0x200020u;
  locked = captures = writes = suspends = resumes = waits = drain_after = 0;
  fail_enter = fail_capture = fail_write = latched_after_write = timer_after_write = 0;
  lcd_after_write = lcd_other_change = lcd_worker_change = lcd_after_restore_change = 0;
}
static void retired_last_slot(void) {
  struct ax_stock_continuity_snapshot* w = &current.workers;
  w->cache[17] = 0x800u;
  w->cache[18] = 0x35100u;
  w->cache[19] = 0x60000u;
  w->cache[20] = 30;
  w->cache[21] = 0x350e8u;
  w->cache[62] = w->cache[63] = w->cache[64] = 2;
  w->cache[76] = 1;
  struct ax_stock_cache_allocation* a = &w->allocations[1];
  a->address = 0x1d26cu;
  a->words[2] = a->block_pool = 0x1dc44u;
  a->words[4] = 0x35000u;
  a->words[7] = 1;
  a->words[8] = 0x11u;
  a->pool[0] = 0x42595445u;
  a->block_start = 0x350d8u;
  a->block_end = 0x35908u;
  uint32_t* timer = current.timers[0];
  timer[2] = 17;
  timer[6] = timer[7] = 0x2004cu;
  timer[8] = 0x1bdc8u;
  current.timer_globals[42] = 0x2004cu;
  for (uint32_t i = 0; i < 11; ++i)
    w->cache[65u + i] = timer[i];
}
int32_t ax_swl_enter(uint32_t* saved) {
  assert(!locked);
  if (fail_enter)
    return -1;
  locked = 1;
  *saved = 0x13u;
  return 0;
}
void ax_swl_leave(uint32_t saved) {
  assert(locked && saved == 0x13u);
  locked = 0;
}
int32_t ax_spf_capture(struct ax_stock_producer_snapshot* out) {
  assert(locked);
  if (++captures == fail_capture)
    return -1;
  *out = current;
  return 0;
}
int32_t ax_spf_enable(uint32_t source, uint32_t value) {
  assert(locked && source < 64 && value < 2 && fence.busy);
  uint32_t bit = 1u << (source & 31u), group = source / 32u;
  assert((value ? fence.restore_attempted[group] : fence.attempted[group]) & bit);
  assert(source != 13 && source != 21 && source != 28 && writes < 128);
  source_log[writes] = source;
  value_log[writes++] = value;
  uint32_t before = priority_value(source);
  priority(source, (before & ~4u) | (value ? 4u : 0u));
  if (writes == timer_after_write) {
    current.raw[0] |= 1u << 30;
    if (priority_value(30) & 4u) {
      current.debug = 0x08010004u;
      current.vector = 30;
    }
  }
  if (source == 30 && value && (current.raw[0] & (1u << 30))) {
    current.debug = 0x08010004u;
    current.vector = 30;
  }
  if (writes == latched_after_write) {
    current.debug = 0x10004u;
    current.vector = 45;
  }
  if (writes == lcd_after_write) {
    current.debug = 0x08010004u;
    current.vector = 30;
    current.raw[0] |= 1u << 30;
    uint32_t* other[] = {&current.protection_power[2],
                         &current.workers.fs_mutex[2],
                         &current.timer_globals[10],
                         &current.irq_handlers[60],
                         &current.usb[0],
                         &current.protection_events[1],
                         &current.raw[1],
                         &current.priority[11]};
    if (lcd_other_change)
      *other[lcd_other_change - 1u] ^= 1;
    if (lcd_worker_change)
      worker.initialized = 1;
  }
  if (value && writes == lcd_after_restore_change)
    current.protection_power[2] ^= 1;
  /* The call may have changed hardware before reporting an unknown result. */
  return writes == fail_write ? -1 : (int32_t)((before >> 2) & 1u);
}
int32_t ax_swc_capture(struct ax_stock_continuity_snapshot* out) {
  assert(locked && fence.ready && !fence.poisoned);
  *out = current.workers;
  return 0;
}
int32_t ax_swl_suspend(uint32_t address) {
  assert(locked && fence.ready && suspends < 2);
  assert(address == (worker.power_live || suspends ? 0x18a34u : 0x1f3f8u));
  ++suspends;
  current.workers.boot.tasks[address == 0x18a34u ? 2 : 5].words[14] = 1;
  return 0;
}
int32_t ax_swl_resume(uint32_t address) {
  assert(fence.ready && !fence.poisoned && resumes < 2);
  assert(address == (resumes++ ? 0x1f3f8u : 0x18a34u));
  uint32_t* t = current.workers.boot.tasks[address == 0x18a34u ? 2 : 5].words;
  if (t[13] == 5) {
    assert(locked && t[14] == 1);
    t[14] = 0;
    return 25;
  }
  assert(!locked && address == 0x18a34u && t[13] == 3 && !t[14]);
  ++t[1];
  t[13] = 5;
  t[20] = UINT32_MAX;
  t[27] = 0x27ffdu;
  current.workers.boot.queues[1][10] = address;
  current.workers.boot.queues[1][11] = 1;
  return 0;
}
int32_t ax_sbq_wait_one_tick(void) {
  assert(!locked && fence.ready && !fence.poisoned && writes == (worker.power_live ? 6u : 5u));
  assert(worker.owned == (worker.power_live ? 0u : 2u) && resumes == 1 &&
         current.workers.boot.tasks[5].words[14] == (worker.power_live ? 0u : 1u));
  assert(drain_after);
  if (++waits == drain_after) {
    struct ax_stock_continuity_snapshot* w = &current.workers;
    for (uint32_t i = 17; i < 62; ++i)
      w->cache[i] = 0;
    w->cache[62] = w->cache[63] = w->cache[64] = 1;
    w->cache[76] = w->cache[77] = UINT32_MAX;
    current.timers[0][8] = current.timer_globals[42] = 0;
    for (uint32_t i = 0; i < 11; ++i)
      w->cache[65u + i] = current.timers[0][i];
  }
  return 0;
}
static void acquire(void) {
  assert(!ax_stock_producer_acquire(&fence, &worker));
  assert(!locked && fence.ready && fence.anchored && writes == 5);
  for (uint32_t i = 0; i < 5; ++i) {
    assert(source_log[i] == enabled[i] && !value_log[i]);
    assert(priority_value(enabled[i]) == 1);
  }
  assert(!ax_stock_continuity_acquire(&worker));
  assert(worker.ready && worker.owned == 3 && suspends == 2);
  assert(!ax_stock_producer_check(&fence));
}
static void worker_release(void) {
  assert(!ax_stock_continuity_release(&worker, &journal));
  assert(worker.released == 3 && !worker.owned && !worker.busy && resumes == 2);
}
static void poison(void) {
  assert(!locked && fence.poisoned && !fence.ready && !fence.busy);
  uint32_t previous = captures + writes + suspends + resumes;
  assert(ax_stock_producer_acquire(&fence, &worker) == AX_REMOVAL_E_RECOVERY);
  assert(ax_stock_producer_check(&fence) == AX_REMOVAL_E_RECOVERY);
  assert(ax_stock_producer_release_readonly(&fence, &journal) == AX_REMOVAL_E_RECOVERY);
  assert(previous == captures + writes + suspends + resumes);
}
static void deliver(void) {
  uint32_t* dpc = current.workers.boot.tasks[2].words;
  dpc[13] = 3;
  dpc[14] = dpc[20] = dpc[27] = 0;
  current.workers.boot.queues[1][10] = current.workers.boot.queues[1][11] = 0;
  current.workers.delivered[0] = current.workers.dpc_stack[244] = 0xef339u;
}
static void delivery_history(void) {
  setup();
  acquire();
  struct ax_stock_producer_snapshot before = current;
  deliver();
  assert(!worker.delivered_seen && !fence.delivered_seen);
  assert(!ax_stock_producer_check(&fence));
  assert(fence.delivered_seen == 1 && !worker.delivered_seen);
  /* Construct an otherwise byte-identical prior waiting state. The original
   * run-count/stack anchors reject real resume-and-run; this synthetic return
   * demonstrates the additional cross-sample history missing in a pure check. */
  current = before;
  assert(!ax_stock_continuity_assess(&worker, &current.workers, 3, 0));
  assert(ax_stock_producer_check(&fence) == AX_REMOVAL_E_CONFLICT);
  assert(fence.delivered_seen == 1 && !worker.delivered_seen && writes == 5 && !resumes);
  poison();
  for (uint32_t i = 0; i < 3; ++i) {
    setup();
    acquire();
    deliver();
    if (i == 0)
      current.dma[1][7][0] = 0x30000u;
    else if (i == 1)
      fail_capture = captures + 1u;
    else
      worker.ready = 0; /* A completed acquisition is required before latching. */
    assert(ax_stock_producer_check(&fence) < 0);
    assert(!fence.delivered_seen && !worker.delivered_seen && writes == 5 && !resumes);
    poison();
  }
  setup();
  fence.delivered_seen = 1;
  assert(ax_stock_producer_acquire(&fence, &worker) == AX_REMOVAL_E_RECOVERY);
  assert(!captures && !writes && !suspends && !resumes);
}
static void profile_rejections(void) {
  setup();
  acquire();
  uint32_t* rejected[] = {
      &current.control,
      &current.vector,
      &current.raw[0],
      &current.raw[1],
      &current.irq_handlers[26],
      &current.irq_handlers[27],
      &current.irq_flags[3],
      &current.lcd_callbacks[0],
      &current.timer_globals[7],
      &current.timer_globals[8],
      &current.timer_globals[42],
      &current.timers[1][8],
      &current.timers[2][2],
      &current.timers[0][9],
      &current.dma[0][7][0],
      &current.dma[1][7][1],
      &current.dma[0][0][2],
      &current.dma[1][0][3],
      &current.dma_control[1],
      &current.dma_config[0],
      &current.dma_config[1],
      &current.dcp_sema[3],
      &current.dcp_csc,
      &current.ecc,
      &current.usb[0],
      &current.usb[3],
      &current.usb[9],
      &current.usb[12],
      &current.usb[13],
      &current.usb[14],
      &current.usb[15],
      &current.usb[16],
      &current.usb[17],
      &current.workers.fs_pointer,
      &current.workers.nand_mutex[2],
      &current.workers.heap_mutex[2],
  };
  for (uint32_t i = 0; i < sizeof rejected / sizeof rejected[0]; ++i) {
    *rejected[i] ^= 1;
    assert(ax_stock_producer_assess(&fence, &current, 0) < 0);
    *rejected[i] ^= 1;
  }
  for (uint32_t i = 0; i < 64; ++i) {
    uint32_t p = priority_value(i);
    priority(i, p ^ 4u);
    assert(ax_stock_producer_assess(&fence, &current, 0) < 0);
    priority(i, p);
  }
  current.gpmi_debug = 128;
  assert(ax_stock_producer_assess(&fence, &current, 0) < 0);
  current.gpmi_debug = 0;
  current.gpmi |= 1u << 29;
  assert(ax_stock_producer_assess(&fence, &current, 0) < 0);
  current.gpmi &= ~(1u << 29);
  current.lcd[0] = 1u << 16;
  assert(ax_stock_producer_assess(&fence, &current, 0) < 0);
  current.lcd[0] = 0;
  current.lcd[1] |= 1u << 25;
  assert(ax_stock_producer_assess(&fence, &current, 0) < 0);
  current.lcd[1] &= ~(1u << 25);
  current.debug = 0x04010004u;
  current.vector = 28;
  assert(ax_stock_producer_assess(&fence, &current, 0) == AX_REMOVAL_E_CONFLICT);
  current.debug = 0x08610004u;
  assert(ax_stock_producer_assess(&fence, &current, 0) == AX_REMOVAL_E_CONFLICT);
  /* A latched vector is not made safe by clearing its enable or raw bit. */
  current.debug = 0x10004u;
  current.vector = 45;
  assert(!(priority_value(45) & 4u) && !current.raw[1]);
  assert(ax_stock_producer_check(&fence) == AX_REMOVAL_E_CONFLICT);
  assert(writes == 5);
  poison();
}
static void power_profile(void) {
  setup();
  current.control = 0x700f0u;
  current.irq_flags[7] = 0x30u;
  current.irq_flags[7] |= 0x30u << 16;
  current.irq_handlers[60] = 0x2d3ddu;
  current.irq_handlers[61] = 0x1c630u;
  priority(30, 7);
  const uint32_t cpu[] = {0x5307fu, 0x800c0000u, 1u, 0x7fcu};
  const uint32_t vectors[] = {0xea000006u, 0xe59ff024u, 0xe59ff024u, 0xe59ff024u, 0xe59ff024u,
                              0xe59ff024u, 0xe59ff024u, 0xe59ff024u, 0xe59fd000u, 0xe59ff000u,
                              0x23ce0u,    0xffff0020u, 0x2e6dcu,    0x2e714u,    0x246dcu,
                              0x24550u,    0,           0x2eaa0u,    0x2ec7cu,    0};
  const uint32_t events[] = {0x4160000u, 0x3ab27bu, 0x4170000u, 0x3ab28fu, 0x4190000u, 0x3ab2bfu};
  const uint32_t mutexes[] = {0x4d555445u, 0xeceb8u, 0,           0x1f3f8u, 1, 3,        3, 0, 0,
                              0x1f810u,    0x1f03cu, 0x4d555445u, 0xececcu, 0, 0x1f3f8u, 1, 3, 3,
                              0,           0,        0x1f4b0u,    0x1f7e4u};
  for (uint32_t i = 0; i < 4; ++i)
    current.protection_cpu[i] = cpu[i];
  for (uint32_t i = 0; i < 20; ++i)
    current.protection_vectors[i] = vectors[i];
  current.protection_events[0] = 1;
  for (uint32_t i = 0; i < 6; ++i)
    current.protection_events[1u + i] = events[i];
  for (uint32_t i = 3; i < 20; ++i)
    current.protection_events[1u + 2u * i] = 2;
  for (uint32_t i = 0; i < 22; ++i)
    current.protection_mutexes[i] = mutexes[i];
  current.protection_power[0] = 0x4156cu;
  current.protection_power[1] = 0x80004001u;
  current.protection_power[2] = 2;
  /* Even ordinary priority bits of FIQ-routed sources must remain untouched. */
  for (uint32_t i = 32; i <= 35; ++i)
    priority(i, 5);
}
static void power_live_lifecycle(void) {
  for (uint32_t deferred = 0; deferred < 2; ++deferred) {
    power_profile();
    if (deferred)
      retired_last_slot();
    assert(!ax_stock_producer_acquire_power_live(&fence, &worker));
    assert(fence.power_live && fence.ready && writes == 6 && !suspends);
    assert(!ax_stock_continuity_acquire_power_live(&worker));
    assert(worker.power_live && worker.ready && worker.owned == 1 && suspends == 1);
    /* An original PMI event can complete and return to its receive frame. */
    ++current.workers.boot.tasks[5].words[1];
    assert(!ax_stock_producer_check(&fence));
    current.raw[0] = 1u << 30;
    assert(priority_value(30) == 3);
    assert(!ax_stock_producer_check(&fence));
    /* A disabled raw line is harmless; a previously selected vector is not. */
    current.debug = 0x08010004u;
    current.vector = 30;
    assert(ax_stock_producer_assess(&fence, &current, 0) == AX_REMOVAL_E_CONFLICT);
    current.debug = current.vector = 0;
    if (deferred) {
      deliver();
      drain_after = 2;
      assert(!ax_stock_producer_check(&fence));
    }
    assert(!ax_stock_continuity_release(&worker, &journal));
    assert(worker.released == 1 && !worker.owned && resumes == 1);
    assert(!current.workers.boot.tasks[5].words[14]);
    assert(!ax_stock_producer_release_readonly(&fence, &journal));
    assert(fence.released && writes == 12 && current.control == 0x700f0u);
    assert(current.raw[0] == (1u << 30) && current.vector == 30 && current.debug == 0x08010004u &&
           priority_value(30) == 7);
    for (uint32_t i = 32; i <= 35; ++i)
      assert(priority_value(i) == 5);
    assert(waits == (deferred ? 2u : 0u));
  }
  power_profile();
  timer_after_write = 1;
  assert(!ax_stock_producer_acquire_power_live(&fence, &worker));
  assert(source_log[0] == 30 && !value_log[0] && writes == 6);
  assert((fence.owned[0] & (1u << 30)) && current.raw[0] == (1u << 30));
  assert(!current.debug && !current.vector && priority_value(30) == 3);
  for (uint32_t i = 0; i < 5; ++i)
    assert(source_log[i + 1u] == enabled[i] && !value_log[i + 1u]);
  assert(!suspends && !resumes);
  power_profile();
  current.raw[0] = 1u << 30;
  current.debug = 0x08010004u;
  current.vector = 30;
  assert(ax_stock_producer_acquire_power_live(&fence, &worker) == AX_REMOVAL_E_CONFLICT);
  assert(!writes && !suspends && !resumes && !fence.owned[0] && !fence.owned[1]);
  power_profile();
  current.raw[0] = 1u << 30;
  assert(ax_stock_producer_acquire_power_live(&fence, &worker) == AX_REMOVAL_E_CONFLICT);
  assert(!writes && !suspends && !resumes);
  /* Every bound protection word is checked before acquiring a producer. */
  for (uint32_t group = 0; group < 5; ++group) {
    const uint32_t sizes[] = {4, 20, 61, 22, 3};
    for (uint32_t index = 0; index < sizes[group]; ++index) {
      power_profile();
      uint32_t* fields[] = {current.protection_cpu, current.protection_vectors,
                            current.protection_events, current.protection_mutexes,
                            current.protection_power};
      fields[group][index] ^= 1;
      assert(ax_stock_producer_acquire_power_live(&fence, &worker) == AX_REMOVAL_E_CONFLICT);
      assert(!writes && !suspends && !resumes);
      poison();
    }
  }
  power_profile();
  assert(ax_stock_producer_acquire(&fence, &worker) == AX_REMOVAL_E_CONFLICT);
  assert(!writes && !suspends);
  setup();
  assert(ax_stock_producer_acquire_power_live(&fence, &worker) == AX_REMOVAL_E_CONFLICT);
  assert(!writes && !suspends);
}
#if defined(ASPEX_FINALIZER_OUTPUT)
static void output_power_profile(void) {
  power_profile();
  assert(!ax_stock_producer_acquire_power_live(&fence, &worker));
  assert(!ax_stock_continuity_acquire_power_live(&worker));
  current.raw[0] = 1u << 30;
  assert(!ax_stock_producer_output_check(&fence));
  current.protection_power[0] = 0x4157eu;
  current.protection_power[1] = 0x8003801eu;
  current.raw[0] |= 8;
  assert(ax_stock_producer_assess(&fence, &current, 0) == AX_REMOVAL_E_CONFLICT);
  assert(!ax_stock_producer_output_check(&fence));
  uint32_t* rejected[] = {&current.protection_power[0],
                          &current.protection_power[1],
                          &current.protection_power[2],
                          &current.priority[0],
                          &current.protection_events[1],
                          &current.protection_cpu[0],
                          &current.usb[1],
                          &current.irq_handlers[6]};
  for (uint32_t i = 0; i < sizeof rejected / sizeof rejected[0]; ++i) {
    *rejected[i] ^= 1;
    assert(ax_stock_producer_output_assess(&fence, &current) < 0);
    *rejected[i] ^= 1;
  }
  current.raw[0] &= ~8u;
  assert(ax_stock_producer_output_assess(&fence, &current) < 0);
  current.raw[0] |= 8;
  current.debug = 0x08010004u;
  current.vector = 3;
  assert(ax_stock_producer_output_assess(&fence, &current) < 0);
  current.vector = 28;
  current.raw[0] |= 1u << 28;
  assert(!ax_stock_producer_output_assess(&fence, &current));
}
#endif

static void cancelled_power_acquisition(void) {
  /* The power-live path masks LCD first; cancellation restores only its
   * known-owned sources in the established descending source order. */
  const uint32_t first[] = {30, 0, 3};
  const uint32_t restored[3][3] = {{30, 0, 0}, {30, 0, 0}, {30, 3, 0}};
  for (uint32_t at = 1; at <= 3; ++at) {
    power_profile();
    lcd_after_write = at;
    assert(ax_stock_producer_acquire_power_live(&fence, &worker) == AX_REMOVAL_E_CONFLICT);
    assert(ax_stock_producer_acquisition_cancelled(&fence));
    assert(!locked && !suspends && !resumes && !waits && writes == 2u * at);
    assert(!fence.owned[0] && !fence.owned[1]);
    assert(fence.restore_attempted[0] == fence.attempted[0]);
    assert(fence.restored[0] == fence.attempted[0]);
    assert(current.debug == 0x08010004u && current.vector == 30 && current.raw[0] == (1u << 30));
    for (uint32_t i = 0; i < at; ++i) {
      assert(source_log[i] == first[i] && !value_log[i]);
      assert(source_log[at + i] == restored[at - 1u][i] && value_log[at + i] == 1);
    }
    for (uint32_t i = 32; i <= 35; ++i)
      assert(priority_value(i) == 5);
    assert(ax_stock_producer_assess(&fence, &current, 0) == AX_REMOVAL_E_CONFLICT);
    poison();
  }
  for (uint32_t changed = 1; changed <= 8; ++changed) {
    power_profile();
    lcd_after_write = 3;
    lcd_other_change = changed;
    assert(ax_stock_producer_acquire_power_live(&fence, &worker) < 0);
    assert(writes == 3 && !fence.released && !fence.restore_attempted[0] &&
           !ax_stock_producer_acquisition_cancelled(&fence));
    poison();
  }
  power_profile();
  lcd_after_write = 3;
  lcd_worker_change = 1;
  assert(ax_stock_producer_acquire_power_live(&fence, &worker) < 0);
  assert(writes == 3 && !fence.released && !ax_stock_producer_acquisition_cancelled(&fence));
  poison();
  power_profile();
  lcd_after_write = fail_write = 3;
  assert(ax_stock_producer_acquire_power_live(&fence, &worker) == AX_REMOVAL_E_IO);
  assert(writes == 3 && fence.owned[0] == ((1u << 30) | 1u) && !fence.restore_attempted[0] &&
         !ax_stock_producer_acquisition_cancelled(&fence));
  poison();
  for (uint32_t at = 1; at <= 3; ++at) {
    power_profile();
    lcd_after_write = 3;
    fail_write = 3u + at;
    assert(ax_stock_producer_acquire_power_live(&fence, &worker) == AX_REMOVAL_E_IO);
    assert(writes == 3u + at && !fence.released &&
           !ax_stock_producer_acquisition_cancelled(&fence));
    uint32_t bit = 1u << restored[2][at - 1u];
    assert((fence.restore_attempted[0] & bit) && (fence.owned[0] & bit) &&
           !(fence.restored[0] & bit));
    poison();
    power_profile();
    lcd_after_write = 3;
    fail_capture = 4u + at;
    assert(ax_stock_producer_acquire_power_live(&fence, &worker) == AX_REMOVAL_E_IO);
    assert(writes == 3u + at && captures == fail_capture && !fence.released &&
           !ax_stock_producer_acquisition_cancelled(&fence));
    poison();
  }
  power_profile();
  lcd_after_write = 3;
  lcd_after_restore_change = 4;
  assert(ax_stock_producer_acquire_power_live(&fence, &worker) == AX_REMOVAL_E_CONFLICT);
  assert(writes == 4 && fence.owned[0] == 9 && fence.restored[0] == (1u << 30) && !fence.released &&
         !ax_stock_producer_acquisition_cancelled(&fence));
  poison();
  assert(!ax_stock_producer_acquisition_cancelled(0));
}

int main(void) {
  cancelled_power_acquisition();
#if defined(ASPEX_FINALIZER_OUTPUT)
  output_power_profile();
#endif
  power_live_lifecycle();
  setup();
  acquire();
  current.debug = 0x08010004u;
  current.vector = 28;
  current.raw[0] = 1u << 28;
  assert(!ax_stock_producer_check(&fence));
  current.debug = current.vector = current.raw[0] = 0;
  current.usb[17] ^= 0x2000u;
  assert(!ax_stock_producer_check(&fence));
  /* A legitimate owned FS level can be checked, but never restored over. */
  current.workers.fs_mutex[2] = 1;
  current.workers.fs_mutex[3] = 0xa3c4u;
  assert(!ax_stock_producer_check(&fence));
  current.workers.fs_mutex[2] = 0;
  worker_release();
  assert(!ax_stock_producer_release_readonly(&fence, &journal));
  assert(!locked && fence.released && !fence.ready && !fence.owned[0] && !fence.owned[1]);
  assert(writes == 10 && fence.restored[0] == fence.attempted[0] &&
         fence.restored[1] == fence.attempted[1]);
  for (uint32_t i = 0; i < 5; ++i)
    assert(source_log[i + 5u] == enabled[4u - i] && value_log[i + 5u] == 1);
  assert(ax_stock_producer_release_readonly(&fence, &journal) == AX_REMOVAL_E_RECOVERY);
  setup();
  acquire();
  deliver();
  assert(!ax_stock_producer_check(&fence));
  assert(fence.delivered_seen == 1 && !worker.delivered_seen);
  worker_release();
  assert(current.workers.boot.tasks[2].words[13] == 5 && worker.delivered_seen == 1);
  assert(!ax_stock_producer_release_readonly(&fence, &journal));
  assert(fence.delivered_seen == 1 && fence.released);
  delivery_history();
  setup();
  retired_last_slot();
  acquire();
  assert(!ax_stock_producer_check(&fence));
  current.timer_globals[41] = 0x2004cu;
  assert(ax_stock_producer_assess(&fence, &current, 0) == AX_REMOVAL_E_CONFLICT);
  current.timer_globals[41] = 0;
  current.timers[0][7] = 0x1234u;
  assert(ax_stock_producer_assess(&fence, &current, 0) == AX_REMOVAL_E_CONFLICT);
  current.timers[0][7] = 0x2004cu;
  drain_after = 2;
  worker_release();
  assert(waits == 2 && worker.drain_waits == 2 && writes == 5);
  assert(!ax_stock_producer_release_readonly(&fence, &journal));
  profile_rejections();
  for (uint32_t i = 1; i <= 5; ++i) {
    setup();
    fail_write = i;
    assert(ax_stock_producer_acquire(&fence, &worker) == AX_REMOVAL_E_IO);
    assert(writes == i && !resumes);
    uint32_t bit = 1u << (enabled[i - 1u] & 31u), group = enabled[i - 1u] / 32u;
    assert((fence.attempted[group] & bit) && !(fence.owned[group] & bit));
    poison();
    setup();
    acquire();
    worker_release();
    fail_write = 5u + i;
    assert(ax_stock_producer_release_readonly(&fence, &journal) == AX_REMOVAL_E_IO);
    bit = 1u << (enabled[5u - i] & 31u);
    group = enabled[5u - i] / 32u;
    assert((fence.restore_attempted[group] & bit) && (fence.owned[group] & bit) &&
           !(fence.restored[group] & bit));
    poison();
  }
  for (uint32_t i = 1; i <= 6; ++i) {
    setup();
    fail_capture = i;
    assert(ax_stock_producer_acquire(&fence, &worker) == AX_REMOVAL_E_IO);
    assert(writes == i - 1u && captures == i);
    poison();
    setup();
    acquire();
    worker_release();
    fail_capture = captures + i;
    assert(ax_stock_producer_release_readonly(&fence, &journal) == AX_REMOVAL_E_IO);
    assert(writes == 5u + i - 1u && captures == fail_capture);
    poison();
  }
  for (uint32_t i = 0; i < 5; ++i) {
    setup();
    acquire();
    if (i != 4)
      worker_release();
    if (i == 0)
      journal.lease_owned = 1;
    else if (i == 1)
      journal.owner.physical_live = 1;
    else if (i == 2)
      current.workers.fs_mutex[2] = 1;
    else if (i == 3)
      worker.poisoned = 1;
    assert(ax_stock_producer_release_readonly(&fence, &journal) < 0 && writes == 5);
    poison();
  }
  setup();
  assert(!ax_stock_producer_acquire(&fence, &worker));
  assert(ax_stock_producer_check(&fence) == AX_REMOVAL_E_RECOVERY);
  assert(writes == 5 && !suspends && !resumes);
  poison();
  setup();
  latched_after_write = 1;
  assert(ax_stock_producer_acquire(&fence, &worker) == AX_REMOVAL_E_CONFLICT);
  assert(writes == 1 && fence.owned[0] == 1 && !suspends);
  poison();
  setup();
  fail_enter = 1;
  assert(ax_stock_producer_acquire(&fence, &worker) == AX_REMOVAL_E_IO);
  assert(!writes && !captures);
  poison();
  puts("Original producer fence retains partial IRQ ownership and closes after worker drain");
  return 0;
}
