#include "stock_profile.h"
#include "ax_stock_producer_fence.h"
#include "stock_producer_native.h"
#include "stock_worker_native.h"
#include <stddef.h>

static uint32_t same(const uint32_t* a, const uint32_t* b, uint32_t count) {
  for (uint32_t i = 0; i < count; ++i)
    if (a[i] != b[i])
      return 0;
  return 1;
}
static uint32_t essential(uint32_t source) {
  return source == 13 || source == 21 || source == 28;
}
static uint32_t byte(const uint32_t* words, uint32_t index) {
  return (words[index / 4u] >> ((index & 3u) * 8u)) & 255u;
}
static uint32_t fresh_worker(const struct ax_stock_worker_continuity* w) {
  return w && !w->initialized && !w->busy && !w->ready && !w->poisoned && !w->owned &&
         !w->attempted && !w->sequence && !w->anchored && !w->delivered_seen &&
         !w->release_attempted && !w->released && !w->drain_waits && !w->first_status &&
         !w->power_live;
}
static uint32_t delivered(const struct ax_stock_producer_snapshot* s) {
  for (uint32_t i = 0; i < s->workers.boot.count && i < AX_STOCK_BOOT_TASKS; ++i)
    if (s->workers.boot.tasks[i].address == 0x18a34u)
      return s->workers.boot.tasks[i].words[13] == 3;
  return 0;
}
static int32_t workers(const struct ax_stock_producer_fence* owner,
                       const struct ax_stock_producer_snapshot* s, uint32_t closed) {
  const struct ax_stock_worker_continuity* w = owner->worker;
  if (!w || w->poisoned || w->busy)
    return AX_REMOVAL_E_RECOVERY;
  uint32_t required = owner->power_live ? 1u : 3u;
  if (!fresh_worker(w) && w->power_live != owner->power_live)
    return AX_REMOVAL_E_RECOVERY;
  if (closed) {
    if (!w->initialized || !w->anchored || w->ready || w->owned || w->attempted != required ||
        w->release_attempted != required || w->released != required || w->first_status ||
        s->workers.cache[62] != 1 || s->workers.cache[76] != UINT32_MAX ||
        s->workers.cache[77] != UINT32_MAX || s->workers.cache[73])
      return AX_REMOVAL_E_RECOVERY;
  } else if (!fresh_worker(w) &&
             (!w->initialized || !w->anchored || !w->ready || w->owned != required ||
              w->attempted != required || w->release_attempted || w->released || w->first_status))
    return AX_REMOVAL_E_RECOVERY;
  if (ax_stock_continuity_assess(w, &s->workers, w->owned, closed))
    return AX_REMOVAL_E_CONFLICT;
  if (!closed && (w->owned & 1u) && owner->delivered_seen && !delivered(s))
    return AX_REMOVAL_E_CONFLICT;
  const struct ax_stock_continuity_snapshot* native = &s->workers;
  if (native->fs_pointer != AX_STOCK(FS_MUTEX) || native->fs_mutex[0] != 0x4d555445u ||
      native->fs_mutex[2] > (!closed && w->owned == required ? 1u : 0u) ||
      (native->fs_mutex[2] && native->fs_mutex[3] != AX_STOCK(MAIN_THREAD)) ||
      native->nand_mutex[0] != 0x4d555445u || native->nand_mutex[2] ||
      native->heap_mutex[0] != 0x4d555445u || native->heap_mutex[2])
    return AX_REMOVAL_E_CONFLICT;
  return 0;
}
static int32_t timers(const struct ax_stock_producer_fence* owner,
                      const struct ax_stock_producer_snapshot* s, uint32_t closed) {
  const uint32_t* g = s->timer_globals;
  if (g[0] != 0x1bdccu || g[1] != 1024 || g[2] != 0x1be68u || g[3] || g[5] || g[6] || g[7] != 3 ||
      g[8] != 0x20044u || g[9] != 0x1bd4cu || g[10] < 0x1bd4cu || g[10] > 0x1bdc8u || (g[10] & 3u))
    return AX_REMOVAL_E_CONFLICT;
  static const uint32_t shape[3][5] = {
      {0x24f29u, 0, 0, 0x1f0e0u, 0x1a688u},
      {0x2bab5u, 0, 3, 0x1a688u, 0x20044u},
      {AX_STOCK(PERIODIC_TIMER_CALLBACK), 1, 200, 0x20044u, 0x1f0e0u},
  };
  for (uint32_t i = 0; i < 3; ++i) {
    const uint32_t* t = s->timers[i];
    if (t[0] != 0x4154494du || !t[1] || t[4] != shape[i][0] || t[5] != shape[i][1] ||
        t[3] != shape[i][2] || t[9] != shape[i][3] || t[10] != shape[i][4])
      return AX_REMOVAL_E_CONFLICT;
    if (i && (t[8] || t[2] != shape[i][2]))
      return AX_REMOVAL_E_CONFLICT;
    if (owner->anchored) {
      const uint32_t* old = owner->anchor.timers[i];
      if (i ? !same(t, old, 11) : t[1] != old[1])
        return AX_REMOVAL_E_CONFLICT;
    }
  }
  const uint32_t* cache = s->timers[0];
  /* This is the same ATIM embedded in the complete cache lifecycle capture. */
  if (!same(cache, s->workers.cache + 65, 11) || (closed && cache[8]))
    return AX_REMOVAL_E_CONFLICT;
  uint32_t active = cache[8] != 0;
  if (active && (cache[8] < 0x1bd4cu || cache[8] > 0x1bdc8u || (cache[8] & 3u) || !cache[2] ||
                 cache[6] != 0x2004cu || cache[7] != 0x2004cu))
    return AX_REMOVAL_E_CONFLICT;
  for (uint32_t i = 0; i < 32; ++i) {
    uint32_t slot = 0x1bd4cu + i * 4u;
    if (g[11u + i] != (active && cache[8] == slot ? 0x2004cu : 0u))
      return AX_REMOVAL_E_CONFLICT;
  }
  return 0;
}
static int32_t interrupts(const struct ax_stock_producer_fence* owner,
                          const struct ax_stock_producer_snapshot* s, uint32_t closed,
                          uint32_t output) {
  /* The legacy model profile has no FIQ routes. The separate power-live
   * profile retains all four exact original routes and both delivery enables. */
  uint32_t invalid_control = owner->power_live
                                 ? s->control != 0x700f0u
                                 : (s->control & 0xc01000ffu) || !(s->control & 0x10000u);
  /* RAW observes the peripheral line, independently of the priority enable.
   * The original periodic LCD timer may assert while source 30 is owned and
   * disabled. This does not authorize an already latched vector. During the
   * read-only close, an actually restored source may become pending before
   * the critical section returns; all filesystem/worker owners are then gone.
   * Never acknowledge or clear the original request to obtain this state. */
  uint32_t timer_bit = 1u << 30;
  uint32_t deferred_timer = owner->power_live && owner->anchored &&
                            ((owner->owned[0] | (closed ? owner->restored[0] : 0u)) & timer_bit);
  uint32_t allowed_raw = 0x10202000u | (deferred_timer ? timer_bit : 0u);
  /* Only the separate successful-terminal export caller supplies output=1.
   * Physical VBUS source3 stays disabled and may be raw, never selected. */
  allowed_raw |= output ? 8u : 0u;
  if (invalid_control || (owner->anchored && s->control != owner->anchor.control) ||
      (s->debug & 0xf06e0000u) || (s->raw[0] & ~allowed_raw) || s->raw[1])
    return AX_REMOVAL_E_CONFLICT;
  if (owner->power_live && (byte(s->irq_flags, 30) != 0x30u || s->irq_handlers[60] != 0x2d3ddu ||
                            s->irq_handlers[61] != 0x1c630u ||
                            byte(s->priority, 30) != ((owner->owned[0] & timer_bit) ? 3u : 7u)))
    return AX_REMOVAL_E_CONFLICT;
  uint32_t fsm = s->debug & 65535u;
  if (fsm != 0 && fsm != 4)
    return AX_REMOVAL_E_CONFLICT;
  if (fsm == 4) {
    uint32_t restored_timer = closed && deferred_timer && s->vector == 30 &&
                              (owner->restored[0] & timer_bit) && !(owner->owned[0] & timer_bit);
    if (!(s->debug & 0x10000u) || (!essential(s->vector) && !restored_timer) ||
        ((s->debug >> 24) & 15u) != ((s->vector == 28 || restored_timer) ? 8u : 1u))
      return AX_REMOVAL_E_CONFLICT;
  } else if ((s->debug & 0x10000u) || s->vector || (s->debug & 0x0f000000u))
    return AX_REMOVAL_E_CONFLICT;
  for (uint32_t i = 0; i < 64; ++i) {
    uint32_t p = byte(s->priority, i);
    if (p & ~7u) /* software-pending and all reserved bits remain clear */
      return AX_REMOVAL_E_CONFLICT;
    if (essential(i)) {
      uint32_t function = i == 13 ? 0x2552du : i == 21 ? 0x2557fu : AX_STOCK(TICK_IRQ_HANDLER);
      uint32_t argument = i == 28 ? 0x1c610u : 0x22024u;
      uint32_t flag = owner->power_live && i == 28 ? 0x30u : 0u;
      if (p != (i == 28 ? 7u : 4u) || byte(s->irq_flags, i) != flag ||
          s->irq_handlers[i * 2u] != function || s->irq_handlers[i * 2u + 1u] != argument)
        return AX_REMOVAL_E_CONFLICT;
    }
    if (owner->anchored) {
      uint32_t before = byte(owner->anchor.priority, i), bit = 1u << (i & 31u);
      uint32_t expected = before & ~((owner->owned[i / 32u] & bit) ? 4u : 0u);
      if (p != expected)
        return AX_REMOVAL_E_CONFLICT;
    }
  }
  if (owner->anchored && (!same(s->irq_flags, owner->anchor.irq_flags, 16) ||
                          !same(s->irq_handlers, owner->anchor.irq_handlers, 128) ||
                          !same(s->lcd_callbacks, owner->anchor.lcd_callbacks, 2)))
    return AX_REMOVAL_E_CONFLICT;
  return 0;
}
static int32_t protection(const struct ax_stock_producer_fence* owner,
                          const struct ax_stock_producer_snapshot* s, uint32_t output) {
  if (!owner->power_live)
    return 0;
  static const uint32_t cpu[4] = {0x5307fu, 0x800c0000u, 1u, 0x7fcu};
  static const uint32_t vectors[20] = {0xea000006u,
                                       0xe59ff024u,
                                       0xe59ff024u,
                                       0xe59ff024u,
                                       0xe59ff024u,
                                       0xe59ff024u,
                                       0xe59ff024u,
                                       0xe59ff024u,
                                       0xe59fd000u,
                                       0xe59ff000u,
                                       0x23ce0u,
                                       0xffff0020u,
                                       AX_STOCK(UNDEFINED_VECTOR),
                                       AX_STOCK(SUPERVISOR_VECTOR),
                                       0x246dcu,
                                       0x24550u,
                                       0u,
                                       AX_STOCK(IRQ_VECTOR),
                                       AX_STOCK(FIQ_VECTOR),
                                       0u};
  static const uint32_t subscriptions[6] = {0x4160000u, AX_STOCK(POWER_SUBSCRIBER_416),
                                            0x4170000u, AX_STOCK(POWER_SUBSCRIBER_417),
                                            0x4190000u, AX_STOCK(POWER_SUBSCRIBER_419)};
  uint32_t power = s->protection_power[0] == 0x4156cu && s->protection_power[1] == 0x80004001u;
  if (output) {
    uint32_t connected =
        s->protection_power[0] == 0x4157eu && s->protection_power[1] == 0x8003801eu;
    power = (power && !(s->raw[0] & 8u)) || (connected && (s->raw[0] & 8u));
  }
  if (!same(s->protection_cpu, cpu, 4) || !same(s->protection_vectors, vectors, 20) ||
      s->protection_events[0] != 1 || !same(s->protection_events + 1, subscriptions, 6) || !power ||
      s->protection_power[2] != 2)
    return AX_REMOVAL_E_CONFLICT;
  for (uint32_t i = 3; i < 20; ++i)
    if (s->protection_events[1u + i * 2u] != 2 || s->protection_events[2u + i * 2u])
      return AX_REMOVAL_E_CONFLICT;
  for (uint32_t i = 41; i < 61; ++i)
    if (s->protection_events[i])
      return AX_REMOVAL_E_CONFLICT;
  /* The original 0x415 dispatcher has no subscribers in this early-boot
   * profile. It takes and releases only these two original event mutexes;
   * the PMI stays schedulable throughout filesystem ownership and drainage. */
  static const uint32_t mutexes[22] = {0x4d555445u,
                                       AX_STOCK(POWER_EVENT_MUTEX_NAME),
                                       0,
                                       0x1f3f8u,
                                       1,
                                       3,
                                       3,
                                       0,
                                       0,
                                       0x1f810u,
                                       0x1f03cu,
                                       0x4d555445u,
                                       AX_STOCK(POWER_PENDING_MUTEX_NAME),
                                       0,
                                       0x1f3f8u,
                                       1,
                                       3,
                                       3,
                                       0,
                                       0,
                                       0x1f4b0u,
                                       0x1f7e4u};
  if (!same(s->protection_mutexes, mutexes, 22))
    return AX_REMOVAL_E_CONFLICT;
  return 0;
}
static int32_t other_controllers(const struct ax_stock_producer_fence* owner,
                                 const struct ax_stock_producer_snapshot* s) {
  for (uint32_t c = 0; c < 2; ++c) {
    /* A frozen channel can retain a deferred completion after GPMI clears
     * BUSY. Admit only unfrozen normal state or the untouched reset state;
     * this candidate never changes either controller's configuration. */
    if ((s->dma_config[c] && s->dma_config[c] != 0xc0000000u) ||
        (s->dma_control[c] & 0xffff00ffu) ||
        (owner->anchored && (s->dma_config[c] != owner->anchor.dma_config[c] ||
                             s->dma_control[c] != owner->anchor.dma_control[c])))
      return AX_REMOVAL_E_CONFLICT;
    for (uint32_t i = 0; i < 8; ++i) {
      const uint32_t* d = s->dma[c][i];
      /* No queued descriptor, semaphore, transfer bytes or nonempty FIFO.
       * No acknowledgement/flush/reset operation is used to obtain this. */
      if (d[0] || d[1] || d[2] != 0x00a00000u || d[3])
        return AX_REMOVAL_E_CONFLICT;
    }
  }
  /* GPMI DEBUG_BUSY also covers a pending wait-for-ready completion even
   * when another command has changed CTRL0. LCD never requests DMA here. */
  if ((s->gpmi & 0xe0000000u) || (s->gpmi_debug & 128u) || s->ecc != 0x100u ||
      (s->lcd[0] & 0x10000u) || (s->lcd[1] & 0x4a000000u))
    return AX_REMOVAL_E_CONFLICT;
  for (uint32_t i = 0; i < 4; ++i)
    if (s->dcp_sema[i])
      return AX_REMOVAL_E_CONFLICT;
  if (s->dcp_csc & 1u)
    return AX_REMOVAL_E_CONFLICT;
  if (owner->anchored && s->dcp_csc != owner->anchor.dcp_csc)
    return AX_REMOVAL_E_CONFLICT;
  return 0;
}
static int32_t controllers(const struct ax_stock_producer_fence* owner,
                           const struct ax_stock_producer_snapshot* s) {
  int32_t status = other_controllers(owner, s);
  if (status)
    return status;
  /* Exact stopped, never-bound original device-controller configuration. */
  for (uint32_t i = 0; i < 17; ++i)
    if (s->usb[i] != (i == 0 ? 0x80000u : i == 9 ? 0x800080u : 0u))
      return AX_REMOVAL_E_CONFLICT;
  /* The original model's free-running 1 ms OTG input bit can toggle, while
   * every OTG interrupt enable stays off. No status bit is acknowledged. */
  if ((s->usb[17] & ~0x2000u) != 0x200020u)
    return AX_REMOVAL_E_CONFLICT;
  if (owner->anchored &&
      (!same(s->usb, owner->anchor.usb, 17) || s->dcp_csc != owner->anchor.dcp_csc))
    return AX_REMOVAL_E_CONFLICT;
  return 0;
}
int32_t ax_stock_producer_assess(const struct ax_stock_producer_fence* owner,
                                 const struct ax_stock_producer_snapshot* s, uint32_t closed) {
  if (!owner || !s || closed > 1 || owner->power_live > 1)
    return AX_REMOVAL_E_ARGUMENT;
  int32_t status = workers(owner, s, closed);
  if (!status)
    status = timers(owner, s, closed);
  if (!status)
    status = interrupts(owner, s, closed, 0);
  if (!status)
    status = protection(owner, s, 0);
  if (!status)
    status = controllers(owner, s);
  return status;
}
#if defined(ASPEX_FINALIZER_OUTPUT)
int32_t ax_stock_producer_output_assess(const struct ax_stock_producer_fence* owner,
                                        const struct ax_stock_producer_snapshot* s) {
  if (!owner || !s || owner->power_live != 1)
    return AX_REMOVAL_E_ARGUMENT;
  int32_t status = workers(owner, s, 0);
  if (!status)
    status = timers(owner, s, 0);
  if (!status)
    status = interrupts(owner, s, 0, 1);
  if (!status)
    status = protection(owner, s, 1);
  if (!status)
    status = other_controllers(owner, s);
  /* The new polled owner keeps hardware USB interrupts disabled. Its DMA
   * page/list/EP0 register bounds are verified by the separate native owner. */
  if (!status && s->usb[1])
    status = AX_REMOVAL_E_CONFLICT;
  return status;
}
#endif
static int32_t fail(struct ax_stock_producer_fence* s, int32_t status) {
  if (!s->poisoned)
    s->first_status = status;
  s->poisoned = 1;
  s->busy = s->ready = 0;
  return status;
}
static int32_t sample(struct ax_stock_producer_fence* s, uint32_t closed) {
  if (ax_spf_capture(&s->snapshot))
    return AX_REMOVAL_E_IO;
  ++s->sequence;
  int32_t status = ax_stock_producer_assess(s, &s->snapshot, closed);
  /* Producer checks do not mutate the separate worker owner. Remember this
   * history only after the complete worker/timer/controller sample passes. */
  if (!status && !closed && (s->worker->owned & 1u))
    s->delivered_seen |= delivered(&s->snapshot);
  return status;
}

/* A failed acquisition may return to the original dispatcher only when its
 * sole conflict is the original LCD request arriving inside our critical
 * section. This never admits that request into a held producer fence. */
static uint32_t cancel_field(size_t offset, size_t start, size_t length) {
  return offset >= start && offset - start < length;
}
static uint32_t late_lcd_only(const struct ax_stock_producer_fence* s) {
  const struct ax_stock_producer_snapshot* a = &s->anchor;
  const struct ax_stock_producer_snapshot* b = &s->snapshot;
  const uint32_t timer_bit = 1u << 30;
  if (!s->power_live || !s->anchored || !fresh_worker(s->worker) || a->debug || a->vector ||
      (a->raw[0] & timer_bit) || !(byte(a->priority, 30) & 4u) || b->debug != 0x08010004u ||
      b->vector != 30 || b->raw[0] != (a->raw[0] | timer_bit))
    return 0;
  for (uint32_t i = 0; i < 64; ++i) {
    uint32_t bit = 1u << (i & 31u);
    uint32_t owned = s->owned[i / 32u] & bit;
    uint32_t before = byte(a->priority, i);
    if (owned && (essential(i) || (i >= 32 && i <= 35) || !(before & 4u)))
      return 0;
    if (byte(b->priority, i) != (before & ~(owned ? 4u : 0u)))
      return 0;
  }
  const unsigned char* before = (const unsigned char*)a;
  const unsigned char* after = (const unsigned char*)b;
  for (size_t i = 0; i < sizeof *a; ++i) {
    if (cancel_field(i, offsetof(struct ax_stock_producer_snapshot, debug), sizeof a->debug) ||
        cancel_field(i, offsetof(struct ax_stock_producer_snapshot, vector), sizeof a->vector) ||
        cancel_field(i, offsetof(struct ax_stock_producer_snapshot, raw), sizeof a->raw[0]) ||
        cancel_field(i, offsetof(struct ax_stock_producer_snapshot, priority), sizeof a->priority))
      continue;
    if (before[i] != after[i])
      return 0;
  }
  return 1;
}
static int32_t cancel_late_lcd(struct ax_stock_producer_fence* s) {
  /* The caller still owns the same IRQ critical section. No worker, journal
   * or filesystem acquisition has started; every disable has a known result. */
  if (!s->initialized || !s->busy || s->ready || s->poisoned || s->released || s->delivered_seen ||
      s->first_status || !s->anchored || !(s->owned[0] | s->owned[1]) ||
      s->attempted[0] != s->owned[0] || s->attempted[1] != s->owned[1] || s->restore_attempted[0] ||
      s->restore_attempted[1] || s->restored[0] || s->restored[1] || !late_lcd_only(s))
    return AX_REMOVAL_E_CONFLICT;
  for (uint32_t n = 64; n; --n) {
    uint32_t i = n - 1u, group = i / 32u, bit = 1u << (i & 31u);
    if (!(s->owned[group] & bit))
      continue;
    s->restore_attempted[group] |= bit;
    if (ax_spf_enable(i, 1) != 0)
      return AX_REMOVAL_E_IO;
    s->restored[group] |= bit;
    s->owned[group] &= ~bit;
    if (ax_spf_capture(&s->snapshot))
      return AX_REMOVAL_E_IO;
    ++s->sequence;
    if (!late_lcd_only(s))
      return AX_REMOVAL_E_CONFLICT;
  }
  /* The acquisition still fails. The released+poisoned combination records a
   * completed cancellation, not a successful worker/filesystem lifecycle. */
  s->released = 1;
  return 0;
}
uint32_t ax_stock_producer_acquisition_cancelled(const struct ax_stock_producer_fence* s) {
  return s && s->initialized && s->anchored && s->released && s->poisoned && !s->busy &&
         !s->ready && s->first_status == AX_REMOVAL_E_CONFLICT && s->power_live == 1 &&
         !s->delivered_seen && fresh_worker(s->worker) && !(s->owned[0] | s->owned[1]) &&
         (s->attempted[0] | s->attempted[1]) && s->restore_attempted[0] == s->attempted[0] &&
         s->restore_attempted[1] == s->attempted[1] && s->restored[0] == s->attempted[0] &&
         s->restored[1] == s->attempted[1] && late_lcd_only(s);
}

static int32_t acquire(struct ax_stock_producer_fence* s,
                       const struct ax_stock_worker_continuity* worker, uint32_t power_live) {
  if (!s || !worker)
    return AX_REMOVAL_E_ARGUMENT;
  if (s->initialized || s->busy || s->ready || s->poisoned || s->sequence || s->anchored ||
      s->released || s->delivered_seen || s->first_status || s->worker || s->attempted[0] ||
      s->attempted[1] || s->owned[0] || s->owned[1] || s->restore_attempted[0] ||
      s->restore_attempted[1] || s->restored[0] || s->restored[1] || s->power_live ||
      !fresh_worker(worker))
    return AX_REMOVAL_E_RECOVERY;
  s->initialized = s->busy = 1;
  s->worker = worker;
  s->power_live = power_live;
  uint32_t saved;
  if (ax_swl_enter(&saved))
    return fail(s, AX_REMOVAL_E_IO);
  int32_t status = sample(s, 0);
  if (!status) {
    s->anchor = s->snapshot;
    s->anchored = 1;
  }
  for (uint32_t step = 0; step < 64 && !status; ++step) {
    /* The power-live LCD timer keeps advancing while CPU IRQ delivery is
     * masked. Disable its source before spending time sampling other owned
     * sources. An already latched vector still fails the unchanged checks. */
    uint32_t i = power_live ? (step == 0 ? 30u : step <= 30u ? step - 1u : step) : step;
    /* FIQ sources 32..35 are left completely untouched, including their
     * ordinary priority bytes. Routing itself is held in ICOLL_CTRL. */
    if (essential(i) || (power_live && i >= 32 && i <= 35) || !(byte(s->anchor.priority, i) & 4u))
      continue;
    uint32_t bit = 1u << (i & 31u), group = i / 32u;
    s->attempted[group] |= bit;
    if (ax_spf_enable(i, 0) != 1)
      status = AX_REMOVAL_E_IO;
    else {
      s->owned[group] |= bit;
      status = sample(s, 0);
    }
  }
  if (status == AX_REMOVAL_E_CONFLICT && late_lcd_only(s)) {
    int32_t cancellation = cancel_late_lcd(s);
    if (cancellation)
      status = cancellation;
  }
  ax_swl_leave(saved);
  if (status)
    return fail(s, status);
  s->busy = 0;
  s->ready = 1;
  return 0;
}
int32_t ax_stock_producer_acquire(struct ax_stock_producer_fence* s,
                                  const struct ax_stock_worker_continuity* worker) {
  return acquire(s, worker, 0);
}
int32_t ax_stock_producer_acquire_power_live(struct ax_stock_producer_fence* s,
                                             const struct ax_stock_worker_continuity* worker) {
  return acquire(s, worker, 1);
}
static int32_t start(struct ax_stock_producer_fence* s, uint32_t* saved) {
  if (!s)
    return AX_REMOVAL_E_ARGUMENT;
  if (!s->initialized || s->busy || !s->ready || s->poisoned || !s->anchored || s->released ||
      s->restore_attempted[0] || s->restore_attempted[1] || s->restored[0] || s->restored[1] ||
      s->attempted[0] != s->owned[0] || s->attempted[1] != s->owned[1])
    return AX_REMOVAL_E_RECOVERY;
  s->busy = 1;
  return ax_swl_enter(saved) ? fail(s, AX_REMOVAL_E_IO) : 0;
}
int32_t ax_stock_producer_check(struct ax_stock_producer_fence* s) {
  uint32_t saved;
  int32_t status = start(s, &saved);
  if (status)
    return status;
  status = fresh_worker(s->worker) ? AX_REMOVAL_E_RECOVERY : sample(s, 0);
  ax_swl_leave(saved);
  if (status)
    return fail(s, status);
  s->busy = 0;
  return 0;
}
#if defined(ASPEX_FINALIZER_OUTPUT)
int32_t ax_stock_producer_output_check(struct ax_stock_producer_fence* s) {
  uint32_t saved;
  int32_t status = start(s, &saved);
  if (status)
    return status;
  if (ax_spf_capture(&s->snapshot))
    status = AX_REMOVAL_E_IO;
  else {
    ++s->sequence;
    status = ax_stock_producer_output_assess(s, &s->snapshot);
    if (!status)
      s->delivered_seen |= delivered(&s->snapshot);
  }
  ax_swl_leave(saved);
  if (status)
    return fail(s, status);
  s->busy = 0;
  return 0;
}
#endif
int32_t ax_stock_producer_release_readonly(struct ax_stock_producer_fence* s,
                                           const struct ax_stock_journal* journal) {
  uint32_t saved;
  int32_t status = start(s, &saved);
  if (status)
    return status;
  if (!journal || !ax_stock_journal_quiescent(journal) || journal->lease_owned ||
      journal->thread != AX_STOCK(MAIN_THREAD))
    status = AX_REMOVAL_E_RECOVERY;
  if (!status)
    status = sample(s, 1);
  s->ready = 0;
  for (uint32_t n = 64; n && !status; --n) {
    uint32_t i = n - 1u, group = i / 32u, bit = 1u << (i & 31u);
    if (!(s->owned[group] & bit))
      continue;
    s->restore_attempted[group] |= bit;
    if (ax_spf_enable(i, 1) != 0)
      status = AX_REMOVAL_E_IO;
    else {
      s->restored[group] |= bit;
      s->owned[group] &= ~bit;
      status = sample(s, 1);
    }
  }
  ax_swl_leave(saved);
  if (status)
    return fail(s, status);
  s->busy = 0;
  s->released = 1;
  return 0;
}
