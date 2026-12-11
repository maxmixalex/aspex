#include "ax_archive_directory.h"
#include "ax_stock_chain.h"
#include "ax_stock_producer_fence.h"
#include "stock_journal_native.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "../transaction/stock_tree_trial.c"

static uint32_t cwd_cluster, opens, closes, reads, guards, offset;
static int fault;
static uint32_t pool_samples, directory_opens, directory_closes;
static uint8_t handles[8][44];
static uint8_t contents[79];
static void put32(uint8_t* p, uint32_t n) {
  for (uint32_t i = 0; i < 4; i++)
    p[i] = (uint8_t)(n >> (i * 8));
}
static void fill(void* p, uint8_t byte, uint32_t n) {
  uint8_t* d = p;
  for (uint32_t i = 0; i < n; i++)
    d[i] = byte;
}
static void copy(void* d, const void* s, uint32_t n) {
  uint8_t* a = d;
  const uint8_t* b = s;
  for (uint32_t i = 0; i < n; i++)
    a[i] = b[i];
}
static void entry(uint8_t raw[32], const char name[11], uint8_t attr, uint32_t first,
                  uint32_t size) {
  fill(raw, 0, 32);
  copy(raw, name, 11);
  raw[11] = attr;
  raw[26] = (uint8_t)first;
  raw[27] = (uint8_t)(first >> 8);
  put32(raw + 28, size);
}
int32_t ax_stock_producer_check(struct ax_stock_producer_fence* fence) {
  (void)fence;
  guards++;
  return fault == 1 ? AX_REMOVAL_E_CONFLICT : 0;
}
int32_t ax_archive_directory_enter_locked(const char* path, uint32_t first, uint32_t parent,
                                          struct ax_archive_directory_snapshot* result) {
  assert((first == 2 && parent == 0 && !strcmp(path, "A:/RECYCLER")) ||
         (first == 3 && parent == 2 && !strcmp(path, "A:/RECYCLER/CHILD")) ||
         (first == 0 && parent == 0 && !strcmp(path, "A:/")));
  if (fault == 2)
    return -1;
  cwd_cluster = first;
  *result = (struct ax_archive_directory_snapshot){0};
  result->phase = first ? 2 : 4;
  result->first_cluster = first;
  result->parent_cluster = parent;
  return 0;
}
int32_t ax_sj_first(void* output) {
  (void)output;
  assert(cwd_cluster == 2 || cwd_cluster == 3);
  int32_t descriptor = (int32_t)cwd_cluster + 1;
  assert(!handles[descriptor][0]);
  handles[descriptor][0] = 1;
  handles[descriptor][2] = 0x11;
  put32(handles[descriptor] + 4, cwd_cluster);
  directory_opens++;
  return descriptor;
}
int32_t ax_archive_directory_capture_locked(int32_t descriptor,
                                            struct ax_archive_directory_snapshot* out) {
  assert(descriptor == (int32_t)cwd_cluster + 1 && handles[descriptor][0]);
  assert(out->phase == 2);
  out->phase = 4;
  return 0;
}
int32_t ax_stock_chain_collect(struct ax_stock_chain* chain, uint32_t first, uint32_t bytes,
                               struct ax_stock_chain_link* links, uint32_t capacity) {
  assert(capacity == 8 && first >= 2 && first <= 4);
  assert(bytes == (first == 4 ? sizeof contents : 0));
  chain->count = 1;
  if (fault == 3)
    return AX_REMOVAL_E_CONFLICT;
  links[0].cluster = first;
  links[0].next = 0x0fffffffu;
  return 0;
}
uint64_t ax_sj_raw_slot(int32_t descriptor, uint32_t index, uint8_t raw[32]) {
  assert(descriptor == (int32_t)cwd_cluster + 1 && handles[descriptor][0] && index <= 3);
  if (fault == 15 && index == 1 && cwd_cluster == 3)
    return (uint64_t)17 << 32 | (cwd_cluster * 100 + index);
  fill(raw, 0, 32);
  if (index < 2) {
    entry(raw, index ? "..         " : ".          ", 0x10,
          index ? (cwd_cluster == 3 ? 2 : 0) : cwd_cluster, 0);
  } else if (index == 2) {
    if (cwd_cluster == 2)
      entry(raw, "CHILD      ", 0x10, 3, 0);
    else
      entry(raw, "KEEP    DAT", 7, 4, sizeof contents);
  }
  if (fault == 4 && index == 3)
    raw[0] = '.';
  return (uint64_t)17 << 32 | (cwd_cluster * 100 + index);
}
int32_t ax_sj_open(const uint16_t* name, const char* mode) {
  assert((cwd_cluster == 3 || cwd_cluster == 0) && name[0] == 'K' && !strcmp(mode, "r"));
  opens++;
  offset = 0;
  handles[5][0] = fault == 5 ? 0 : 1;
  return fault == 5 ? -1 : 5;
}
int32_t ax_sj_handle(int32_t descriptor, uint8_t raw[44]) {
  assert(descriptor == 5);
  fill(raw, 0, 44);
  raw[0] = 1;
  raw[2] = 1;
  put32(raw + 4, 4);
  put32(raw + 12, 4);
  put32(raw + 28, cwd_cluster ? (fault == 14 ? 302 : 301) : (fault == 14 ? 1 : 2));
  put32(raw + 32, fault == 6 ? 18 : 17);
  put32(raw + 40, sizeof contents);
  return 0;
}
int32_t ax_sj_read(int32_t descriptor, void* bytes, uint32_t count) {
  assert(descriptor == 5);
  reads++;
  if (fault == 7)
    return -1;
  if (offset == sizeof contents)
    return fault == 8 ? 1 : 0;
  assert(count == sizeof contents);
  copy(bytes, contents, count);
  offset += count;
  return (int32_t)count;
}
int32_t ax_sj_close(int32_t descriptor) {
  assert(descriptor >= 3 && descriptor <= 5 && handles[descriptor][0]);
  if (descriptor != 5) {
    directory_closes++;
    handles[descriptor][0] = 0;
    return 0;
  }
  closes++;
  if (fault != 9 && fault != 11)
    handles[5][0] = 0;
  if (fault == 12)
    handles[6][0] = 1;
  return fault == 9 ? -1 : 0;
}
int32_t ax_archive_directory_state_locked(struct ax_archive_directory_state* state) {
  *state = (struct ax_archive_directory_state){0};
  state->fs.nand_owner = closes ? 0x1cf78u : 0xa3c4u;
  state->fs.nand_count = fault == 16 && closes;
  state->fs.fs_owner = fault == 17 && closes ? 0x1cf78u : 0xa3c4u;
  state->count = 8;
  state->table = 0x1a704;
  copy(state->handles, handles, sizeof handles);
  state->handles[0][0] = 1;
  put32(state->handles[0] + 4, cwd_cluster);
  if (opens && !closes && handles[5][0])
    ax_sj_handle(5, state->handles[5]);
  if (fault == 10 && cwd_cluster == 3 && !opens)
    state->handles[5][0] = 1;
  pool_samples++;
  return fault == 13 && closes ? -1 : 0;
}
static int32_t run(int failure) {
  struct ax_stock_chain chain = {0};
  struct ax_stock_producer_fence fence = {0};
  struct ax_stock_chain_link links[8];
  uint8_t root[32];
  entry(root, "RECYCLER   ", 0x17, failure >= 18 ? (uint32_t)(failure - 18) : 2, 0);
  chain.geometry.sector_bytes = 512;
  chain.geometry.cluster_sectors = 8;
  fault = failure;
  cwd_cluster = opens = closes = reads = guards = offset = pool_samples = 0;
  directory_opens = directory_closes = 0;
  fill(handles, 0, sizeof handles);
  for (uint32_t i = 0; i < sizeof contents; i++)
    contents[i] = (uint8_t)(i * 7);
  return ax_stock_tree_trial(&chain, &fence, links, 8, root);
}
static int32_t run_root(int failure) {
  struct ax_stock_producer_fence fence = {0};
  uint8_t root[32];
  entry(root, "KEEP    DAT", 7, 4, sizeof contents);
  fault = failure;
  cwd_cluster = opens = closes = reads = guards = offset = pool_samples = 0;
  directory_opens = directory_closes = 0;
  fill(handles, 0, sizeof handles);
  handles[1][0] = 1;
  return ax_stock_tree_trial_root_file(&fence, 1, 2, 2, 17, root);
}
int main(void) {
  assert(run(0) == 0);
  assert(cwd_cluster == 0 && opens == 1 && closes == 1 && reads == 2 && guards > 20);
  assert(directory_opens == 2 && directory_closes == 2);
  assert(!ax_stock_tree_trial_state.directory_live);
  assert(ax_stock_tree_trial_state.stage == 8 && !ax_stock_tree_trial_state.file_live &&
         !ax_stock_tree_trial_state.unknown_open_owner);
  for (int i = 1; i <= 13; i++) {
    assert(run(i) != 0);
    assert(ax_stock_tree_trial_state.stage == 9 && closes <= 1);
    if (i >= 5)
      assert(cwd_cluster == 3);
    if (i == 5 || i == 10)
      assert(ax_stock_tree_trial_state.unknown_open_owner && !closes);
    if (i >= 6 && i != 10)
      assert(ax_stock_tree_trial_state.file_live);
    if (i >= 6 && i <= 8)
      assert(!closes && !ax_stock_tree_trial_state.file_close_attempted);
    if (i == 9 || i >= 11)
      assert(closes == 1 && ax_stock_tree_trial_state.file_close_attempted);
  }
  assert(run(14) != 0 && opens == 1 && !closes && ax_stock_tree_trial_state.file_live);
  assert(run(15) != 0 && !opens && !closes);
  assert(run(16) != 0 && closes == 1 && ax_stock_tree_trial_state.file_live);
  assert(run(17) != 0 && closes == 1 && ax_stock_tree_trial_state.file_live);
  assert(run(18) != 0 && !directory_opens && !reads && !guards);
  assert(run(19) != 0 && !directory_opens && !reads && !guards);
  assert(run_root(0) == 0);
  assert(opens == 1 && closes == 1 && reads == 2 && handles[1][0]);
  assert(!directory_opens && !directory_closes && !ax_stock_tree_trial_state.file_live);
  assert(ax_stock_tree_trial_state.stage == 8 && ax_stock_tree_trial_state.position == 79);
  assert(run_root(14) != 0 && opens == 1 && !closes && ax_stock_tree_trial_state.file_live);
  assert(run_root(16) != 0 && closes == 1 && ax_stock_tree_trial_state.file_live);
  assert(run_root(17) != 0 && closes == 1 && ax_stock_tree_trial_state.file_live);
  puts("PASS bounded directory tree ownership, content and fail-closed paths");
  return 0;
}
