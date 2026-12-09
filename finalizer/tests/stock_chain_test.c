#include "ax_stock_chain.h"
#include "stock_chain_native.h"
#include "stock_journal_native.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static struct ax_stock_journal owner;
static struct ax_stock_chain state;
static struct ax_stock_chain_geometry geometry;
static struct ax_stock_journal_state native;
static uint32_t fat[128], calls, fault, change_lease, change_geometry;
uint32_t ax_stock_journal_quiescent(const struct ax_stock_journal* p) {
  return p == &owner && p->initialized && !p->poisoned && !p->busy && !p->file_live &&
         !p->directory_live && !p->unknown_open_owner;
}
int32_t ax_sj_state(struct ax_stock_journal_state* out) {
  *out = native;
  return 0;
}
int32_t ax_sc_geometry(struct ax_stock_chain_geometry* out) {
  *out = geometry;
  return 0;
}
uint32_t ax_sc_next(uint32_t cluster) {
  assert(cluster >= 2 && cluster < 128);
  ++calls;
  if (calls == change_lease)
    native.fs_owner++;
  if (calls == change_geometry)
    geometry.fat_sector++;
  return calls == fault ? 0xf0305023u : fat[cluster];
}
static void reset(void) {
  state = (struct ax_stock_chain){0};
  for (size_t i = 0; i < sizeof fat / sizeof fat[0]; ++i)
    fat[i] = 0;
  calls = fault = change_lease = change_geometry = 0;
  owner = (struct ax_stock_journal){.initialized = 1, .lease_owned = 1, .thread = 0x12000};
  native = (struct ax_stock_journal_state){
      .thread = 0x12000, .fs_pointer = 0x1f84c, .fs_count = 1, .fs_owner = 0x12000};
  geometry = (struct ax_stock_chain_geometry){.sector_bytes = 2048,
                                              .cluster_sectors = 4,
                                              .total_sectors = 500,
                                              .kind = 2,
                                              .fat_sector = 1,
                                              .data_sector = 20,
                                              .sector_shift = 11,
                                              .sector_mask = 2047};
  fat[7] = 9;
  fat[9] = 8;
  fat[8] = AX_STOCK_CHAIN_EOF;
}
static void initialized(void) {
  reset();
  assert(!ax_stock_chain_init(&state, &owner));
}
static void poisoned(void) {
  assert(state.poisoned && owner.poisoned && owner.lease_owned);
  uint32_t prior = calls;
  assert(ax_stock_chain_collect(&state, 0, 0, NULL, 0) == AX_REMOVAL_E_RECOVERY);
  assert(ax_stock_chain_check(&state, NULL, 0, 0) == AX_REMOVAL_E_RECOVERY);
  assert(ax_stock_chain_init(&state, &owner) == AX_REMOVAL_E_RECOVERY);
  assert(calls == prior);
}
static void success(void) {
  initialized();
  struct ax_stock_chain_link links[4] = {0};
  assert(!ax_stock_chain_collect(&state, 7, 17000, links, 4));
  assert(state.count == 3 && state.sequence == 1 && calls == 3);
  assert(links[0].cluster == 7 && links[0].next == 9 && links[2].next == AX_STOCK_CHAIN_EOF);
  assert(!ax_stock_chain_check(&state, links, 3, 0));
  assert(state.count == 3 && state.sequence == 2 && calls == 6);
  fat[7] = fat[9] = fat[8] = 0;
  assert(!ax_stock_chain_check(&state, links, 3, 1));
  assert(state.count == 3 && state.sequence == 3 && calls == 9);
  assert(!owner.poisoned && owner.lease_owned);
  assert(!ax_stock_chain_collect(&state, 0, 0, NULL, 0));
  assert(!state.count && calls == 9);
  fat[4] = AX_STOCK_CHAIN_EOF;
  assert(!ax_stock_chain_collect(&state, 4, 0, links, 4));
  assert(state.count == 1 && calls == 10);
}
static void corrupt_chain(void) {
  struct ax_stock_chain_link links[4];
  for (unsigned mode = 0; mode < 10; ++mode) {
    initialized();
    uint32_t first = 7, bytes = 17000, capacity = 4;
    switch (mode) {
    case 0:
      fat[9] = 0;
      break; /* an early free cluster is never EOF */
    case 1:
      fat[9] = 1;
      break;
    case 2:
      fat[9] = 127;
      break; /* outside the actual volume data extent */
    case 3:
      fat[9] = 7;
      break; /* cycle */
    case 4:
      fat[9] = AX_STOCK_CHAIN_EOF;
      break; /* too short for the bytes */
    case 5:
      first = 0;
      break;
    case 6:
      first = 1;
      break;
    case 7:
      capacity = 2;
      break; /* no partial chain can succeed */
    case 8:
      fat[9] = 0xffffu;
      break; /* raw sentinel is not the actual ABI EOF */
    case 9:
      fat[9] = 0xf0305017u;
      break; /* invalid FAT kind must never be accepted as EOF */
    }
    assert(ax_stock_chain_collect(&state, first, bytes, links, capacity));
    poisoned();
  }
}
static void native_failures(void) {
  struct ax_stock_chain_link links[4];
  for (unsigned mode = 0; mode < 3; ++mode)
    for (uint32_t occurrence = 1; occurrence <= 3; ++occurrence) {
      initialized();
      if (!mode)
        fault = occurrence;
      else if (mode == 1)
        change_lease = occurrence;
      else
        change_geometry = occurrence;
      assert(ax_stock_chain_collect(&state, 7, 17000, links, 4));
      assert(calls == occurrence);
      poisoned();
    }
}
static void postcondition(void) {
  struct ax_stock_chain_link links[4];
  for (unsigned mode = 0; mode < 6; ++mode) {
    initialized();
    assert(!ax_stock_chain_collect(&state, 7, 17000, links, 4));
    if (mode < 3) {
      fat[7] = fat[9] = fat[8] = 0;
      fat[links[mode].cluster] = AX_STOCK_CHAIN_EOF; /* allocated again */
    } else if (mode == 3) {
      links[1].cluster = 7; /* duplicated cluster and broken chain */
    } else if (mode == 4) {
      links[2].next = 0; /* missing captured EOC */
    } else {
      fat[9] = 10; /* different chain while the filename could be unchanged */
    }
    assert(ax_stock_chain_check(&state, links, 3, mode < 3));
    poisoned();
  }
}
static void entry_failures(void) {
  for (unsigned mode = 0; mode < 11; ++mode) {
    reset();
    switch (mode) {
    case 0:
      owner.lease_owned = 0;
      break;
    case 1:
      native.fs_count = 2;
      break;
    case 2:
      native.manager = 0x10000;
      break;
    case 3:
      native.nand_count = 1;
      native.nand_owner = owner.thread;
      break;
    case 4:
      geometry.kind = 4;
      break;
    case 5:
      geometry.sector_bytes = 1023;
      break;
    case 6:
      geometry.cluster_sectors = 3;
      break;
    case 7:
      geometry.total_sectors = geometry.data_sector;
      break;
    case 8:
      geometry.sector_shift = 31;
      break;
    case 9:
      geometry.sector_mask = 1023;
      break;
    case 10:
      geometry.total_sectors = 0xffffffffu;
      break;
    }
    assert(ax_stock_chain_init(&state, &owner));
    assert(state.poisoned && owner.poisoned && !calls);
  }
}
int main(void) {
  success();
  corrupt_chain();
  native_failures();
  postcondition();
  entry_failures();
  puts("Original FAT chain evidence fixture passed");
  return 0;
}
