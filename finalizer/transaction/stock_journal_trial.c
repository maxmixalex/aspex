#include "ax_stock_journal.h"

/* Disposable-model I/O trial only. These conspicuously synthetic bindings
 * cannot authorize capture, apply, purge or restoration. Only PREPARING is
 * ever published, and this file has no deletion or manager-resume callback. */
static const struct ax_removal_record seed = {
    .generation = 1,
    .phase = AX_REMOVAL_PREPARING,
    .operation = 1,
    .transaction = {'M', 'O', 'D', 'E', 'L', '-', 'J', 'O', 'U', 'R', 'N', 'A', 'L', '-', '0', '1'},
    .boot_sequence = 1,
    .hash = {[AX_REMOVAL_ACTIVE_IDENTITY] = {'M', 'O', 'D', 'E', 'L', '-', 'O', 'N', 'L', 'Y'},
             [AX_REMOVAL_FINALIZER_IMAGE] = {'M', 'O', 'D', 'E', 'L', '-', 'O', 'N', 'L', 'Y'},
             [AX_REMOVAL_ORIGINAL_IMAGE] = {'M', 'O', 'D', 'E', 'L', '-', 'O', 'N', 'L', 'Y'},
             [AX_REMOVAL_STARTUP_WITNESS] = {'M', 'O', 'D', 'E', 'L', '-', 'O', 'N', 'L', 'Y'}}};
struct ax_stock_journal_trial_state {
  uint32_t stage;
  int32_t status;
  struct ax_stock_journal adapter;
  struct ax_removal_snapshot pair, next;
};
struct ax_stock_journal_trial_state ax_stock_journal_trial_state;

/* Passive observation point. It never invokes an external verifier or reads
 * host-fed completion flags. The original ARM filesystem determines results. */
__attribute__((noinline)) void
ax_stock_journal_trial_record(const struct ax_stock_journal_trial_state* state) {
  __asm__ volatile("" : : "r"(state) : "memory");
}
static int same(const void* a, const void* b, uint32_t count) {
  const uint8_t *x = a, *y = b;
  for (uint32_t i = 0; i < count; ++i)
    if (x[i] != y[i])
      return 0;
  return 1;
}
static int32_t recorded(uint32_t stage, int32_t status) {
  ax_stock_journal_trial_state.stage = stage;
  ax_stock_journal_trial_state.status = status;
  ax_stock_journal_trial_record(&ax_stock_journal_trial_state);
  return status;
}
int32_t ax_stock_journal_trial(void) {
  struct ax_stock_journal_trial_state* s = &ax_stock_journal_trial_state;
  if (s->stage)
    return AX_REMOVAL_E_RECOVERY;
  int32_t status = ax_stock_journal_acquire(&s->adapter, seed.transaction);
  if (recorded(1, status))
    return status;
  status = ax_removal_inspect(&s->adapter.journal, &s->pair);
  if (recorded(2, status))
    return status;
  if (s->pair.state == AX_REMOVAL_PAIR_EMPTY) {
    status = ax_removal_start(&s->adapter.journal, &seed, &s->pair);
    if (recorded(3, status))
      return status;
    struct ax_removal_record next;
    status = ax_removal_decode(s->pair.slot[s->pair.selected].wire, 512, &next);
    if (status)
      return recorded(4, status);
    ++next.generation;
    ax_removal_digest(s->pair.slot[s->pair.selected].wire, next.hash[AX_REMOVAL_PREVIOUS_RECORD]);
    status = ax_removal_publish(&s->adapter.journal, &s->pair, &next, 0, &s->next);
    if (recorded(4, status))
      return status;
  } else {
    /* A fresh boot checks exact prior trial output; it does not replay start
     * or reinterpret a single/corrupt/foreign transaction as an empty pair. */
    struct ax_removal_record previous;
    if (s->pair.state != AX_REMOVAL_PAIR_CHAIN || s->pair.selected != 0 ||
        ax_removal_decode(s->pair.slot[0].wire, 512, &previous) || previous.generation != 3 ||
        previous.phase != AX_REMOVAL_PREPARING ||
        !same(previous.transaction, seed.transaction, sizeof seed.transaction) ||
        !same(previous.hash, seed.hash, AX_REMOVAL_PREVIOUS_RECORD * 32u))
      return recorded(6, AX_REMOVAL_E_RECOVERY);
    recorded(6, 0);
  }
  status = ax_stock_journal_release(&s->adapter);
  return recorded(5, status);
}
