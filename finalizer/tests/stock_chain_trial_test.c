#include <assert.h>
#include <stdio.h>

#include "../transaction/stock_chain_trial.c"

static uint8_t fixture_slot[32];
static uint32_t collects, closes, releases, expected_cluster, expected_bytes;
static int32_t chain_status;

static void clear_bytes(void* pointer, uint32_t bytes) {
  uint8_t* out = pointer;
  for (uint32_t i = 0; i < bytes; ++i)
    out[i] = 0;
}
static void put_word(uint8_t* p, uint32_t value) {
  for (uint32_t i = 0; i < 4; ++i)
    p[i] = (uint8_t)(value >> (8u * i));
}
int32_t ax_stock_journal_acquire(struct ax_stock_journal* owner, const uint8_t transaction[16]) {
  assert(owner == &ax_stock_chain_trial_state.owner);
  assert(transaction[0] == 'M' && transaction[15] == '1');
  return 0;
}
int32_t ax_stock_journal_release(struct ax_stock_journal* owner) {
  assert(owner == &ax_stock_chain_trial_state.owner);
  ++releases;
  return 0;
}
int32_t ax_stock_chain_init(struct ax_stock_chain* chain, struct ax_stock_journal* owner) {
  assert(chain == &ax_stock_chain_trial_state.chain);
  assert(owner == &ax_stock_chain_trial_state.owner);
  return 0;
}
int32_t ax_stock_chain_collect(struct ax_stock_chain* chain, uint32_t first, uint32_t bytes,
                               struct ax_stock_chain_link* links, uint32_t capacity) {
  assert(chain == &ax_stock_chain_trial_state.chain);
  assert(first == expected_cluster && bytes == expected_bytes);
  assert(links == ax_stock_chain_trial_links && capacity == 8192);
  ++collects;
  chain->count = chain_status ? 0 : 2;
  return chain_status;
}
int32_t ax_sj_first(void* entry) {
  assert(entry);
  return 7;
}
uint64_t ax_sj_raw_slot(int32_t handle, uint32_t index, uint8_t raw[32]) {
  assert(handle == 7 && index <= 1);
  for (uint32_t i = 0; i < 32; ++i)
    raw[i] = index ? 0 : fixture_slot[i];
  return 1;
}
int32_t ax_sj_close(int32_t handle) {
  assert(handle == 7);
  ++closes;
  return 0;
}
static int32_t run(uint8_t attributes, uint32_t first, uint32_t bytes, int32_t failure) {
  clear_bytes(&ax_stock_chain_trial_state, sizeof ax_stock_chain_trial_state);
  clear_bytes(fixture_slot, sizeof fixture_slot);
  fixture_slot[0] = 'R';
  fixture_slot[11] = attributes;
  fixture_slot[20] = (uint8_t)(first >> 16);
  fixture_slot[21] = (uint8_t)(first >> 24);
  fixture_slot[26] = (uint8_t)first;
  fixture_slot[27] = (uint8_t)(first >> 8);
  put_word(fixture_slot + 28, bytes);
  expected_cluster = first;
  expected_bytes = bytes;
  chain_status = failure;
  collects = closes = releases = 0;
  return ax_stock_chain_trial();
}
int main(void) {
  assert(run(0x17, 111, 0, 0) == 0);
  assert(collects == 1 && closes == 1 && releases == 1);
  assert(ax_stock_chain_trial_state.files == 0);
  assert(ax_stock_chain_trial_state.directory_live == 0);
  assert(run(0x20, 111, 17, 0) == 0);
  assert(collects == 1 && releases == 1 && ax_stock_chain_trial_state.files == 1);
  assert(run(0x10, 111, 0, AX_REMOVAL_E_RECOVERY) == AX_REMOVAL_E_RECOVERY);
  assert(collects == 1 && closes == 1 && releases == 0);
  assert(ax_stock_chain_trial_state.stage == 5);
  const uint8_t attributes[] = {0x10, 0x10, 0x08, 0x18};
  const uint32_t clusters[] = {0, 111, 111, 111};
  const uint32_t sizes[] = {0, 1, 0, 0};
  for (uint32_t i = 0; i < 4; ++i) {
    assert(run(attributes[i], clusters[i], sizes[i], 0) == AX_REMOVAL_E_CONFLICT);
    assert(collects == 0 && closes == 1 && releases == 0);
    assert(ax_stock_chain_trial_state.stage == 5);
  }
  assert(run(0x0f, 0, 0, 0) == 0);
  assert(collects == 0 && releases == 1 && ax_stock_chain_trial_state.files == 0);
  puts("Original root directory chain census fixture passed");
  return 0;
}
