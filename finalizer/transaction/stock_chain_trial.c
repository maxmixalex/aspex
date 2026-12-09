#include "ax_stock_chain.h"
#include "stock_journal_native.h"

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
int32_t ax_stock_chain_trial(void) {
  static const uint8_t transaction[16] = "MODEL-CHAIN-0001";
  struct ax_stock_chain_trial_state* s = &ax_stock_chain_trial_state;
  if (s->stage)
    return AX_REMOVAL_E_RECOVERY;
  int32_t status = ax_stock_journal_acquire(&s->owner, transaction);
  if (recorded(1, status))
    return status;
  status = ax_stock_chain_init(&s->chain, &s->owner);
  s->geometry = s->chain.geometry;
  if (recorded(2, status))
    return status;
  uint8_t entry[40] = {0};
  s->directory = ax_sj_first(entry);
  if (s->directory < 0) {
    s->unknown_open_owner = 1;
    return recorded(3, AX_REMOVAL_E_IO);
  }
  s->directory_live = 1;
  status = AX_REMOVAL_E_RANGE;
  for (s->index = 0; s->index < 65536u; ++s->index) {
    uint64_t token = ax_sj_raw_slot(s->directory, s->index, s->raw);
    s->token[0] = (uint32_t)token;
    s->token[1] = (uint32_t)(token >> 32);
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
    if (s->raw[11] & 0x18u) {
      status = AX_REMOVAL_E_CONFLICT;
      break;
    }
    uint32_t cluster = (uint32_t)s->raw[26] | (uint32_t)s->raw[27] << 8 |
                       (uint32_t)s->raw[20] << 16 | (uint32_t)s->raw[21] << 24;
    status = ax_stock_chain_collect(&s->chain, cluster, word(s->raw + 28),
                                    ax_stock_chain_trial_links, TRIAL_LINKS);
    s->count = s->chain.count;
    if (recorded(4, status))
      break;
    ++s->files;
  }
  /* One final directory close remains valid after a read failure. The first
   * failure still poisons the whole lifecycle, so it cannot release the FS
   * owner merely because this one close succeeded. */
  s->directory_close_attempted = 1;
  int32_t closed = ax_sj_close(s->directory);
  if (!closed)
    s->directory_live = 0;
  if (status || closed)
    return recorded(5, status ? status : AX_REMOVAL_E_IO);
  status = ax_stock_journal_release(&s->owner);
  return recorded(6, status);
}
