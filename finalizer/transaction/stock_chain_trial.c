#include "ax_stock_chain.h"
#ifdef ASPEX_STOCK_BOOT_QUIET
#include "ax_stock_boot_quiet.h"
#endif
#ifdef ASPEX_STOCK_WORKER_LEASE
#include "ax_stock_worker_lease.h"
#endif
#ifdef ASPEX_STOCK_WORKER_CONTINUITY
#include "ax_stock_worker_continuity.h"
#endif
#ifdef ASPEX_STOCK_PRODUCER_FENCE
#include "ax_stock_producer_fence.h"
#if defined(ASPEX_STOCK_POWER_LIVE) && defined(ASPEX_STOCK_TREE_TRIAL)
#include "stock_boot_quiet_native.h"
#include "ax_sha256.h"
#endif
#endif
#include "stock_journal_native.h"
#ifdef ASPEX_STOCK_TREE_TRIAL
int32_t ax_stock_tree_trial(struct ax_stock_chain*, struct ax_stock_producer_fence*,
                            struct ax_stock_chain_link*, uint32_t, const uint8_t[32]);
int32_t ax_stock_tree_trial_root_file(struct ax_stock_producer_fence*, int32_t, uint32_t, uint32_t,
                                      uint32_t, const uint8_t[32]);
#endif

/* Natural early-F read-only allocation census. No journal record is created
 * and no data/metadata mutation callback is reachable. The frozen complete
 * content capture is checked independently against these actual raw slots.
 * A later transaction must supply its real backup/plan/exclusion bindings. */
struct ax_stock_chain_trial_state {
  uint32_t stage;
  int32_t status;
  uint32_t index, token[2], count, files;
  uint8_t raw[32];
  struct ax_stock_chain_geometry geometry;
  struct ax_stock_journal owner;
  struct ax_stock_chain chain;
  uint32_t directory_live, directory_close_attempted, unknown_open_owner;
  int32_t directory;
};
struct ax_stock_chain_trial_state ax_stock_chain_trial_state;
#ifdef ASPEX_STOCK_BOOT_QUIET
struct ax_stock_boot_quiet ax_stock_chain_boot_quiet;
#endif
#ifdef ASPEX_STOCK_WORKER_LEASE
struct ax_stock_worker_lease ax_stock_chain_worker_lease;
#endif
#ifdef ASPEX_STOCK_WORKER_CONTINUITY
struct ax_stock_worker_continuity ax_stock_chain_worker_continuity;
#endif
#ifdef ASPEX_STOCK_PRODUCER_FENCE
struct ax_stock_producer_fence ax_stock_chain_producer_fence;
#if defined(ASPEX_STOCK_POWER_LIVE) && defined(ASPEX_STOCK_TREE_TRIAL)
/* Bounded evidence for the one cancelled attempt. The original failure is
 * not reclassified as acquisition success and its snapshots remain hashed. */
struct ax_stock_chain_cancelled_state {
  uint32_t cancelled, sequence;
  int32_t first_status;
  uint32_t attempted[2], owned[2], restore_attempted[2], restored[2];
  uint32_t anchor[5], restored_snapshot[5], returned_cpsr;
  uint8_t anchor_sha256[32], restored_sha256[32];
};
struct ax_stock_chain_cancelled_state ax_stock_chain_producer_cancelled;
static void preserve_cancelled(const struct ax_stock_producer_fence* p) {
  struct ax_stock_chain_cancelled_state* c = &ax_stock_chain_producer_cancelled;
  c->cancelled = ax_stock_producer_acquisition_cancelled(p);
  c->sequence = p->sequence;
  c->first_status = p->first_status;
  for (uint32_t i = 0; i < 2; ++i) {
    c->attempted[i] = p->attempted[i];
    c->owned[i] = p->owned[i];
    c->restore_attempted[i] = p->restore_attempted[i];
    c->restored[i] = p->restored[i];
  }
  c->anchor[0] = p->anchor.control;
  c->anchor[1] = p->anchor.debug;
  c->anchor[2] = p->anchor.vector;
  c->restored_snapshot[0] = p->snapshot.control;
  c->restored_snapshot[1] = p->snapshot.debug;
  c->restored_snapshot[2] = p->snapshot.vector;
  for (uint32_t i = 0; i < 2; ++i) {
    c->anchor[i + 3] = p->anchor.raw[i];
    c->restored_snapshot[i + 3] = p->snapshot.raw[i];
  }
  __asm__ volatile("mrs %0, cpsr" : "=r"(c->returned_cpsr));
  struct ax_sha256 hash;
  ax_sha256_begin(&hash);
  ax_sha256_update(&hash, &p->anchor, sizeof p->anchor);
  ax_sha256_end(&hash, c->anchor_sha256);
  ax_sha256_begin(&hash);
  ax_sha256_update(&hash, &p->snapshot, sizeof p->snapshot);
  ax_sha256_end(&hash, c->restored_sha256);
}
#endif
#endif
#define TRIAL_LINKS 8192u
struct ax_stock_chain_link ax_stock_chain_trial_links[TRIAL_LINKS];
__attribute__((noinline)) void
ax_stock_chain_trial_record(const struct ax_stock_chain_trial_state* state) {
  __asm__ volatile("" : : "r"(state) : "memory");
}
static uint32_t word(const uint8_t* p) {
  return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}
static int32_t recorded(uint32_t stage, int32_t status) {
  ax_stock_chain_trial_state.stage = stage;
  ax_stock_chain_trial_state.status = status;
  ax_stock_chain_trial_record(&ax_stock_chain_trial_state);
  return status;
}
#ifdef ASPEX_STOCK_PRODUCER_FENCE
static int32_t producer_check(void) {
  int32_t status = ax_stock_producer_check(&ax_stock_chain_producer_fence);
  return status ? recorded(16, status) : 0;
}
#endif
int32_t ax_stock_chain_trial(void) {
  static const uint8_t transaction[16] = {'M', 'O', 'D', 'E', 'L', '-', 'C', 'H',
                                          'A', 'I', 'N', '-', '0', '0', '0', '1'};
  struct ax_stock_chain_trial_state* s = &ax_stock_chain_trial_state;
  if (s->stage)
    return AX_REMOVAL_E_RECOVERY;
  int32_t status;
#ifdef ASPEX_STOCK_BOOT_QUIET
  status = ax_stock_boot_quiet_begin(&ax_stock_chain_boot_quiet);
  if (recorded(7, status))
    return status;
#endif
#ifdef ASPEX_STOCK_WORKER_LEASE
  status = ax_stock_worker_acquire(&ax_stock_chain_worker_lease);
  if (recorded(9, status))
    return status;
#endif
#ifdef ASPEX_STOCK_PRODUCER_FENCE
#ifdef ASPEX_STOCK_POWER_LIVE
  status = ax_stock_producer_acquire_power_live(&ax_stock_chain_producer_fence,
                                                &ax_stock_chain_worker_continuity);
#ifdef ASPEX_STOCK_TREE_TRIAL
  if (status && ax_stock_producer_acquisition_cancelled(&ax_stock_chain_producer_fence)) {
    preserve_cancelled(&ax_stock_chain_producer_fence);
    /* Acquire has restored the original CPSR and every enable it changed.
     * Give the original ISR/PMI one normal tick before the only fresh retry. */
    status = ax_sbq_wait_one_tick();
    if (status)
      return recorded(15, status);
    ax_stock_chain_producer_fence = (struct ax_stock_producer_fence){0};
    status = ax_stock_producer_acquire_power_live(&ax_stock_chain_producer_fence,
                                                  &ax_stock_chain_worker_continuity);
  }
#endif
#else
  status =
      ax_stock_producer_acquire(&ax_stock_chain_producer_fence, &ax_stock_chain_worker_continuity);
#endif
  if (recorded(15, status))
    return status;
#endif
#ifdef ASPEX_STOCK_WORKER_CONTINUITY
#ifdef ASPEX_STOCK_POWER_LIVE
  status = ax_stock_continuity_acquire_power_live(&ax_stock_chain_worker_continuity);
#else
  status = ax_stock_continuity_acquire(&ax_stock_chain_worker_continuity);
#endif
  if (recorded(12, status))
    return status;
#endif
#ifdef ASPEX_STOCK_PRODUCER_FENCE
  status = ax_stock_producer_check(&ax_stock_chain_producer_fence);
  if (recorded(16, status))
    return status;
#endif
  status = ax_stock_journal_acquire(&s->owner, transaction);
  if (recorded(1, status))
    return status;
  status = ax_stock_chain_init(&s->chain, &s->owner);
  s->geometry = s->chain.geometry;
  if (recorded(2, status))
    return status;
#ifdef ASPEX_STOCK_PRODUCER_FENCE
  if ((status = producer_check()))
    return status;
#endif
  uint8_t entry[40] = {0};
  s->directory = ax_sj_first(entry);
  if (s->directory < 0) {
    s->unknown_open_owner = 1;
    return recorded(3, AX_REMOVAL_E_IO);
  }
  s->directory_live = 1;
  status = AX_REMOVAL_E_RANGE;
  for (s->index = 0; s->index < 65536u; ++s->index) {
#ifdef ASPEX_STOCK_PRODUCER_FENCE
    if ((status = producer_check()))
      return status;
#endif
    uint64_t token = ax_sj_raw_slot(s->directory, s->index, s->raw);
    s->token[0] = (uint32_t)token;
    s->token[1] = (uint32_t)(token >> 32);
#ifdef ASPEX_STOCK_PRODUCER_FENCE
    if ((status = producer_check()))
      return status;
#endif
    if (!token || s->token[1] & 0x80000000u) {
      status = AX_REMOVAL_E_IO;
      break;
    }
    s->count = 0;
    if (!s->raw[0]) {
      status = 0;
      recorded(4, 0);
      break;
    }
    if (s->raw[0] == 0xe5u || s->raw[11] == 15u) {
      recorded(4, 0);
      continue;
    }
    if (s->raw[11] & 0x08u) {
      status = AX_REMOVAL_E_CONFLICT;
      break;
    }
    uint32_t cluster = (uint32_t)s->raw[26] | (uint32_t)s->raw[27] << 8 |
                       (uint32_t)s->raw[20] << 16 | (uint32_t)s->raw[21] << 24;
    uint32_t directory = s->raw[11] & 0x10u;
    /* A directory's zero size does not mean an empty allocation chain. This
     * read-only root census records its raw identity and complete own chain;
     * it neither traverses children nor grants removal/inventory admission. */
    if (directory && (!cluster || word(s->raw + 28))) {
      status = AX_REMOVAL_E_CONFLICT;
      break;
    }
    status = ax_stock_chain_collect(&s->chain, cluster, word(s->raw + 28),
                                    ax_stock_chain_trial_links, TRIAL_LINKS);
#ifdef ASPEX_STOCK_PRODUCER_FENCE
    int32_t guarded = producer_check();
    if (guarded)
      return guarded;
#endif
    s->count = s->chain.count;
    if (recorded(4, status))
      break;
#ifdef ASPEX_STOCK_TREE_TRIAL
    if (directory) {
      status = ax_stock_tree_trial(&s->chain, &ax_stock_chain_producer_fence,
                                   ax_stock_chain_trial_links, TRIAL_LINKS, s->raw);
      if (status)
        break;
    } else {
      status = ax_stock_tree_trial_root_file(&ax_stock_chain_producer_fence, s->directory, s->index,
                                             s->token[0], s->token[1], s->raw);
      if (status)
        break;
    }
#endif
    if (!directory)
      ++s->files;
  }
  if (s->index == 65536u && !status)
    status = AX_REMOVAL_E_RANGE;
  /* One final directory close remains valid after a read failure. The first
   * failure still poisons the whole lifecycle, so it cannot release the FS
   * owner merely because this one close succeeded. */
#ifdef ASPEX_STOCK_PRODUCER_FENCE
  int32_t guarded = producer_check();
  if (guarded)
    return guarded;
#endif
  s->directory_close_attempted = 1;
  int32_t closed = ax_sj_close(s->directory);
  if (!closed)
    s->directory_live = 0;
#ifdef ASPEX_STOCK_PRODUCER_FENCE
  guarded = producer_check();
  if (guarded)
    return guarded;
#endif
  if (status || closed)
    return recorded(5, status ? status : AX_REMOVAL_E_IO);
  status = ax_stock_journal_release(&s->owner);
  if (recorded(6, status))
    return status;
#ifdef ASPEX_STOCK_PRODUCER_FENCE
  status = ax_stock_producer_check(&ax_stock_chain_producer_fence);
  if (recorded(17, status))
    return status;
#endif
#ifdef ASPEX_STOCK_WORKER_LEASE
  status = ax_stock_worker_check(&ax_stock_chain_worker_lease);
  if (recorded(10, status))
    return status;
  status = ax_stock_worker_release(&ax_stock_chain_worker_lease);
  if (recorded(11, status))
    return status;
#endif
#ifdef ASPEX_STOCK_WORKER_CONTINUITY
  status = ax_stock_continuity_check(&ax_stock_chain_worker_continuity);
  if (recorded(13, status))
    return status;
  if (s->directory_live || s->unknown_open_owner || !s->directory_close_attempted)
    return recorded(14, AX_REMOVAL_E_RECOVERY);
  status = ax_stock_continuity_release(&ax_stock_chain_worker_continuity, &s->owner);
  if (recorded(14, status))
    return status;
#endif
#ifdef ASPEX_STOCK_PRODUCER_FENCE
  status = ax_stock_producer_release_readonly(&ax_stock_chain_producer_fence, &s->owner);
  if (recorded(18, status))
    return status;
#endif
#ifdef ASPEX_STOCK_BOOT_QUIET
  return recorded(8, ax_stock_boot_quiet_check(&ax_stock_chain_boot_quiet));
#else
  return status;
#endif
}
