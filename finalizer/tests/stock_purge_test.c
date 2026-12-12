#include "ax_archive_directory_native.h"
/* Reuse the real power-live producer/worker fixture, never a fence stub. */
#define main stock_producer_fixture_main
#include "stock_producer_fence_test.c"
#undef main
#include "ax_stock_purge.h"
#include "finalizer_admission_fixture.h"
#include "stock_chain_native.h"
#include "stock_journal_native.h"
#include "stock_purge_native.h"
#include <string.h>

static void fill(void* output, int value, size_t bytes) {
  uint8_t* target = output;
  for (size_t i = 0; i < bytes; ++i)
    target[i] = (uint8_t)value;
}
static void copy(void* output, const void* input, size_t bytes) {
  uint8_t* target = output;
  const uint8_t* source = input;
  for (size_t i = 0; i < bytes; ++i)
    target[i] = source[i];
}

static struct ax_stock_purge purge;
static struct ax_stock_inventory_member manifest[2];
static struct ax_archive_v2_slot slots[2];
static struct ax_stock_chain_link links[2][2];
static uint16_t names[2][16];
static uint8_t mask[2], capsule[AX_REMOVAL_PURGE_CAPSULE_HEADER + AX_REMOVAL_PURGE_BYTES];
static struct ax_removal_purge_action action;
static struct ax_finalizer_admission_fixture admission_fixture;
static struct ax_stock_inventory_member controls[2];
static struct ax_archive_v2_slot control_slots[2];
static struct ax_stock_chain_link control_links[2];
static uint16_t control_names[2][10];
static uint8_t* continuation_proof;
static struct ax_removal_snapshot expected, output, unchanged;
static const uint8_t transaction[16] = {1, 2, 3, 4};
static struct {
  uint8_t data[4][3072], durable[4][3072], raw[4][32];
  uint32_t length[4], fs, dir, file, selected, position, mode, last_status, fat[1024];
  uint32_t calls, unlinks, journal_writes, cache_flushes, media_flushes, gives, fat_reads;
  uint32_t unlink_fault, mutate_after_intent, fail_commit, fail_sync, fail_resource_open;
  uint32_t fail_resource_close, fail_directory_close, resource_reads, manager;
  uint32_t terminal_fault, control_unlinks;
} storage;
static void put(uint8_t* p, uint32_t value) {
  for (uint32_t i = 0; i < 4; ++i)
    p[i] = (uint8_t)(value >> (i * 8u));
}
static void hash(const void* bytes, uint32_t count, uint8_t out[32]) {
  struct ax_sha256 state;
  ax_sha256_begin(&state);
  ax_sha256_update(&state, bytes, count);
  ax_sha256_end(&state, out);
}
static void boundary(void) {
  ++storage.calls;
  assert(storage.fs == 1);
}
int32_t ax_sj_state(struct ax_stock_journal_state* out) {
  ++storage.calls;
  *out = (struct ax_stock_journal_state){
      0xa3c4, storage.manager, 0x1f84c, storage.fs, storage.fs ? 0xa3c4u : 0, 0, 0};
  return 0;
}
int32_t ax_sj_fs_take(void) {
  assert(!storage.fs);
  storage.fs = 1;
  current.workers.fs_mutex[2] = 1;
  current.workers.fs_mutex[3] = 0xa3c4;
  return 0;
}
int32_t ax_sj_fs_give(void) {
  boundary();
  assert(!storage.file && !storage.dir);
  storage.fs = current.workers.fs_mutex[2] = 0;
  ++storage.gives;
  return 0;
}
int32_t ax_sj_cwd(void) {
  boundary();
  return 0;
}
int32_t ax_sj_first(void* entry) {
  boundary();
  assert(!storage.dir);
  fill(entry, 0, 40);
  storage.dir = 1;
  return 3;
}
uint64_t ax_sj_raw_slot(int32_t descriptor, uint32_t index, uint8_t raw[32]) {
  boundary();
  assert(descriptor == 3 && storage.dir && index <= 4);
  if (index < 4)
    copy(raw, storage.raw[index], 32);
  else
    fill(raw, 0, 32);
  return (uint64_t)(index * 32u) << 32 | 900u;
}
int32_t ax_sj_name(int32_t descriptor, uint32_t index, uint16_t name[AX_SJ_NAME_UNITS]) {
  boundary();
  assert(descriptor == 3 && storage.dir && index < 4);
  name[0] = 0;
  return 0;
}
static uint32_t file_index(const uint16_t* name) {
  static const char* const all[] = {"AXUR0.DAT", "AXUR1.DAT", "ASPEXUSB.DAT", "USER.DAT"};
  for (uint32_t n = 0; n < 4; ++n) {
    uint32_t i = 0;
    while (all[n][i] && name[i] == (uint8_t)all[n][i])
      ++i;
    if (!all[n][i] && !name[i])
      return n;
  }
  assert(0);
  return 0;
}
int32_t ax_sj_open(const uint16_t* name, const char* mode) {
  boundary();
  assert(!storage.file);
  storage.selected = file_index(name);
  assert(storage.raw[storage.selected][0] != 0xe5);
  storage.mode = !strcmp(mode, "r") ? 1 : 3;
  assert(!strcmp(mode, "r") || !strcmp(mode, "r+"));
  assert(storage.selected < 2 || storage.mode == 1);
  storage.position = storage.last_status = 0;
  storage.file = 1;
  return storage.selected == 2 && storage.fail_resource_open ? -91 : 4;
}
int32_t ax_sj_handle(int32_t descriptor, uint8_t raw[44]) {
  boundary();
  assert((descriptor == 3 && storage.dir) || (descriptor == 4 && storage.file));
  fill(raw, 0, 44);
  raw[0] = 1;
  raw[2] = descriptor == 3 ? 0x10 : (uint8_t)storage.mode;
  if (descriptor == 3)
    return 0;
  uint32_t n = storage.selected, cluster = n == 3 ? 6 : n + 2;
  put(raw + 4, cluster);
  put(raw + 8, storage.position);
  put(raw + 12, cluster + storage.position / 2048u);
  put(raw + 16, 2000 + storage.position / 512u);
  put(raw + 20, storage.position % 512u);
  raw[24] = (uint8_t)(storage.position / 512u % 4u);
  put(raw + 28, 900);
  put(raw + 32, n * 32);
  put(raw + 36, storage.last_status);
  put(raw + 40, storage.length[n]);
  return 0;
}
int32_t ax_sj_read(int32_t descriptor, void* out, uint32_t bytes) {
  boundary();
  assert(descriptor == 4 && storage.file && bytes <= 1024);
  uint32_t count = storage.length[storage.selected] - storage.position;
  if (count > bytes)
    count = bytes;
  copy(out, storage.data[storage.selected] + storage.position, count);
  storage.position += count;
  if (!count)
    storage.last_status = 0xf0305008u;
  if (storage.selected == 2)
    ++storage.resource_reads;
  return (int32_t)count;
}
int32_t ax_sj_write(int32_t descriptor, const void* input, uint32_t bytes) {
  boundary();
  assert(descriptor == 4 && storage.file && storage.mode == 3 && bytes == 512 &&
         storage.selected < 2 && !storage.position);
  ++storage.journal_writes;
  if (storage.fail_commit && storage.journal_writes == 2)
    return -92;
  copy(storage.data[storage.selected], input, bytes);
  storage.position = bytes;
  if (storage.mutate_after_intent && storage.journal_writes == 1)
    storage.data[2][1024] ^= 1;
  return (int32_t)bytes;
}
int32_t ax_sj_seek_start(int32_t descriptor) {
  boundary();
  assert(descriptor == 4 && storage.file);
  storage.position = 0;
  return 0;
}
int32_t ax_sj_close(int32_t descriptor) {
  boundary();
  if (descriptor == 3) {
    assert(storage.dir);
    if (storage.fail_directory_close && purge.inventory.child.active)
      return -93;
    storage.dir = 0;
  } else {
    assert(descriptor == 4 && storage.file);
    if (storage.selected == 2 && storage.fail_resource_close)
      return -94;
    storage.file = 0;
  }
  return 0;
}
int32_t ax_sj_cache_flush(void) {
  boundary();
  assert(!storage.file && !storage.dir);
  ++storage.cache_flushes;
  return storage.fail_sync && (storage.unlinks || storage.control_unlinks) ? -95 : 0;
}
int32_t ax_sj_media_flush(void) {
  boundary();
  assert(!storage.file && !storage.dir);
  ++storage.media_flushes;
  copy(storage.durable, storage.data, sizeof storage.data);
  return 0;
}
int32_t ax_sc_geometry(struct ax_stock_chain_geometry* out) {
  boundary();
  *out = (struct ax_stock_chain_geometry){512, 4, 4096, 2, 1, 20, 9, 511};
  return 0;
}
uint32_t ax_sc_next(uint32_t cluster) {
  boundary();
  assert(cluster >= 2 && cluster < 1024);
  ++storage.fat_reads;
  return storage.fat[cluster];
}
int32_t ax_sp_unlink(const uint16_t* name) {
  boundary();
  uint32_t selected = file_index(name);
  assert(!storage.file && !storage.dir);
  if (selected < 2) {
    assert(purge.terminal_started && purge.active && purge.busy);
    assert(purge.operation.busy && journal.borrower == &purge.operation && journal.busy &&
           journal.journal.busy && journal.owner.busy && purge.control_inflight[selected]);
    assert(purge.record.phase == AX_REMOVAL_TERMINAL_SEALED);
    assert(ax_stock_purge_resume_controls(&purge, &admission_fixture.admission) ==
           AX_REMOVAL_E_BUSY);
    ++storage.control_unlinks;
    if (storage.terminal_fault == 1)
      return -98;
    storage.raw[selected][0] = 0xe5;
    if (storage.terminal_fault != 2)
      storage.fat[selected + 2] = 0;
    if (storage.terminal_fault == 4)
      storage.data[3][0] ^= 1;
    if (storage.terminal_fault == 5)
      storage.data[1][100] ^= 1;
    if (storage.terminal_fault == 6)
      admission_fixture.live[0] ^= 1;
    if (storage.terminal_fault == 7)
      admission_fixture.package[1024] ^= 1;
    if (storage.terminal_fault == 8)
      storage.fail_sync = 1;
    if (storage.terminal_fault == 9)
      continuation_proof[576u + 224u + 32u + 16u + 22u] ^= 1;
    return storage.terminal_fault == 3 ? -99 : 0;
  }
  assert(selected == 2);
  assert(purge.operation.busy && journal.borrower == &purge.operation && journal.busy &&
         journal.journal.busy && journal.owner.busy && purge.unlink_inflight);
  assert(purge.record.phase == AX_REMOVAL_FINAL_PURGING && purge.proof_sequence >= 2);
  struct ax_removal_snapshot ignored;
  assert(ax_stock_purge_step(&purge, &expected, &action, &ignored) == AX_REMOVAL_E_BUSY);
  ++storage.unlinks;
  if (storage.unlink_fault == 1)
    return -96;
  storage.raw[2][0] = 0xe5;
  if (storage.unlink_fault != 2)
    storage.fat[4] = 0;
  if (storage.unlink_fault != 2 && storage.unlink_fault != 3)
    storage.fat[5] = 0;
  if (storage.unlink_fault == 5)
    storage.fat[5] = AX_STOCK_CHAIN_EOF;
  if (storage.unlink_fault == 6)
    storage.data[3][0] ^= 1;
  return storage.unlink_fault == 4 ? -97 : 0;
}
static void seed(uint32_t pending, uint32_t removed) {
  power_profile();
  assert(!ax_stock_producer_acquire_power_live(&fence, &worker));
  assert(!ax_stock_continuity_acquire_power_live(&worker));
  journal = (struct ax_stock_journal){0};
  purge = (struct ax_stock_purge){0};
  fill(&storage, 0, sizeof storage);
  fill(manifest, 0, sizeof manifest);
  fill(slots, 0, sizeof slots);
  fill(links, 0, sizeof links);
  fill(names, 0, sizeof names);
  fill(mask, 0, sizeof mask);
  fill(capsule, 0, sizeof capsule);
  fill(&action, 0, sizeof action);
  assert(!ax_stock_journal_acquire(&journal, transaction));
  const char* raw_names[] = {"AXUR0   DAT", "AXUR1   DAT", "ASPEXUSBDAT", "USER    DAT"};
  for (uint32_t n = 0; n < 4; ++n) {
    storage.length[n] = n < 2 ? 512 : n == 2 ? 2300 : 48;
    copy(storage.raw[n], raw_names[n], 11);
    storage.raw[n][11] = 0x20;
    storage.raw[n][26] = (uint8_t)(n == 3 ? 6 : n + 2);
    put(storage.raw[n] + 28, storage.length[n]);
    for (uint32_t i = 0; i < storage.length[n]; ++i)
      storage.data[n][i] = (uint8_t)(n * 19 + i * 3);
  }
  const char* actual_names[] = {"ASPEXUSB.DAT", "USER.DAT"};
  for (uint32_t n = 0; n < 2; ++n) {
    uint32_t units = (uint32_t)strlen(actual_names[n]);
    for (uint32_t i = 0; i < units; ++i)
      names[n][i] = (uint8_t)actual_names[n][i];
    slots[n] = (struct ax_archive_v2_slot){
        .index = n + 2, .role = AX_ARCHIVE_V2_SFN, .token_low = 900, .token_high = (n + 2) * 32};
    copy(slots[n].raw, storage.raw[n + 2], 32);
    links[n][0] = (struct ax_stock_chain_link){n ? 6 : 4, n ? AX_STOCK_CHAIN_EOF : 5};
    links[n][1] = (struct ax_stock_chain_link){5, AX_STOCK_CHAIN_EOF};
    manifest[n] = (struct ax_stock_inventory_member){.name = names[n],
                                                     .name_units = units,
                                                     .bytes = storage.length[n + 2],
                                                     .slots = slots + n,
                                                     .slot_count = 1,
                                                     .links = links[n],
                                                     .link_count = n ? 1 : 2};
    hash(storage.data[n + 2], storage.length[n + 2], manifest[n].content_sha256);
  }
  storage.fat[4] = 5;
  storage.fat[5] = storage.fat[6] = AX_STOCK_CHAIN_EOF;
  copy(action.wire, "AXPURGE1", 8);
  put(action.wire + 12, manifest[0].bytes);
  put(action.wire + 16, 2);
  put(action.wire + 20, 900);
  put(action.wire + 24, 64);
  put(action.wire + 28, 4);
  copy(action.wire + 32, slots[0].raw, 32);
  copy(action.wire + 64, manifest[0].content_sha256, 32);
  assert(!ax_stock_inventory_chain_digest(manifest, action.wire + 96));
  assert(!ax_stock_inventory_digest(manifest, 2, mask, action.wire + 128));
  mask[0] = 1;
  assert(!ax_stock_inventory_digest(manifest, 2, mask, action.wire + 160));
  put(action.wire + 192, manifest[0].name_units * 2u);
  for (uint32_t i = 0; i < manifest[0].name_units; ++i)
    action.wire[196 + 2u * i] = (uint8_t)names[0][i];
  uint8_t action_hash[32];
  assert(!ax_removal_purge_digest(&action, action_hash));
  struct ax_removal_record record = {.generation = 12,
                                     .phase = AX_REMOVAL_DATA_VERIFIED,
                                     .operation = 1,
                                     .capture_sequence = 1,
                                     .boot_sequence = 1,
                                     .total = 1};
  copy(record.transaction, transaction, 16);
  for (uint32_t i = 0; i <= AX_REMOVAL_PREVIOUS_RECORD; ++i)
    if (i != AX_REMOVAL_EXPECTED_CAPSULE)
      fill(record.hash[i], (int)i + 1, 32);
  copy(record.hash[AX_REMOVAL_TERMINAL_INVENTORY], action.wire + 160, 32);
  assert(!ax_removal_encode(&record, storage.data[0]));
  static const uint8_t indexes[] = {0, 1, 3, 4, 5, 6, 10};
  copy(capsule, "AXUPURG1", 8);
  put(capsule + 8, sizeof capsule);
  put(capsule + 12, 1);
  copy(capsule + 16, transaction, 16);
  for (uint32_t i = 0; i < sizeof indexes; ++i)
    copy(capsule + 32 + i * 32, record.hash[indexes[i]], 32);
  copy(capsule + AX_REMOVAL_PURGE_CAPSULE_HEADER, action.wire, sizeof action.wire);
  hash(capsule, sizeof capsule, record.hash[AX_REMOVAL_EXPECTED_CAPSULE]);
  record.phase = AX_REMOVAL_FINAL_PURGE_READY;
  ++record.generation;
  ax_removal_digest(storage.data[0], record.hash[AX_REMOVAL_PREVIOUS_RECORD]);
  assert(!ax_removal_encode(&record, storage.data[1]));
  if (pending) {
    record.phase = AX_REMOVAL_FINAL_PURGING;
    ++record.generation;
    copy(record.hash[AX_REMOVAL_PENDING_ACTION], action_hash, 32);
    ax_removal_digest(storage.data[1], record.hash[AX_REMOVAL_PREVIOUS_RECORD]);
    assert(!ax_removal_encode(&record, storage.data[0]));
  }
  if (removed) {
    storage.raw[2][0] = 0xe5;
    storage.fat[4] = storage.fat[5] = 0;
  }
  assert(!ax_removal_inspect(&journal.journal, &expected));
  assert(expected.state == AX_REMOVAL_PAIR_CHAIN);
  fill(mask, 0xa5, sizeof mask); /* Caller scratch is not removal authority. */
  assert(!ax_stock_purge_init(&purge, &journal, &fence, &worker, manifest, 2, mask, sizeof mask,
                              capsule, sizeof capsule));
  fill(&output, 0xa5, sizeof output);
  unchanged = output;
}
static void retained_failure(void) {
  assert(ax_stock_purge_step(&purge, &expected, &action, &output) != 0);
  assert(!memcmp(&output, &unchanged, sizeof output));
  assert(purge.engine.poisoned && purge.engine.lease_owned && journal.lease_owned &&
         storage.fs == 1);
  assert(!storage.gives && !resumes && !fence.released);
  uint32_t calls = storage.calls, unlinks = storage.unlinks;
  assert(ax_stock_purge_step(&purge, &expected, &action, &output) == AX_REMOVAL_E_RECOVERY);
  assert(storage.calls == calls && storage.unlinks == unlinks);
  assert(ax_stock_journal_release(&journal) == AX_REMOVAL_E_RECOVERY);
  assert(!storage.gives);
  assert(ax_stock_purge_init(&purge, &journal, &fence, &worker, manifest, 2, mask, sizeof mask,
                             capsule, sizeof capsule) == AX_REMOVAL_E_RECOVERY);
}
static void successful_actions(void) {
  for (uint32_t pending = 0; pending < 2; ++pending)
    for (uint32_t removed = 0; removed <= pending; ++removed) {
      seed(pending, removed);
      assert(!ax_stock_purge_step(&purge, &expected, &action, &output));
      struct ax_removal_record record;
      assert(!ax_removal_decode(output.slot[output.selected].wire, 512, &record));
      assert(record.cursor == 1 && record.phase == AX_REMOVAL_FINAL_PURGING);
      assert(storage.unlinks == !removed && storage.journal_writes == (pending ? 1u : 2u));
      assert(!memcmp(storage.durable, storage.data, sizeof storage.data));
      assert(!purge.engine.lease_owned && !purge.active && !purge.poisoned && journal.lease_owned &&
             ax_stock_journal_quiescent(&journal));
      assert(storage.fs == 1 && !storage.gives && !resumes && fence.ready && worker.ready);
      assert(storage.fat_reads >= 3 && storage.raw[2][0] == 0xe5 && !storage.fat[4] &&
             !storage.fat[5]);
    }
}
static void protected_digest(uint8_t output_hash[32]) {
  struct ax_sha256 state;
  ax_sha256_begin(&state);
  const void* objects[] = {&purge, &journal, &fence,  &worker, manifest,  slots,
                           links,  names,    capsule, mask,    &expected, &action};
  const uint32_t sizes[] = {sizeof purge,    sizeof journal, sizeof fence,    sizeof worker,
                            sizeof manifest, sizeof slots,   sizeof links,    sizeof names,
                            sizeof capsule,  sizeof mask,    sizeof expected, sizeof action};
  for (uint32_t i = 0; i < sizeof sizes / sizeof sizes[0]; ++i)
    ax_sha256_update(&state, objects[i], sizes[i]);
  ax_sha256_end(&state, output_hash);
}
static void wrapper_boundaries(void) {
  void* protected[] = {&purge.observed, &journal, &fence,  &worker, manifest,  slots,
                       links,           names,    capsule, mask,    &expected, &action};
  for (uint32_t i = 0; i < sizeof protected / sizeof protected[0]; ++i) {
    seed(0, 0);
    uint32_t calls = storage.calls;
    uint8_t before[32], after[32];
    protected_digest(before);
    assert(ax_stock_purge_step(&purge, &expected, &action, protected[i]) == AX_REMOVAL_E_ARGUMENT);
    protected_digest(after);
    assert(!memcmp(before, after, 32) && storage.calls == calls);
    if (i < 10) {
      assert(ax_stock_purge_step(&purge, protected[i], &action, &output) == AX_REMOVAL_E_ARGUMENT);
      protected_digest(after);
      assert(!memcmp(before, after, 32) && storage.calls == calls);
    }
  }
  seed(0, 0);
  purge.engine.backend.unlink = 0;
  uint32_t calls = storage.calls;
  assert(ax_stock_purge_step(&purge, &expected, &action, &output) == AX_REMOVAL_E_RECOVERY);
  assert(storage.calls == calls && !storage.unlinks && purge.poisoned && journal.poisoned &&
         !memcmp(&output, &unchanged, sizeof output));
  seed(0, 0);
  assert(!ax_stock_purge_step(
      &purge, &expected,
      (const struct ax_removal_purge_action*)(capsule + AX_REMOVAL_PURGE_CAPSULE_HEADER), &output));
  assert(storage.unlinks == 1);
}
static void seed_terminal(void) {
  seed(0, 0);
  assert(!ax_stock_purge_step(&purge, &expected, &action, &output));
  struct ax_removal_record sealed;
  assert(!ax_removal_decode(output.slot[output.selected].wire, 512, &sealed));
  ++sealed.generation;
  sealed.phase = AX_REMOVAL_TERMINAL_SEALED;
  assert(!ax_finalizer_admission_fixture(&admission_fixture, &sealed, capsule, sizeof capsule));
  assert(!ax_removal_encode(&sealed, storage.data[0]));
  copy(storage.data[1], storage.data[0], 512);
  copy(storage.durable, storage.data, sizeof storage.data);
  fill(controls, 0, sizeof controls);
  fill(control_slots, 0, sizeof control_slots);
  fill(control_names, 0, sizeof control_names);
  for (uint32_t n = 0; n < 2; ++n) {
    const char* name = n ? "AXUR1.DAT" : "AXUR0.DAT";
    for (uint32_t i = 0; i < 9; ++i)
      control_names[n][i] = (uint8_t)name[i];
    control_slots[n] = (struct ax_archive_v2_slot){
        .index = n, .role = AX_ARCHIVE_V2_SFN, .token_low = 900, .token_high = n * 32};
    copy(control_slots[n].raw, storage.raw[n], 32);
    control_links[n] = (struct ax_stock_chain_link){n + 2, AX_STOCK_CHAIN_EOF};
    storage.fat[n + 2] = AX_STOCK_CHAIN_EOF;
    controls[n] = (struct ax_stock_inventory_member){.name = control_names[n],
                                                     .name_units = 9,
                                                     .bytes = 512,
                                                     .slots = control_slots + n,
                                                     .slot_count = 1,
                                                     .links = control_links + n,
                                                     .link_count = 1};
    hash(storage.data[n], 512, controls[n].content_sha256);
  }
}
/* Unit-only durable medium reload. The old poisoned owners are abandoned only
 * because this simulates a new cold process. Product code exposes no reset. */
static void cold_owners(void) {
  power_profile();
  assert(!ax_stock_producer_acquire_power_live(&fence, &worker));
  assert(!ax_stock_continuity_acquire_power_live(&worker));
  journal = (struct ax_stock_journal){0};
  purge = (struct ax_stock_purge){0};
  storage.fs = storage.file = storage.dir = 0;
  storage.terminal_fault = storage.fail_sync = storage.control_unlinks = 0;
  assert(!ax_stock_journal_acquire(&journal, transaction));
  assert(!ax_stock_purge_init(&purge, &journal, &fence, &worker, manifest, 2, mask, sizeof mask,
                              capsule, sizeof capsule));
}
static void continued_package(void) {
  assert(!ax_stock_purge_prepare_controls(&purge, &admission_fixture.admission, controls));
  assert(!storage.control_unlinks && !purge.terminal_complete && purge.active && !purge.busy);
  assert(storage.raw[0][0] != 0xe5 && storage.raw[1][0] != 0xe5 &&
         storage.fat[2] == AX_STOCK_CHAIN_EOF && storage.fat[3] == AX_STOCK_CHAIN_EOF);
  uint32_t end = admission_fixture.admission.package_bytes;
  continuation_proof = admission_fixture.package + admission_fixture.admission.stored_package_bytes;
  assert(admission_fixture.admission.stored_package_bytes + 1024 <=
         sizeof admission_fixture.package);
  fill(continuation_proof, 0, 1024);
  copy(continuation_proof, "AXFCTL01", 8);
  put(continuation_proof + 8, 1);
  put(continuation_proof + 12, 1024);
  copy(continuation_proof + 16, transaction, 16);
  copy(continuation_proof + 64, purge.terminal_sealed, 512);
  hash(purge.terminal_sealed, 512, continuation_proof + 32);
  for (uint32_t i = 0; i < 2; ++i) {
    uint8_t* c = continuation_proof + 576u + 224u * i;
    copy(c, control_names[i], 18);
    put(c + 20, 512);
    put(c + 24, controls[i].slot_count);
    put(c + 28, 1);
    copy(c + 32, controls[i].slots, controls[i].slot_count * sizeof(*controls[i].slots));
    copy(c + 128, controls[i].links, 8);
    copy(c + 136, controls[i].content_sha256, 32);
  }
  put(admission_fixture.package + AX_FINALIZER_ADMISSION_MODE_OFFSET,
      AX_FINALIZER_ADMISSION_CONTINUE_MODE);
  put(admission_fixture.package + 100, end);
  put(admission_fixture.package + 104, 1024);
  put(admission_fixture.package + 16, end + 1024);
  admission_fixture.admission.package_bytes = end + 1024;
  admission_fixture.admission.stored_package_bytes += 1024;
  assert(!ax_finalizer_admission_check(&admission_fixture.admission));
  copy(admission_fixture.canonical, admission_fixture.package, 1024);
  copy(admission_fixture.canonical + end, continuation_proof, 1024);
  uint8_t canonical_digest[32], resident_digest[32];
  hash(admission_fixture.canonical, end + 1024, canonical_digest);
  assert(!ax_finalizer_admission_digest(&admission_fixture.admission, resident_digest));
  for (uint32_t i = 0; i < 32; ++i)
    assert(canonical_digest[i] == resident_digest[i]);
  /* Host fsync/reopen is tested by the real builder, not invented here. */
  assert(ax_stock_purge_resume_controls(&purge, &admission_fixture.admission) ==
         AX_REMOVAL_E_RECOVERY);
}
static void seed_continuation(uint32_t missing) {
  seed_terminal();
  continued_package();
  cold_owners();
  for (uint32_t i = 0; i < 2; ++i)
    if (missing & (1u << i)) {
      storage.raw[i][0] = 0xe5;
      storage.fat[i + 2] = 0;
    }
}
static void terminal_controls(void) {
  seed_terminal();
  uint32_t calls = storage.calls;
  assert(ax_stock_purge_resume_controls(&purge, &admission_fixture.admission) ==
         AX_REMOVAL_E_RECOVERY);
  assert(storage.calls == calls && !storage.control_unlinks); /* No external proof. */
  for (uint32_t missing = 0; missing < 4; ++missing) {
    seed_continuation(missing);
    assert(!ax_stock_purge_resume_controls(&purge, &admission_fixture.admission));
    assert(purge.terminal_complete && purge.controls_removed == 3 && !purge.poisoned &&
           !purge.active && !purge.busy &&
           storage.control_unlinks == 2u - (missing & 1u) - ((missing >> 1u) & 1u));
    assert(storage.raw[0][0] == 0xe5 && storage.raw[1][0] == 0xe5 && !storage.fat[2] &&
           !storage.fat[3] && !storage.fat[4] && !storage.fat[5]);
    assert(journal.lease_owned && ax_stock_journal_quiescent(&journal) && storage.fs &&
           !storage.gives && !resumes && fence.ready && worker.ready);
    calls = storage.calls;
    assert(ax_stock_purge_resume_controls(&purge, &admission_fixture.admission) ==
           AX_REMOVAL_E_RECOVERY);
    assert(storage.calls == calls);
  }
  for (uint32_t fault = 1; fault <= 9; ++fault) {
    seed_continuation(0);
    storage.terminal_fault = fault;
    assert(ax_stock_purge_resume_controls(&purge, &admission_fixture.admission));
    assert(purge.poisoned && journal.poisoned && journal.lease_owned && !purge.terminal_complete &&
           storage.control_unlinks == 1 && storage.fs && !storage.gives && !resumes);
    if (fault == 1 || fault == 3)
      assert(purge.control_inflight[0] && purge.operation.poisoned &&
             journal.borrower == &purge.operation);
    calls = storage.calls;
    assert(ax_stock_purge_resume_controls(&purge, &admission_fixture.admission) ==
           AX_REMOVAL_E_RECOVERY);
    assert(storage.calls == calls && storage.control_unlinks == 1);
  }
  for (uint32_t fault = 0; fault < 8; ++fault) {
    seed_terminal();
    if (fault == 0)
      storage.data[1][100] ^= 1;
    else if (fault == 1)
      controls[0].content_sha256[0] ^= 1;
    else if (fault == 2) {
      control_links[0].cluster = 4;
      control_slots[0].raw[26] = 4;
    } else if (fault == 3)
      control_slots[0].index = slots[0].index;
    else if (fault == 4)
      control_slots[0].token_high = slots[0].token_high;
    else if (fault == 5)
      admission_fixture.package[1024] ^= 1;
    else if (fault == 6)
      admission_fixture.live[0] ^= 1;
    else
      journal.transaction[0] ^= 1;
    assert(ax_stock_purge_prepare_controls(&purge, &admission_fixture.admission, controls));
    assert(!storage.control_unlinks && storage.fs && !storage.gives && !resumes);
  }
  /* Cold continuation accepts an uncertain prior successful deletion only
   * after new actual absence/free proofs; a retained cluster never retries. */
  for (uint32_t fault = 2; fault <= 3; ++fault) {
    seed_continuation(0);
    storage.terminal_fault = fault;
    assert(ax_stock_purge_resume_controls(&purge, &admission_fixture.admission));
    cold_owners();
    int32_t status = ax_stock_purge_resume_controls(&purge, &admission_fixture.admission);
    assert(fault == 2 ? status != 0 && !storage.control_unlinks
                      : status == 0 && storage.control_unlinks == 1 && purge.terminal_complete);
  }
  for (uint32_t missing = 1; missing < 4; ++missing) {
    seed_continuation(missing);
    storage.fat[missing & 1u ? 2 : 3] = AX_STOCK_CHAIN_EOF;
    assert(ax_stock_purge_resume_controls(&purge, &admission_fixture.admission));
    assert(!storage.control_unlinks && !purge.terminal_complete && journal.lease_owned);
  }
  seed_continuation(1);
  storage.data[1][100] ^= 1;
  assert(ax_stock_purge_resume_controls(&purge, &admission_fixture.admission));
  assert(!storage.control_unlinks);
}
static void checkpoint_verification(void) {
  for (uint32_t pending = 0; pending < 2; ++pending)
    for (uint32_t removed = 0; removed <= pending; ++removed) {
      seed(pending, removed);
      struct ax_removal_snapshot saved = expected;
      assert(!ax_stock_purge_verify_checkpoint(&purge, &expected));
      assert(!memcmp(&expected, &saved, sizeof saved) && !storage.unlinks &&
             !storage.journal_writes && !purge.active && !purge.busy && !purge.engine.lease_owned &&
             journal.lease_owned && storage.fs);
      assert(!ax_stock_purge_step(&purge, &expected, &action, &output));
      uint32_t writes = storage.journal_writes, unlinks = storage.unlinks;
      assert(!ax_stock_purge_verify_checkpoint(&purge, &output));
      assert(storage.journal_writes == writes && storage.unlinks == unlinks && !purge.active &&
             journal.lease_owned);
    }
  for (uint32_t cluster = 4; cluster <= 5; ++cluster) {
    seed(0, 0);
    assert(!ax_stock_purge_step(&purge, &expected, &action, &output));
    storage.fat[cluster] = AX_STOCK_CHAIN_EOF;
    uint32_t writes = storage.journal_writes, unlinks = storage.unlinks;
    assert(ax_stock_purge_verify_checkpoint(&purge, &output));
    assert(purge.poisoned && journal.lease_owned && storage.journal_writes == writes &&
           storage.unlinks == unlinks);
  }
  seed(0, 1);
  assert(ax_stock_purge_verify_checkpoint(&purge, &expected));
  assert(!storage.unlinks && !storage.journal_writes && journal.lease_owned);
  seed(0, 0);
  uint32_t calls = storage.calls;
  assert(ax_stock_purge_verify_checkpoint(&purge, &purge.observed) == AX_REMOVAL_E_ARGUMENT);
  assert(storage.calls == calls && !purge.poisoned);
  expected.slot[0].wire[100] ^= 1;
  assert(ax_stock_purge_verify_checkpoint(&purge, &expected) == AX_REMOVAL_E_STALE);
  assert(!storage.unlinks && !storage.journal_writes && journal.lease_owned);
  seed(0, 0);
  storage.fail_resource_open = 1;
  assert(ax_stock_purge_verify_checkpoint(&purge, &expected));
  assert(purge.inventory.child.unknown_open_owner && storage.file && journal.lease_owned);
  calls = storage.calls;
  assert(ax_stock_purge_verify_checkpoint(&purge, &expected) == AX_REMOVAL_E_RECOVERY);
  assert(storage.calls == calls);
}
#ifndef AX_STOCK_PURGE_TEST_MAIN
#define AX_STOCK_PURGE_TEST_MAIN main
#endif
int AX_STOCK_PURGE_TEST_MAIN(void) {
  checkpoint_verification();
  terminal_controls();
  successful_actions();
  wrapper_boundaries();
  for (uint32_t fault = 1; fault <= 6; ++fault) {
    seed(0, 0);
    storage.unlink_fault = fault;
    retained_failure();
    assert(storage.unlinks == 1 && storage.journal_writes == 1);
    if (fault == 1 || fault == 4)
      assert(purge.unlink_inflight && purge.operation.poisoned &&
             journal.borrower == &purge.operation);
  }
  seed(0, 0);
  storage.mutate_after_intent = 1;
  retained_failure();
  assert(!storage.unlinks && storage.journal_writes == 1 && storage.resource_reads);
  seed(0, 0);
  storage.fail_commit = 1;
  retained_failure();
  assert(storage.unlinks == 1);
  seed(0, 0);
  storage.fail_sync = 1;
  retained_failure();
  assert(storage.unlinks == 1);
  seed(0, 0);
  storage.fail_resource_open = 1;
  retained_failure();
  assert(!storage.unlinks && purge.inventory.child.unknown_open_owner && storage.file);
  seed(0, 0);
  storage.fail_resource_close = 1;
  retained_failure();
  assert(!storage.unlinks && purge.inventory.child.close_uncertain && storage.file);
  seed(0, 0);
  storage.fail_directory_close = 1;
  retained_failure();
  assert(!storage.unlinks && purge.inventory.child.close_uncertain && storage.dir);
  for (uint32_t cluster = 4; cluster <= 5; ++cluster) {
    seed(1, 1);
    storage.fat[cluster] = AX_STOCK_CHAIN_EOF;
    retained_failure();
    assert(!storage.unlinks && !storage.journal_writes);
  }
  seed(0, 1);
  retained_failure();
  assert(!storage.unlinks && !storage.journal_writes);
  seed(0, 0);
  current.dma[0][0][1] = 1;
  retained_failure();
  assert(!storage.unlinks);
  seed(0, 0);
  worker.power_live = 0;
  retained_failure();
  assert(!storage.unlinks);
  seed(0, 0);
  storage.data[0][100] ^= 1;
  retained_failure();
  assert(!storage.unlinks);
  /* The manifest is independently bound to the capsule before unlink. */
  for (uint32_t field = 0; field < 5; ++field) {
    seed(0, 0);
    if (field == 0)
      slots[0].token_low ^= 1;
    else if (field == 1)
      slots[0].index += 1;
    else if (field == 2)
      slots[0].raw[22] ^= 1;
    else if (field == 3)
      manifest[0].content_sha256[0] ^= 1;
    else {
      links[0][0].next = 7;
      links[0][1].cluster = 7;
    }
    retained_failure();
    assert(!storage.unlinks && !storage.journal_writes);
  }
  seed(0, 0);
  capsule[400] ^= 1;
  uint32_t calls = storage.calls;
  assert(ax_stock_purge_step(&purge, &expected, &action, &output) == AX_REMOVAL_E_CONFLICT);
  assert(storage.calls == calls && !storage.unlinks && !purge.active &&
         !memcmp(&output, &unchanged, sizeof output));
  puts("Stock purge uses real durable journal, live fence, complete inventory and retained native "
       "owners");
  return 0;
}

/* This existing purge fixture exercises the unchanged root-only verifier.
 * A CWD/scoped native call here is a regression, never a synthetic success. */
int32_t ax_archive_directory_native_state(struct ax_archive_directory_state* s) {
  (void)s;
  assert(0);
  return -1;
}
int32_t ax_archive_directory_native_cwd(const char* path) {
  (void)path;
  assert(0);
  return -1;
}
int32_t ax_archive_directory_native_first(void* entry) {
  (void)entry;
  assert(0);
  return -1;
}
int32_t ax_archive_directory_native_close(int32_t descriptor) {
  (void)descriptor;
  assert(0);
  return -1;
}
int32_t ax_archive_directory_native_slot(int32_t descriptor, uint32_t index,
                                         struct ax_archive_v2_slot* slot) {
  (void)descriptor;
  (void)index;
  (void)slot;
  assert(0);
  return -1;
}
