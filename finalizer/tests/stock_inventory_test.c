/* Reuse the fake original filesystem, with the actual journal/borrow/reader
 * implementations linked by test_stock_inventory.py. No state machine stub. */
#define main stock_file_proof_fixture_main
#define ax_sj_open inventory_fixture_open
#include "stock_file_proof_test.c"
#undef ax_sj_open
#undef main
#include "ax_stock_inventory.h"
#include "stock_chain_native.h"

static struct ax_stock_journal inventory_owner;
static struct ax_stock_inventory inventory;
static struct ax_stock_inventory_member members[2];
static struct ax_archive_v2_slot manifest_slots[2][2];
static struct ax_stock_chain_link manifest_links[2][3];
static uint16_t manifest_names[2][16];
static uint8_t absent[32], result[32];
static uint32_t fat[1024], chain_calls, chain_seen, geometry_calls;

int32_t ax_sj_open(const uint16_t* name, const char* mode) {
  int32_t descriptor = inventory_fixture_open(name, mode);
  if (descriptor >= 0)
    disk.position = disk.last_status = 0;
  return descriptor;
}
int32_t ax_sc_geometry(struct ax_stock_chain_geometry* out) {
  ++geometry_calls;
  *out = (struct ax_stock_chain_geometry){.sector_bytes = 512,
                                          .cluster_sectors = 4,
                                          .total_sectors = 4096,
                                          .kind = 2,
                                          .fat_sector = 1,
                                          .data_sector = 20,
                                          .sector_shift = 9,
                                          .sector_mask = 511};
  return 0;
}
uint32_t ax_sc_next(uint32_t cluster) {
  assert(cluster >= 2 && cluster < 1024 && disk.fs == 1 &&
         ax_stock_journal_quiescent(&inventory_owner));
  ++chain_calls;
  if (cluster < 32)
    chain_seen |= 1u << cluster;
  return fat[cluster];
}
static void initialize_inventory(void) {
  inventory_owner = (struct ax_stock_journal){0};
  inventory = (struct ax_stock_inventory){0};
  fill(members, 0, sizeof members);
  fill(manifest_slots, 0, sizeof manifest_slots);
  fill(manifest_links, 0, sizeof manifest_links);
  fill(manifest_names, 0, sizeof manifest_names);
  fill(absent, 0, sizeof absent);
  fill(fat, 0, sizeof fat);
  fill(result, 0xa5, sizeof result);
  chain_calls = chain_seen = geometry_calls = 0;
  setup(&inventory_owner, &inventory.child, &inventory.reader, 2300, 0);
  assert(!ax_stock_file_reader_end(&inventory.reader));
  assert(!ax_stock_fs_borrow_end(&inventory.child));
  /* The separately verified journal pair remains in the complete census. */
  copy(disk.slots[0], "AXUR0   DAT", 11);
  copy(disk.slots[2], "AXUR1   DAT", 11);
  disk.slots[2][11] = 0x20;
  manifest_slots[0][0] = (struct ax_archive_v2_slot){
      .index = 1, .role = AX_ARCHIVE_V2_SFN, .token_low = 900, .token_high = 32};
  copy(manifest_slots[0][0].raw, disk.slots[1], 32);
  manifest_links[0][0] = (struct ax_stock_chain_link){2, 3};
  manifest_links[0][1] = (struct ax_stock_chain_link){3, AX_STOCK_CHAIN_EOF};
  fat[2] = 3;
  fat[3] = AX_STOCK_CHAIN_EOF;
  copy(manifest_names[0], disk.name, (disk.units + 1u) * 2u);
  members[0] = (struct ax_stock_inventory_member){.name = manifest_names[0],
                                                  .name_units = disk.units,
                                                  .bytes = disk.length,
                                                  .slots = manifest_slots[0],
                                                  .slot_count = 1,
                                                  .links = manifest_links[0],
                                                  .link_count = 2};
  struct ax_sha256 hash;
  ax_sha256_begin(&hash);
  ax_sha256_update(&hash, disk.data, disk.length);
  ax_sha256_end(&hash, members[0].content_sha256);
  assert(!ax_stock_inventory_init(&inventory, &inventory_owner));
  assert(ax_stock_journal_quiescent(&inventory_owner) && inventory_owner.lease_owned);
}
static void result_unchanged(void) {
  for (uint32_t i = 0; i < sizeof result; ++i)
    assert(result[i] == 0xa5);
}
static void failed_inventory(void) {
  assert(ax_stock_inventory_verify(&inventory, members, 1, absent, result) < 0);
  result_unchanged();
  assert(inventory.poisoned && inventory_owner.poisoned && inventory_owner.lease_owned);
  uint32_t before[KINDS];
  copy(before, disk.calls, sizeof before);
  uint32_t chain_before = chain_calls;
  assert(ax_stock_inventory_verify(&inventory, members, 1, absent, result) ==
         AX_REMOVAL_E_RECOVERY);
  assert(!different(before, disk.calls, sizeof before) && chain_calls == chain_before);
  assert(!disk.gives && !disk.cache && !disk.media);
}
static void matching_inventory(void) {
  initialize_inventory();
  uint8_t expected[32];
  assert(!ax_stock_inventory_digest(members, 1, absent, expected));
  assert(!ax_stock_inventory_verify(&inventory, members, 1, absent, result));
  assert(!different(expected, result, 32) && inventory.sequence == 1);
  assert(inventory.reader.observed_files == 3 && !inventory.reader.observed_nonfiles);
  assert(chain_calls == 2 && chain_seen == ((1u << 2) | (1u << 3)));
  assert(disk.calls[OPEN] == 1 && disk.closes[0] == 1 && disk.closes[1] == 1);
  assert(!disk.file_live && !disk.directory_live && !inventory_owner.borrower);
  assert(ax_stock_journal_quiescent(&inventory_owner) && inventory_owner.lease_owned);
  /* A second census starts fresh while preserving the exact parent lease. */
  assert(!ax_stock_inventory_verify(&inventory, members, 1, absent, result));
  assert(inventory.sequence == 2 && chain_calls == 4 && !disk.gives);
  assert(!ax_stock_journal_release(&inventory_owner) && disk.gives == 1);
}
static void released_inventory(void) {
  initialize_inventory();
  absent[0] = 1;
  disk.slots[1][0] = 0xe5;
  fat[2] = fat[3] = 0;
  uint8_t expected[32];
  assert(!ax_stock_inventory_digest(members, 1, absent, expected));
  assert(!ax_stock_inventory_verify(&inventory, members, 1, absent, result));
  assert(!different(expected, result, 32) && inventory.reader.observed_files == 2);
  assert(!disk.calls[OPEN] && !disk.calls[READ] && disk.closes[1] == 1);
  assert(chain_calls == 2 && chain_seen == ((1u << 2) | (1u << 3)));
  assert(!inventory_owner.borrower && ax_stock_journal_quiescent(&inventory_owner));
  assert(!ax_stock_journal_release(&inventory_owner));
  for (uint32_t cluster = 2; cluster <= 3; ++cluster) {
    initialize_inventory();
    absent[0] = 1;
    disk.slots[1][0] = 0xe5;
    fat[2] = fat[3] = 0;
    fat[cluster] = AX_STOCK_CHAIN_EOF;
    failed_inventory();
    assert(chain_seen & (1u << cluster));
  }
}
static void changed_inventory(void) {
  for (uint32_t mode = 0; mode < 8; ++mode) {
    initialize_inventory();
    switch (mode) {
    case 0:
      copy(disk.slots[3], "EXTRA   DAT", 11);
      disk.slots[3][11] = 0x20;
      break;
    case 1:
      disk.data[1024] ^= 1;
      break;
    case 2:
      disk.slots[1][22] ^= 1; /* same name, size and cluster; changed raw metadata */
      break;
    case 3:
      fat[2] = 4;
      break;
    case 4:
      disk.slots[1][0] = 'X'; /* retained file renamed */
      break;
    case 5:
      absent[0] = 1; /* a live file cannot satisfy an authorized absent cursor */
      break;
    case 6:
      disk.slots[1][0] = 0xe5; /* unexplained absence is not authorized */
      break;
    case 7:
      copy(disk.slots[3], "DIR        ", 11);
      disk.slots[3][11] = 0x10;
      break;
    }
    failed_inventory();
  }
}
static void uncertain_inventory_owners(void) {
  for (uint32_t mode = 0; mode < 4; ++mode) {
    initialize_inventory();
    disk.fault = ERROR;
    disk.fault_call = mode == 0 ? FIRST : mode == 1 ? OPEN : CLOSE;
    disk.fault_at = mode == 3 ? 2 : 1;
    failed_inventory();
    assert(inventory_owner.borrower == &inventory.child && inventory_owner.busy == 1 &&
           inventory.child.poisoned);
    if (mode == 0)
      assert(inventory.child.unknown_open_owner && disk.directory_live && !disk.calls[CLOSE]);
    else if (mode == 1)
      assert(inventory.child.unknown_open_owner && disk.file_live && disk.directory_live &&
             !disk.calls[CLOSE]);
    else
      assert(inventory.child.close_uncertain && disk.calls[CLOSE] == mode - 1);
  }
}
static void second_member(void) {
  members[1] = members[0];
  members[1].name = manifest_names[1];
  members[1].slots = manifest_slots[1];
  members[1].links = manifest_links[1];
  for (uint32_t i = 0; i < 10; ++i)
    manifest_names[1][i] = (uint8_t)"SECOND.DAT"[i];
  manifest_slots[1][0] = manifest_slots[0][0];
  manifest_slots[1][0].index = 4;
  manifest_slots[1][0].token_high = 128;
  copy(manifest_slots[1][0].raw, "SECOND  DAT", 11);
  manifest_slots[1][0].raw[26] = 4;
  manifest_links[1][0] = (struct ax_stock_chain_link){4, 5};
  manifest_links[1][1] = (struct ax_stock_chain_link){5, AX_STOCK_CHAIN_EOF};
  uint8_t expected[32];
  assert(!ax_stock_inventory_digest(members, 2, absent, expected));
}
static void add_lfn(void) {
  members[1].slot_count = 2;
  manifest_slots[1][1] = (struct ax_archive_v2_slot){
      .index = 3, .role = AX_ARCHIVE_V2_LFN, .token_low = 901, .token_high = 0};
  manifest_slots[1][1].raw[11] = 15;
}
static void rejected_before_io(uint32_t count, uint8_t* output) {
  uint32_t before[KINDS];
  uint8_t saved[32];
  copy(before, disk.calls, sizeof before);
  copy(saved, output, sizeof saved);
  uint32_t chain_before = chain_calls, geometry_before = geometry_calls;
  assert(ax_stock_inventory_verify(&inventory, members, count, absent, output) < 0);
  assert(!different(saved, output, sizeof saved));
  assert(!different(before, disk.calls, sizeof before) && chain_calls == chain_before &&
         geometry_calls == geometry_before);
  assert(!inventory.poisoned && !inventory_owner.poisoned && !inventory.sequence &&
         ax_stock_journal_quiescent(&inventory_owner) && inventory_owner.lease_owned);
  assert(!disk.gives && !disk.cache && !disk.media);
}
static void malformed_manifests(void) {
  for (uint32_t mode = 0; mode < 6; ++mode) {
    initialize_inventory();
    second_member();
    switch (mode) {
    case 0:
      manifest_slots[1][0].index = 1; /* duplicate logical directory slot */
      break;
    case 1:
      add_lfn();
      manifest_slots[1][0].index = 2;
      manifest_slots[1][1].index = 1; /* range overlaps, physical tokens differ */
      break;
    case 2:
      manifest_slots[1][0].token_high = 32; /* distinct index, same physical slot */
      break;
    case 3:
      add_lfn();
      manifest_slots[1][1].token_low = manifest_slots[1][0].token_low;
      manifest_slots[1][1].token_high = manifest_slots[1][0].token_high;
      break;
    case 4:
      copy(manifest_names[1], manifest_names[0], sizeof manifest_names[0]);
      break;
    case 5:
      members[0].link_count = 3;
      manifest_links[0][1].next = 2;
      manifest_links[0][2] = (struct ax_stock_chain_link){2, AX_STOCK_CHAIN_EOF};
      break;
    }
    assert(ax_stock_inventory_digest(members, 2, absent, result) < 0);
    result_unchanged();
    rejected_before_io(2, result);
  }
  for (uint32_t mask = 0; mask < 4; ++mask) {
    initialize_inventory();
    second_member();
    absent[0] = mask & 1u;
    absent[1] = (mask >> 1) & 1u;
    manifest_slots[1][0].raw[26] = 3;
    manifest_links[1][0].cluster = 3; /* shared original cluster, even if absent */
    assert(ax_stock_inventory_digest(members, 2, absent, result) < 0);
    result_unchanged();
    rejected_before_io(2, result);
  }
  initialize_inventory();
  members[0].link_count = 1;
  manifest_links[0][0].next = AX_STOCK_CHAIN_EOF;
  uint8_t digest[32];
  assert(!ax_stock_inventory_digest(members, 1, absent, digest));
  rejected_before_io(1, result); /* 2300 bytes cannot fit a 2048-byte chain */
}
static void output_and_state_aliases(void) {
  for (uint32_t mode = 0; mode < 8; ++mode) {
    initialize_inventory();
    uint8_t* output = mode == 0   ? (uint8_t*)members
                      : mode == 1 ? (uint8_t*)manifest_names
                      : mode == 2 ? manifest_slots[0][0].raw
                      : mode == 3 ? (uint8_t*)manifest_links
                      : mode == 4 ? absent
                      : mode == 5 ? members[0].content_sha256
                      : mode == 6 ? (uint8_t*)&inventory
                                  : (uint8_t*)&inventory_owner;
    uint8_t saved[32];
    copy(saved, output, 32);
    if (mode < 6) {
      assert(ax_stock_inventory_digest(members, 1, absent, output) < 0);
      assert(!different(saved, output, 32));
      if (mode != 4) {
        assert(ax_stock_inventory_chain_digest(members, output) < 0);
        assert(!different(saved, output, 32));
      }
    }
    rejected_before_io(1, output);
  }
  initialize_inventory();
  copy(inventory.content.sha256, manifest_names[0], sizeof manifest_names[0]);
  members[0].name = (const uint16_t*)inventory.content.sha256;
  rejected_before_io(1, result);
  initialize_inventory();
  copy(inventory.chain.visited, manifest_links[0], sizeof manifest_links[0]);
  members[0].links = (const struct ax_stock_chain_link*)inventory.chain.visited;
  rejected_before_io(1, result); /* bitmap must not overwrite decoded links */
  struct ax_stock_inventory fresh = {0};
  assert(ax_stock_inventory_init(&fresh, (struct ax_stock_journal*)&fresh) ==
         AX_REMOVAL_E_ARGUMENT);
  assert(!fresh.initialized && !fresh.parent);
}
static void terminal_control_census(void) {
  for (uint32_t controls = 0; controls < 2; ++controls) {
    initialize_inventory();
    disk.slots[0][0] = 0xe5;
    if (!controls)
      disk.slots[2][0] = 0xe5;
    uint8_t expected[32];
    assert(!ax_stock_inventory_digest(members, 1, absent, expected));
    assert(!ax_stock_inventory_verify_controls(&inventory, members, 1, absent, controls, result));
    assert(!different(expected, result, 32) && inventory.reader.observed_files == controls + 1);
    assert(chain_calls == 2 && ax_stock_journal_quiescent(&inventory_owner));
  }
  initialize_inventory();
  uint32_t before[KINDS];
  copy(before, disk.calls, sizeof before);
  assert(ax_stock_inventory_verify_controls(&inventory, members, 1, absent, 3, result) ==
         AX_REMOVAL_E_ARGUMENT);
  assert(!different(before, disk.calls, sizeof before) && !chain_calls);
  result_unchanged();
  initialize_inventory();
  assert(ax_stock_inventory_verify_controls(&inventory, members, 1, absent, 1, result) < 0);
  assert(inventory.poisoned && inventory_owner.poisoned);
  result_unchanged();
  initialize_inventory();
  disk.slots[0][0] = 0xe5;
  failed_inventory(); /* Ordinary resource verification still requires both. */
}
static int inventory_fixture_main(void) {
  matching_inventory();
  released_inventory();
  changed_inventory();
  uncertain_inventory_owners();
  malformed_manifests();
  output_and_state_aliases();
  terminal_control_census();
  puts("Complete read-only stock inventory fixture passed");
  return 0;
}

#ifndef AX_STOCK_INVENTORY_EMBEDDED
int main(void) {
  return inventory_fixture_main();
}
#endif
