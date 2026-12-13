/* Actual inventory/reader/chain/cache/empty engines. Only the native ABI and
 * the separately tested producer/worker freshness checks are replaced. */
#define AX_STOCK_INVENTORY_EMBEDDED
#define ax_archive_directory_native_cwd base_directory_cwd
#define ax_sj_name base_sj_name
#include "stock_inventory_test.c"
#undef ax_sj_name
#undef ax_archive_directory_native_cwd
#include "ax_stock_tree.h"
#include "aspex_boot.h"
#include "ax_archive_cache_read_native.h"

static struct ax_stock_tree_member tree[2];
static struct ax_stock_chain_link dir_link;
static struct ax_archive_v2_slot tree_slots[2], child_slots[4];
static uint16_t directory_name[9] = {'R', 'E', 'C', 'Y', 'C', 'L', 'E', 'R', 0};
static uint8_t root_raw[25][32], child_raw[25][32];
static struct ax_stock_producer_fence tree_producer;
static struct ax_stock_worker_continuity tree_worker;
static struct ax_archive_cache_state tree_cache;
static uint32_t cache_sector, cache_acquires, cache_releases, tree_fault;

int32_t ax_stock_producer_check(struct ax_stock_producer_fence* p) {
  assert(p == &tree_producer && p->worker == &tree_worker);
  return tree_fault == 9 && disk.cwd_calls ? -1 : 0;
}
int32_t ax_stock_continuity_check(struct ax_stock_worker_continuity* p) {
  assert(p == &tree_worker);
  return 0;
}
int32_t ax_archive_directory_native_cwd(const char* path) {
  uint32_t child = path[3] != 0;
  copy(disk.slots, child ? child_raw : root_raw, sizeof disk.slots);
  disk.token_base = child ? 456u : 900u;
  disk.sfn = child ? 2u : 1u;
  disk.length = child ? 2300u : 0u;
  return base_directory_cwd(path);
}
int32_t ax_archive_cache_native_state(struct ax_archive_cache_state* out) {
  reserved();
  *out = tree_cache;
  return 0;
}
const uint8_t* ax_archive_cache_native_acquire(uint32_t sector, uint32_t* token) {
  reserved();
  ++cache_acquires;
  cache_sector = sector;
  *token = 0x5a000001;
  tree_cache.entries[1].flags = 0x50101;
  tree_cache.entries[1].sector = (sector + 1u) >> 2;
  /* Fixed stock cache address is an ABI value only; native_copy below maps it
   * to the owned fixture bytes without dereferencing this pointer. */
  // NOLINTNEXTLINE(performance-no-int-to-ptr)
  return (const uint8_t*)(uintptr_t)(0x50800u + ((sector + 1u) & 3u) * 512u);
}
int32_t ax_archive_cache_native_release(uint32_t token) {
  reserved();
  assert(token == 0x5a000001);
  ++cache_releases;
  if (tree_fault == 10)
    return -1;
  tree_cache.entries[1].flags &= ~0xff00u;
  return 0;
}
void ax_archive_cache_native_copy(const uint8_t* pointer, uint32_t offset, uint8_t out[32]) {
  reserved();
  assert((uintptr_t)pointer == 0x50800u + ((cache_sector + 1u) & 3u) * 512u);
  uint32_t index = ((cache_sector - 456u) * 512u + offset) / 32u;
  assert(index < 25);
  copy(out, child_raw[index], 32);
}
uint32_t ax_archive_cache_native_next(uint32_t cluster) {
  reserved();
  assert(cluster == 111);
  return fat[cluster];
}
static void snapshot_slot(struct ax_archive_v2_slot* slot, uint32_t index, uint32_t base,
                          const uint8_t raw[32]) {
  *slot = (struct ax_archive_v2_slot){
      .index = index, .role = AX_ARCHIVE_V2_SFN, .token_low = base, .token_high = index * 32u};
  copy(slot->raw, raw, 32);
}
static void setup_tree(uint32_t empty) {
  next_scoped = 1;
  initialize_inventory();
  disk.dynamic_owner = 1;
  disk.pool[0][0] = 1;
  disk.pool[0][2] = 0x13;
  tree_producer = (struct ax_stock_producer_fence){.worker = &tree_worker};
  tree_worker = (struct ax_stock_worker_continuity){0};
  tree_fault = 0;
  cache_acquires = cache_releases = 0;
  copy(root_raw, disk.slots, sizeof root_raw);
  root_raw[1][26] = 0;
  put(root_raw[1] + 28, 0);
  fill(root_raw[3], 0, 32);
  copy(root_raw[3], "RECYCLER   ", 11);
  root_raw[3][11] = 0x10;
  root_raw[3][26] = 111;
  fill(child_raw, 0, sizeof child_raw);
  for (uint32_t i = 0; i < 2; ++i) {
    fill(child_raw[i], ' ', 11);
    child_raw[i][0] = '.';
    if (i) {
      child_raw[i][1] = '.';
    }
    child_raw[i][11] = 0x10;
    child_raw[i][26] = i ? 0 : 111;
  }
  if (!empty)
    copy(child_raw[2], disk.slots[1], 32);
  for (uint32_t i = 0; i < (empty ? 3u : 4u); ++i)
    snapshot_slot(child_slots + i, i, 456, child_raw[i]);
  snapshot_slot(manifest_slots[0], 1, 900, root_raw[1]);
  members[0].bytes = 0;
  members[0].links = 0;
  members[0].link_count = 0;
  struct ax_sha256 hash;
  ax_sha256_begin(&hash);
  ax_sha256_end(&hash, members[0].content_sha256);
  dir_link = (struct ax_stock_chain_link){111, AX_STOCK_CHAIN_EOF};
  fat[111] = AX_STOCK_CHAIN_EOF;
  snapshot_slot(tree_slots, 3, 900, root_raw[3]);
  tree[0] = (struct ax_stock_tree_member){.parent_index = AX_STOCK_TREE_ROOT,
                                          .member = {.name = directory_name,
                                                     .name_units = 8,
                                                     .slots = tree_slots,
                                                     .slot_count = 1,
                                                     .links = &dir_link,
                                                     .link_count = 1},
                                          .dot = child_slots[0],
                                          .dotdot = child_slots[1]};
  assert(!ax_stock_tree_directory_digest(AX_BOOT_REVISION, 111, 0, child_slots, empty ? 3 : 4,
                                         tree[0].member.content_sha256));
  snapshot_slot(tree_slots + 1, 2, 456, child_raw[2]);
  tree[1] = (struct ax_stock_tree_member){.parent_index = 0,
                                          .member = {.name = manifest_names[0],
                                                     .name_units = members[0].name_units,
                                                     .bytes = 2300,
                                                     .slots = tree_slots + 1,
                                                     .slot_count = 1,
                                                     .links = manifest_links[0],
                                                     .link_count = 2}};
  ax_sha256_begin(&hash);
  ax_sha256_update(&hash, disk.data, 2300);
  ax_sha256_end(&hash, tree[1].member.content_sha256);
  tree_cache = (struct ax_archive_cache_state){.revision = AX_BOOT_REVISION,
                                               .initialized = 1,
                                               .mutex_magic = 0x4d555445,
                                               .table = 0x40000,
                                               .count = 4,
                                               .stride = 2048,
                                               .media_pointer = 0x1b000,
                                               .media_total = 4096,
                                               .logical_bytes = 512,
                                               .physical_bytes = 2048,
                                               .block_shift = 2,
                                               .logical_base = 1,
                                               .fat_pointer = 0x1a6b4,
                                               .fat_count = 1,
                                               .fat_active = 1,
                                               .fat_kind = 2,
                                               .fat_sector = 1,
                                               .cluster_sectors = 4,
                                               .total_sectors = 4096,
                                               .data_sector = 20};
  for (uint32_t i = 0; i < 4; ++i)
    tree_cache.entries[i] = (struct ax_archive_cache_entry){0x50001, 30 + i, 0x50000 + i * 2048};
  copy(disk.slots, root_raw, sizeof root_raw);
  disk.length = 0;
  disk.sfn = 1;
}
/* The native name call must expose the same one-slot LFN bytes as the raw
 * reader, including for controls encountered while scanning another member. */
int32_t ax_sj_name(int32_t descriptor, uint32_t index, uint16_t name[AX_SJ_NAME_UNITS]) {
  if (index && index < 25 && disk.slots[index - 1u][11] == 15u &&
      (!different(disk.slots[index], "AXUR0   DAT", 11) ||
       !different(disk.slots[index], "AXUR1   DAT", 11))) {
    reserved();
    assert(descriptor == 3 && disk.directory_live);
    static const uint8_t positions[13] = {1, 3, 5, 7, 9, 14, 16, 18, 20, 22, 24, 28, 30};
    uint32_t ended = 0;
    for (uint32_t i = 0; i < AX_SJ_NAME_UNITS; ++i) {
      uint16_t unit = i < 13 ? (uint16_t)disk.slots[index - 1u][positions[i]] |
                                   (uint16_t)disk.slots[index - 1u][positions[i] + 1u] << 8
                             : 0;
      if (!unit)
        ended = 1;
      name[i] = ended ? 0 : unit;
    }
    return 26;
  }
  return base_sj_name(descriptor, index, name);
}
static void control_name(uint8_t raw[32], const uint8_t sfn[32], uint32_t number) {
  static const uint8_t positions[13] = {1, 3, 5, 7, 9, 14, 16, 18, 20, 22, 24, 28, 30};
  const char* name = number ? "AXUR1.DAT" : "AXUR0.DAT";
  fill(raw, 0xff, 32);
  raw[0] = 0x41;
  raw[11] = 15;
  raw[12] = raw[26] = raw[27] = 0;
  raw[13] = ax_archive_v2_lfn_checksum(sfn);
  for (uint32_t i = 0; i < 13; ++i) {
    uint16_t unit = i < 9 ? (uint8_t)name[i] : i == 9 ? 0 : 0xffff;
    raw[positions[i]] = (uint8_t)unit;
    raw[positions[i] + 1u] = (uint8_t)(unit >> 8);
  }
}
static void setup_control_names(uint32_t empty, uint32_t controls, uint32_t lfn_mask) {
  setup_tree(empty);
  uint8_t raw[2][32];
  copy(raw[0], root_raw[0], 32);
  copy(raw[1], root_raw[2], 32);
  root_raw[0][0] = root_raw[2][0] = 0xe5;
  uint32_t at = 4;
  for (uint32_t i = 0; i < controls; ++i) {
    if (lfn_mask & (1u << i))
      control_name(root_raw[at++], raw[i], i);
    copy(root_raw[at++], raw[i], 32);
  }
  fill(root_raw[at], 0, 32);
  copy(disk.slots, root_raw, sizeof root_raw);
}
static int32_t verify_tree(uint32_t n, uint32_t controls) {
  return ax_stock_inventory_verify_tree_controls(&inventory, members, 1, absent, tree, n,
                                                 &tree_producer, &tree_worker, controls, result);
}
static void control_names(void) {
  for (uint32_t empty = 0; empty < 2; ++empty)
    for (uint32_t controls = 0; controls < 3; ++controls)
      for (uint32_t mask = 0; mask < (1u << controls); ++mask) {
        setup_control_names(empty, controls, mask);
        assert(!verify_tree(empty ? 1 : 2, controls));
        assert(ax_stock_journal_quiescent(&inventory_owner) && inventory_owner.lease_owned &&
               !disk.directory_live && !disk.file_live && !disk.gives);
      }
  /* Each malformed or unrelated observation must retain failure ownership and
   * leave the output digest unpublished. No private NAND bytes are required. */
  for (uint32_t fault = 0; fault < 22; ++fault) {
    setup_control_names(1, 1, 1);
    uint32_t controls = 1;
    switch (fault) {
    case 0:
      root_raw[4][13] ^= 1;
      break; /* checksum */
    case 1:
      root_raw[4][0] = 1;
      break; /* missing last-slot flag */
    case 2:
      root_raw[4][0] = 0x42;
      break; /* multi-slot chain */
    case 3:
      root_raw[4][12] = 1;
      break; /* reserved LFN type */
    case 4:
      root_raw[4][26] = 1;
      break; /* reserved cluster */
    case 5:
      root_raw[4][1] = 'a';
      break; /* case alias */
    case 6:
      root_raw[4][1] = 'Z';
      break; /* unknown long name */
    case 7:
      root_raw[4][22] = 'X';
      break; /* missing terminator */
    case 8:
      root_raw[4][24] = 0;
      break; /* bad trailing padding */
    case 9:
      root_raw[5][11] = 0x10;
      break; /* directory */
    case 10:
      root_raw[5][11] = 0x08;
      break; /* volume */
    case 11:
      root_raw[5][12] = 0x08;
      break; /* lowercase SFN alias */
    case 12:
      root_raw[5][4] = '1'; /* different canonical control */
      root_raw[4][13] = ax_archive_v2_lfn_checksum(root_raw[5]);
      break;
    case 13:
      root_raw[5][0] = 'X'; /* non-control SFN */
      root_raw[4][13] = ax_archive_v2_lfn_checksum(root_raw[5]);
      break;
    case 14:
      fill(root_raw[5], 0, 32);
      break; /* dangling at directory end */
    case 15:
      root_raw[5][0] = 0xe5;
      break; /* dangling at deleted slot */
    case 16:
      copy(root_raw[5], root_raw[4], 32);
      break; /* another LFN */
    case 17:
      copy(root_raw[6], root_raw[5], 32);
      controls = 2;
      break; /* duplicate SFN */
    case 18:
      copy(root_raw[6], root_raw[4], 32);
      copy(root_raw[7], root_raw[5], 32);
      controls = 2; /* duplicate complete identity */
      break;
    case 19:
      controls = 0;
      break; /* controls forbidden in this phase */
    case 20:
      copy(root_raw[0], root_raw[4], 32); /* LFN cannot attach to a manifest SFN */
      root_raw[0][13] = ax_archive_v2_lfn_checksum(root_raw[1]);
      break;
    case 21:
      copy(root_raw[2], root_raw[4], 32); /* LFN cannot attach to a manifest dir */
      root_raw[2][13] = ax_archive_v2_lfn_checksum(root_raw[3]);
      break;
    }
    copy(disk.slots, root_raw, sizeof root_raw);
    assert(verify_tree(1, controls) < 0);
    result_unchanged();
    assert(inventory.poisoned && inventory_owner.poisoned && inventory_owner.lease_owned &&
           !disk.gives);
  }
}
int main(void) {
  assert(!inventory_fixture_main());
  control_names();
  for (uint32_t empty = 0; empty < 2; ++empty)
    for (uint32_t controls = 0; controls < 3; ++controls) {
      setup_tree(empty);
      if (controls < 2)
        root_raw[0][0] = 0xe5;
      if (!controls)
        root_raw[2][0] = 0xe5;
      copy(disk.slots, root_raw, sizeof root_raw);
      struct ax_stock_tree_workspace work;
      uint8_t expected[32];
      assert(!ax_stock_inventory_tree_digest(members, 1, absent, tree, empty ? 1 : 2, &work,
                                             expected));
      int32_t status = verify_tree(empty ? 1 : 2, controls);
      assert(!status && !different(result, expected, 32));
      assert(ax_stock_journal_quiescent(&inventory_owner) && inventory_owner.lease_owned &&
             !disk.directory_live && !disk.file_live && !disk.pool[0][4] && !disk.gives);
      if (empty)
        assert(cache_acquires && cache_acquires == cache_releases);
      else
        assert(!cache_acquires && disk.calls[OPEN] == 2);
    }
  for (uint32_t fault = 1; fault <= 10; ++fault) {
    setup_tree(fault == 10);
    tree_fault = fault;
    if (fault == 1) {
      copy(root_raw[4], root_raw[1], 32);
      root_raw[4][0] = 'X';
    }
    if (fault == 2) {
      copy(child_raw[3], child_raw[2], 32);
      child_raw[3][0] = 'X';
    }
    if (fault == 3)
      child_raw[2][12] ^= 1;
    if (fault == 4)
      fat[111] = 112;
    if (fault == 5)
      disk.data[0] ^= 1;
    if (fault == 6)
      root_raw[3][0] = 0xe5;
    if (fault == 7)
      disk.scope_fault = 8;
    if (fault == 8) {
      disk.fault = ERROR;
      disk.fault_call = CLOSE;
      disk.fault_at = 3;
    }
    copy(disk.slots, root_raw, sizeof root_raw);
    assert(verify_tree(fault == 10 ? 1 : 2, 2) < 0);
    result_unchanged();
    assert(inventory.poisoned && inventory_owner.poisoned && inventory_owner.lease_owned &&
           !disk.gives);
  }
  setup_tree(0);
  root_raw[1][0] = 0xe5;
  copy(disk.slots, root_raw, sizeof root_raw);
  absent[0] = 1;
  assert(!verify_tree(2, 2) && !inventory_owner.poisoned);
  setup_tree(1);
  copy(child_raw[2], root_raw[1], 32);
  child_raw[2][0] = 'X';
  assert(verify_tree(1, 2) < 0 && inventory_owner.poisoned);
  result_unchanged();
  setup_tree(0);
  uint8_t saved[32];
  copy(saved, tree[0].member.content_sha256, 32);
  assert(ax_stock_inventory_verify_tree_controls(
             &inventory, members, 1, absent, tree, 2, &tree_producer, &tree_worker, 2,
             tree[0].member.content_sha256) == AX_REMOVAL_E_ARGUMENT);
  assert(!different(saved, tree[0].member.content_sha256, 32) && !chain_calls);
  setup_tree(0);
  tree[1].parent_index = AX_STOCK_TREE_ROOT;
  assert(verify_tree(2, 2) < 0 && !chain_calls && !inventory.poisoned);
  result_unchanged();
  setup_tree(0);
  struct ax_archive_v2_slot directory_identity[2];
  copy(root_raw[4], root_raw[3], 32);
  fill(root_raw[5], 0, 32);
  uint8_t* lfn = root_raw[3];
  fill(lfn, 0xff, 32);
  lfn[0] = 0x41;
  lfn[11] = 15;
  lfn[12] = lfn[26] = lfn[27] = 0;
  lfn[13] = ax_archive_v2_lfn_checksum(root_raw[4]);
  static const uint8_t positions[13] = {1, 3, 5, 7, 9, 14, 16, 18, 20, 22, 24, 28, 30};
  for (uint32_t i = 0; i < 13; ++i) {
    uint16_t unit = i < 8 ? directory_name[i] : i == 8 ? 0 : 0xffff;
    lfn[positions[i]] = (uint8_t)unit;
    lfn[positions[i] + 1] = (uint8_t)(unit >> 8);
  }
  snapshot_slot(directory_identity, 4, 900, root_raw[4]);
  snapshot_slot(directory_identity + 1, 3, 900, lfn);
  directory_identity[1].role = AX_ARCHIVE_V2_LFN;
  tree[0].member.slots = directory_identity;
  tree[0].member.slot_count = 2;
  root_raw[3][0] = 0xe5;
  copy(disk.slots, root_raw, sizeof root_raw);
  assert(verify_tree(2, 2) < 0 && inventory.poisoned && !disk.cwd_calls);
  result_unchanged();
  setup_tree(0);
  tree[1].member.links = &dir_link;
  tree[1].member.link_count = 1;
  tree_slots[1].raw[26] = 111;
  uint32_t before = chain_calls;
  assert(verify_tree(2, 2) < 0 && chain_calls == before);
  result_unchanged();
  assert(!inventory.poisoned);
  setup_tree(0);
  assert(ax_stock_inventory_verify(&inventory, members, 1, absent, result) < 0);
  result_unchanged();
  puts("Retained native tree inventory, empty scopes and failure owners passed");
  return 0;
}
