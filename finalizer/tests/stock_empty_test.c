/* Real journal/borrow/chain/cache/scope engines. Original FS/cache and the
 * separately tested producer/worker freshness checks are the only seams. */
#include "ax_stock_empty.h"
#include "ax_sha256.h"
#include "ax_archive_binding.h"
#include "stock_journal_native.h"
#include "stock_chain_native.h"
#include "stock_profile.h"
#include "stock_fs_borrow_internal.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static struct ax_stock_empty state;
static struct ax_stock_journal parent;
static struct ax_stock_chain chain;
static struct ax_stock_worker_continuity worker;
static struct ax_stock_producer_fence producer;
static struct ax_archive_directory_state scope;
static struct ax_archive_cache_state cache;
static struct ax_stock_chain_link links[2];
static uint32_t fault, fs, takes, gives, acquisitions, releases, reads, fat_reads, cwd_calls;
static uint32_t sector_seen, fresh_checks, next_reads;
static uint8_t raw[2][128][32];
static void fill(void* output, int value, size_t bytes) {
  uint8_t* p = output;
  for (size_t i = 0; i < bytes; ++i)
    p[i] = (uint8_t)value;
}
static void copy(void* output, const void* input, size_t bytes) {
  uint8_t* p = output;
  const uint8_t* q = input;
  for (size_t i = 0; i < bytes; ++i)
    p[i] = q[i];
}
static void put(uint8_t* p, uint32_t n) {
  for (uint32_t i = 0; i < 4; ++i)
    p[i] = (uint8_t)(n >> (i * 8u));
}
static void reserved(void) {
  assert(fs == 1 && state.child.active && state.child.busy);
  assert(parent.borrower == &state.child && parent.busy && parent.owner.busy &&
         parent.journal.busy);
}
int32_t ax_stock_producer_check(struct ax_stock_producer_fence* p) {
  assert(p == &producer && p->worker == &worker);
  ++fresh_checks;
  return fault == 11 && acquisitions ? -111 : 0;
}
int32_t ax_stock_continuity_check(struct ax_stock_worker_continuity* p) {
  assert(p == &worker);
  return fault == 12 && acquisitions ? -112 : 0;
}
int32_t ax_sj_state(struct ax_stock_journal_state* p) {
  *p = (struct ax_stock_journal_state){
      AX_STOCK(MAIN_THREAD), 0, AX_STOCK(FS_MUTEX), fs, fs ? AX_STOCK(MAIN_THREAD) : 0, 0, 0};
  return 0;
}
int32_t ax_sj_fs_take(void) {
  assert(!fs);
  fs = 1;
  ++takes;
  return 0;
}
int32_t ax_sj_fs_give(void) {
  assert(fs && !state.child.active);
  fs = 0;
  ++gives;
  return 0;
}
int32_t ax_sj_cwd(void) {
  assert(fs);
  return 0;
}
int32_t ax_sj_cache_flush(void) {
  assert(fs);
  return 0;
}
int32_t ax_sj_media_flush(void) {
  assert(fs);
  return 0;
}
/* The read-only empty proof must never open or mutate journal files. */
int32_t ax_sj_first(void* p) {
  (void)p;
  assert(0);
  return -1;
}
uint64_t ax_sj_raw_slot(int32_t d, uint32_t i, uint8_t p[32]) {
  (void)d;
  (void)i;
  (void)p;
  assert(0);
  return 0;
}
int32_t ax_sj_name(int32_t d, uint32_t i, uint16_t p[AX_SJ_NAME_UNITS]) {
  (void)d;
  (void)i;
  (void)p;
  assert(0);
  return -1;
}
int32_t ax_sj_open(const uint16_t* p, const char* m) {
  (void)p;
  (void)m;
  assert(0);
  return -1;
}
int32_t ax_sj_read(int32_t d, void* p, uint32_t n) {
  (void)d;
  (void)p;
  (void)n;
  assert(0);
  return -1;
}
int32_t ax_sj_write(int32_t d, const void* p, uint32_t n) {
  (void)d;
  (void)p;
  (void)n;
  assert(0);
  return -1;
}
int32_t ax_sj_seek_start(int32_t d) {
  (void)d;
  assert(0);
  return -1;
}
int32_t ax_sj_close(int32_t d) {
  (void)d;
  assert(0);
  return -1;
}
int32_t ax_sj_handle(int32_t d, uint8_t p[44]) {
  (void)d;
  (void)p;
  assert(0);
  return -1;
}
int32_t ax_sc_geometry(struct ax_stock_chain_geometry* p) {
  assert(fs);
  *p = (struct ax_stock_chain_geometry){512, 8, 10000, 2, 1, 100, 9, 511};
  return 0;
}
uint32_t ax_sc_next(uint32_t cluster) {
  assert(fs && !state.child.active);
  ++fat_reads;
  if (fault == 9 && !cwd_calls)
    return 0;
  if (fault == 10 && cwd_calls == 2)
    return 0;
  assert(cluster == 111 || cluster == 173);
  return cluster == 111 ? 173 : AX_STOCK_CHAIN_EOF;
}
int32_t ax_archive_directory_native_state(struct ax_archive_directory_state* p) {
  reserved();
  *p = scope;
  return 0;
}
int32_t ax_archive_directory_native_cwd(const char* path) {
  reserved();
  assert(state.child.scope_live);
  ++cwd_calls;
  if (!strcmp(path, "A:/EMPTY")) {
    if (fault == 6)
      return -106;
    put(scope.handles[0] + 4, 111);
    if (fault == 20)
      scope.table += 4;
  } else {
    assert(!strcmp(path, "A:/"));
    if (fault == 7)
      return -107;
    put(scope.handles[0] + 4, 0);
    if (fault == 8)
      scope.handles[7][25] = 1;
  }
  return 0;
}
int32_t ax_archive_directory_native_first(void* p) {
  (void)p;
  assert(0);
  return -1;
}
int32_t ax_archive_directory_native_close(int32_t d) {
  (void)d;
  assert(0);
  return -1;
}
int32_t ax_archive_directory_native_slot(int32_t d, uint32_t i, struct ax_archive_v2_slot* p) {
  (void)d;
  (void)i;
  (void)p;
  assert(0);
  return -1;
}
int32_t ax_archive_cache_native_state(struct ax_archive_cache_state* p) {
  reserved();
  *p = cache;
  return 0;
}
const uint8_t* ax_archive_cache_native_acquire(uint32_t sector, uint32_t* token) {
  reserved();
  ++acquisitions;
  sector_seen = sector;
  *token = 0x5a000001u;
  if (fault == 1)
    return 0;
  cache.entries[1].flags = 0x50101;
  cache.entries[1].sector = (sector + cache.logical_base) >> cache.block_shift;
  const uint8_t* base = (const uint8_t*)0x50800u;
  return base + ((sector + 1u) & 3u) * 512u;
}
uint32_t ax_archive_cache_native_next(uint32_t cluster) {
  reserved();
  ++next_reads;
  if (fault == 16)
    return 0;
  if (fault == 17)
    cache.entries[0].flags |= 0x100;
  if (fault == 18 && cluster == 173)
    return 111;
  if (fault == 19 && next_reads > 2 && cluster == 111)
    return AX_ARCHIVE_EMPTY_EOF;
  assert(cluster == 111 || cluster == 173);
  return cluster == 111 ? 173 : AX_ARCHIVE_EMPTY_EOF;
}
int32_t ax_archive_cache_native_release(uint32_t token) {
  reserved();
  assert(token == 0x5a000001u);
  ++releases;
  if (fault == 2)
    return -102;
  cache.entries[1].flags &= ~0xff00u;
  return 0;
}
void ax_archive_cache_native_copy(const uint8_t* pointer, uint32_t offset, uint8_t out[32]) {
  reserved();
  assert((uintptr_t)pointer == cache.entries[1].buffer + ((sector_seen + 1u) & 3u) * 512u);
  uint32_t cluster = (sector_seen - 100u) / 8u + 2u;
  uint32_t slot = ((sector_seen - 100u) % 8u * 512u + offset) / 32u;
  assert((cluster == 111 || cluster == 173) && slot < 128);
  copy(out, raw[cluster == 111 ? 0 : 1][slot], 32);
  ++reads;
  if (fault == 5 && reads == 7)
    out[12] ^= 1;
}
static void setup(uint32_t which) {
  fault = which;
  next_reads = 0;
  fs = takes = gives = acquisitions = releases = reads = fat_reads = cwd_calls = fresh_checks = 0;
  state = (struct ax_stock_empty){0};
  parent = (struct ax_stock_journal){0};
  chain = (struct ax_stock_chain){0};
  worker = (struct ax_stock_worker_continuity){0};
  producer = (struct ax_stock_producer_fence){.worker = &worker};
  scope = (struct ax_archive_directory_state){0};
  scope.fs.thread = scope.fs.fs_owner = AX_STOCK(MAIN_THREAD);
  scope.fs.thread_magic = 0x54485244u;
  scope.fs.fs_pointer = AX_STOCK(FS_MUTEX);
  scope.fs.fs_magic = scope.fs.nand_magic = 0x4d555445u;
  scope.fs.fs_count = 1;
  scope.table = AX_ARCHIVE_BINDING_TABLE;
  scope.count = 8;
  scope.handles[0][0] = 1;
  scope.handles[0][2] = 0x13;
  cache = (struct ax_archive_cache_state){.revision = ASPEX_STOCK_REVISION,
                                          .initialized = 1,
                                          .mutex_magic = 0x4d555445,
                                          .table = 0x40000,
                                          .count = 4,
                                          .stride = 2048,
                                          .media_pointer = 0x1b000,
                                          .media_total = 10000,
                                          .logical_bytes = 512,
                                          .physical_bytes = 2048,
                                          .block_shift = 2,
                                          .logical_base = 1,
                                          .fat_pointer = 0x1a6b4,
                                          .fat_count = 1,
                                          .fat_active = 1,
                                          .fat_kind = 2,
                                          .fat_sector = 1,
                                          .cluster_sectors = 8,
                                          .total_sectors = 10000,
                                          .data_sector = 100};
  for (uint32_t i = 0; i < 4; ++i)
    cache.entries[i] = (struct ax_archive_cache_entry){0x50001, 30 + i, 0x50000 + i * 2048};
  fill(raw, 0, sizeof raw);
  for (uint32_t i = 0; i < 2; ++i) {
    fill(raw[0][i], ' ', 11);
    raw[0][i][0] = '.';
    if (i)
      raw[0][i][1] = '.';
    raw[0][i][11] = 0x10;
    raw[0][i][26] = (uint8_t)(i ? 0 : 111);
  }
  raw[0][2][0] = 0xe5;
  raw[0][2][12] = 9;
  if (which == 3)
    raw[0][1][26] = 110;
  if (which == 4)
    raw[0][2][0] = 'X';
  if (which == 13)
    for (uint32_t i = 2; i < 128; ++i)
      raw[0][i][0] = 0xe5;
  if (which == 14) {
    for (uint32_t i = 2; i < 128; ++i)
      raw[0][i][0] = 0xe5;
    for (uint32_t i = 0; i < 128; ++i)
      raw[1][i][0] = 0xe5;
  }
  if (which == 15)
    cache.data_sector += 1;
  links[0] = (struct ax_stock_chain_link){111, 173};
  links[1] = (struct ax_stock_chain_link){173, AX_STOCK_CHAIN_EOF};
  static const uint8_t transaction[16] = {1};
  assert(!ax_stock_journal_acquire(&parent, transaction));
  assert(!ax_stock_chain_init(&chain, &parent));
}
static int32_t run(struct ax_archive_empty_proof* output) {
  return ax_stock_empty_verify(&state, &parent, &chain, &producer, &worker, "A:/EMPTY", links, 2, 0,
                               output);
}
int main(void) {
  for (uint32_t which = 0; which <= 20; ++which) {
    setup(which);
    struct ax_archive_empty_proof output, before;
    fill(&output, 0xa5, sizeof output);
    before = output;
    int32_t status = run(&output);
    if (which == 0 || which == 13) {
      assert(!status && output.passes == 2 && output.first_cluster == 111 &&
             !output.parent_cluster);
      assert(output.eof_index == (which == 13 ? 128u : 3u));
      assert(acquisitions == releases && acquisitions == (output.eof_index + 1) * 2);
      assert(fat_reads == 4 && cwd_calls == 2 && !state.child.active && !state.child.scope_live);
      assert(parent.lease_owned && !parent.borrower && !parent.poisoned && !gives && fresh_checks);
      if (!which) {
#if ASPEX_STOCK_REVISION == 17818
        static const uint8_t expected[32] = {0xbd, 0x7c, 0xc0, 0xd2, 0x5d, 0x71, 0xde, 0xbd,
                                             0x38, 0xd1, 0x37, 0x61, 0x9c, 0x39, 0x85, 0x72,
                                             0x10, 0xe0, 0xac, 0x5d, 0x98, 0x69, 0x89, 0x52,
                                             0x52, 0x24, 0x04, 0xd9, 0x98, 0xa5, 0xab, 0x2a};
#else
        static const uint8_t expected[32] = {0x50, 0xae, 0x09, 0xe8, 0x87, 0xb5, 0xef, 0x67,
                                             0xe5, 0x05, 0x55, 0x3a, 0xd3, 0x11, 0x21, 0xd6,
                                             0x85, 0xfa, 0x31, 0x7c, 0xe3, 0x51, 0xc9, 0x94,
                                             0xa0, 0xa1, 0x9a, 0x29, 0x01, 0x26, 0x7d, 0x20};
#endif
        assert(!memcmp(output.scope_sha256, expected, sizeof expected));
      }
      assert(!ax_stock_journal_release(&parent) && gives == 1 && !fs);
    } else {
      assert(status && !memcmp(&output, &before, sizeof output));
      assert(state.poisoned && parent.poisoned && parent.lease_owned && !gives);
      if (which == 20)
        assert(!acquisitions && !next_reads);
      if (which != 9 && which != 10)
        assert(state.child.active && state.child.scope_live);
      if (which == 1 || which == 2 || which == 16 || which == 17)
        assert(state.empty.cache.live && state.empty.cache.poisoned);
      uint32_t old = acquisitions;
      assert(run(&output) && acquisitions == old && !memcmp(&output, &before, sizeof output));
      assert(ax_stock_journal_release(&parent) && !gives);
    }
  }
  setup(0);
  assert(!ax_stock_fs_borrow_begin(&state.child, &parent));
  state.child.scope_live = 1;
  struct ax_stock_fs_io io = {0};
  assert(!ax_stock_fs_io_begin(&state.child, &io));
  assert(!ax_archive_empty_begin_locked(&state.empty, "A:/EMPTY", 111, 0, chain.visited));
  uint32_t slots = 0, pairs = 0;
  while (slots < 3) {
    struct ax_archive_v2_slot slot;
    uint32_t present = 0;
    assert(!ax_archive_empty_step_locked(&state.empty, &slot, &present));
    slots += present;
    if (present)
      assert(state.empty.event_kind == 1 && state.empty.event_pass == 1);
    if (state.empty.event_kind == 2) {
      assert(!state.empty.event_pass && pairs < 2);
      assert(state.empty.event_cluster == links[pairs].cluster &&
             state.empty.event_next == links[pairs].next);
      ++pairs;
    }
  }
  assert(pairs == 2);
  assert(!ax_archive_empty_close_locked(&state.empty));
  struct ax_archive_empty_proof partial, original;
  fill(&partial, 0xa5, sizeof partial);
  original = partial;
  assert(ax_archive_empty_finish_locked(&state.empty, &partial));
  assert(!memcmp(&partial, &original, sizeof partial) && !state.empty.complete &&
         !state.empty.scope_live);
  assert(!ax_stock_fs_io_end(&io, 0));
  state.child.scope_live = 0;
  assert(!ax_stock_fs_borrow_end(&state.child));
  assert(!ax_stock_journal_release(&parent));
  setup(4);
  assert(!ax_stock_fs_borrow_begin(&state.child, &parent));
  state.child.scope_live = 1;
  io = (struct ax_stock_fs_io){0};
  assert(!ax_stock_fs_io_begin(&state.child, &io));
  assert(!ax_archive_empty_begin_locked(&state.empty, "A:/EMPTY", 111, 0, chain.visited));
  while (!state.empty.nonempty) {
    struct ax_archive_v2_slot actual;
    uint32_t present = 0;
    assert(!ax_archive_empty_step_locked(&state.empty, &actual, &present));
    if (state.empty.nonempty)
      assert(present && state.empty.event_kind == 3 && actual.raw[0] == 'X');
  }
  assert(!state.empty.poisoned && !state.empty.cache.live && !state.empty.complete);
  assert(!ax_archive_empty_close_locked(&state.empty));
  assert(ax_archive_empty_finish_locked(&state.empty, &partial));
  assert(!memcmp(&partial, &original, sizeof partial));
  assert(!ax_stock_fs_io_end(&io, 0));
  state.child.scope_live = 0;
  assert(!ax_stock_fs_borrow_end(&state.child) && !ax_stock_journal_release(&parent));
  setup(0);
  uint32_t before = fresh_checks;
  assert(ax_stock_empty_verify(&state, &parent, &chain, &producer, &worker, "A:/EMPTY", links, 2, 0,
                               (struct ax_archive_empty_proof*)&chain) == AX_REMOVAL_E_ARGUMENT);
  assert(fresh_checks == before && !acquisitions && !state.initialized);
  puts("Empty directory uses actual journal/borrow/chain and two cache scans; no fake fd");
  return 0;
}
