#include "ax_removal_owner.h"
#include "ax_removal_purge.h"
#include "ax_sha256.h"
#include "private.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

/* Explicit byte counts below are bounded by each fixture object; the only
 * variable source range is checked before subtracting its remaining length. */
static void fill_bytes(void* destination, int value, uint32_t bytes) {
  uint8_t* output = destination;
  for (uint32_t i = 0; i < bytes; ++i)
    output[i] = (uint8_t)value;
}
struct device {
  uint8_t slots[2][512];
  uint32_t length[2], slot, at, live, write, lease, serial, target, chain_free;
  uint32_t proofs, unlinks, syncs, leaves, writes, enters, reentries;
  uint32_t fault, wrong, half_unlink, reused_cluster, retained_relocated;
  struct ax_removal_owner owner;
  struct ax_removal_journal journal;
  struct ax_removal_purge engine;
  struct ax_removal_snapshot expected;
  struct ax_removal_purge_action action;
  uint8_t capsule[AX_REMOVAL_PURGE_CAPSULE_HEADER + 12 * AX_REMOVAL_PURGE_BYTES];
  uint8_t inventories[13][32];
  uint32_t inventory_index;
};
static void reenter(struct device* d) {
  if (!d->engine.busy)
    return;
  struct ax_removal_snapshot unused;
  assert(ax_removal_purge_step(&d->engine, &d->expected, &d->action, &unused) == AX_REMOVAL_E_BUSY);
  ++d->reentries;
}
static int32_t open_slot(void* user, uint32_t slot, uint32_t writing) {
  struct device* d = user;
  reenter(d);
  assert(!d->live && slot < 2);
  d->live = 1;
  d->slot = slot;
  d->at = 0;
  d->write = writing;
  if (writing)
    d->length[slot] = 0;
  return 0;
}
static int32_t read_slot(void* user, int32_t handle, void* out, uint32_t bytes) {
  struct device* d = user;
  reenter(d);
  assert(!handle && d->live && !d->write);
  assert(d->at <= d->length[d->slot] && d->length[d->slot] <= sizeof d->slots[d->slot]);
  uint32_t count = d->length[d->slot] - d->at;
  if (count > bytes)
    count = bytes;
  axl_copy(out, d->slots[d->slot] + d->at, count);
  d->at += count;
  return (int32_t)count;
}
static int32_t write_slot(void* user, int32_t handle, const void* in, uint32_t bytes) {
  struct device* d = user;
  reenter(d);
  assert(!handle && d->live && d->write && bytes == 512);
  ++d->writes;
  if ((d->fault == 9 && d->writes == 1) || (d->fault == 10 && d->writes == 2))
    bytes = 256;
  axl_copy(d->slots[d->slot], in, bytes);
  d->length[d->slot] = bytes;
  return (int32_t)bytes;
}
static int32_t close_slot(void* user, int32_t handle) {
  struct device* d = user;
  reenter(d);
  assert(!handle && d->live);
  if (d->fault == 11 && d->write)
    return -111;
  d->live = 0;
  return 0;
}
static int32_t sync_slot(void* user) {
  struct device* d = user;
  reenter(d);
  assert(!d->live);
  return 0;
}
static int32_t enter(void* user, const struct ax_removal_record* record, uint32_t* lease) {
  struct device* d = user;
  reenter(d);
  assert(!d->lease && record->operation == 1);
  d->lease = 17;
  *lease = d->lease;
  ++d->enters;
  return d->fault == 1 ? -101 : 0;
}
static int32_t prove(void* user, const struct ax_removal_purge_action* a,
                     struct ax_removal_purge_proof* p) {
  struct device* d = user;
  reenter(d);
  ++d->proofs;
  assert(d->lease && !d->live);
  if ((d->fault == 2 && d->proofs == 1) || (d->fault == 3 && d->proofs == 2) ||
      (d->fault == 6 && d->proofs == 3))
    return -102;
  /* Model the original directory-delete-before-truncate window. */
  if (!d->target && !d->chain_free)
    return AX_REMOVAL_E_RECOVERY;
  if (d->reused_cluster || d->retained_relocated)
    return AX_REMOVAL_E_CONFLICT;
  p->lease = d->lease;
  p->sequence = ++d->serial;
  p->presence = d->target ? AX_REMOVAL_PURGE_PRESENT : AX_REMOVAL_PURGE_REMOVED;
  assert(!ax_removal_purge_digest(a, p->action));
  /* These observations are supplied independently of the selected action. */
  assert(d->inventory_index + !d->target < 13);
  axl_copy(p->inventory, d->inventories[d->inventory_index + !d->target], 32);
  axl_copy(p->chain, a->wire + 96, 32);
  struct ax_sha256 hash;
  ax_sha256_begin(&hash);
  ax_sha256_update(&hash, d->capsule, d->engine.capsule_bytes);
  ax_sha256_end(&hash, p->capsule);
  if (d->wrong == 1)
    ++p->lease;
  if (d->wrong == 2)
    p->sequence = 1;
  if (d->wrong == 3)
    p->action[0] ^= 1;
  if (d->wrong == 4)
    p->inventory[0] ^= 1;
  if (d->wrong == 5)
    p->chain[0] ^= 1;
  if (d->wrong == 6)
    p->capsule[0] ^= 1;
  return 0;
}
static int32_t unlink_file(void* user, const struct ax_removal_purge_action* a) {
  struct device* d = user;
  reenter(d);
  ++d->unlinks;
  assert(d->lease && !d->live && d->target);
  /* Check actual encoded journal bytes, not an engine flag. */
  struct ax_removal_record records[2];
  assert(!ax_removal_decode(d->slots[0], d->length[0], &records[0]));
  assert(!ax_removal_decode(d->slots[1], d->length[1], &records[1]));
  uint32_t selected = records[1].generation > records[0].generation;
  uint8_t sha[32];
  assert(!ax_removal_purge_digest(a, sha));
  assert(!memcmp(sha, records[selected].hash[AX_REMOVAL_PENDING_ACTION], 32));
  if (d->fault == 4)
    return -104;
  d->target = 0;
  d->chain_free = !d->half_unlink;
  return d->half_unlink ? -105 : 0;
}
static int32_t sync_files(void* user) {
  struct device* d = user;
  reenter(d);
  ++d->syncs;
  assert(d->lease && !d->live);
  return d->fault == 5 ? -106 : 0;
}
static int32_t quiet(void* user) {
  struct device* d = user;
  reenter(d);
  if (!ax_removal_owner_quiescent(&d->owner))
    return AX_REMOVAL_E_BUSY;
  return d->fault == 7 && d->writes == 2 ? -107 : 0;
}
static int32_t leave(void* user) {
  struct device* d = user;
  reenter(d);
  ++d->leaves;
  assert(d->lease && !d->live);
  if (d->fault == 8)
    return -108;
  d->lease = 0;
  return 0;
}
static void attach(struct device* d) {
  struct ax_removal_backend io = {.user = d,
                                  .open = open_slot,
                                  .read = read_slot,
                                  .write = write_slot,
                                  .close = close_slot,
                                  .sync = sync_slot};
  assert(!ax_removal_owner_init(&d->owner, &io));
  d->journal.backend = ax_removal_owner_backend(&d->owner);
  d->engine.journal = &d->journal;
  d->engine.capsule = d->capsule;
  d->engine.capsule_bytes = axl_u32(d->capsule + 8);
  d->engine.backend = (struct ax_removal_purge_backend){.user = d,
                                                        .enter = enter,
                                                        .prove = prove,
                                                        .unlink = unlink_file,
                                                        .sync = sync_files,
                                                        .quiet = quiet,
                                                        .leave = leave};
}
static void action(struct ax_removal_purge_action* a, uint32_t index, uint32_t total) {
  fill_bytes(a, 0, sizeof *a);
  axl_copy(a->wire, "AXPURGE1", 8);
  axl_w32(a->wire + 8, index);
  axl_w32(a->wire + 12, 32);
  axl_w32(a->wire + 16, 19 + index);
  axl_w32(a->wire + 20, 3);
  axl_w32(a->wire + 24, 608 + index * 32);
  axl_w32(a->wire + 28, 7 + index);
  axl_copy(a->wire + 32, "AXRJ0   DAT", 11);
  a->wire[36] += (uint8_t)index;
  a->wire[43] = 0x20;
  a->wire[58] = (uint8_t)(7 + index);
  axl_w32(a->wire + 60, 32);
  for (uint32_t at = 64; at < 192; at += 32)
    fill_bytes(a->wire + at, at / 32, 32);
  fill_bytes(a->wire + 128, AX_REMOVAL_TERMINAL_INVENTORY + (int)index - (int)total + 1, 32);
  fill_bytes(a->wire + 160, AX_REMOVAL_TERMINAL_INVENTORY + (int)index - (int)total + 2, 32);
  axl_w32(a->wire + 192, 18);
  const char* name = index ? "AXRJ1.dat" : "AXRJ0.dat";
  for (uint32_t i = 0; name[i]; ++i)
    a->wire[196 + 2 * i] = (uint8_t)name[i];
}
static void setup(struct device* d, uint32_t total) {
  fill_bytes(d, 0, sizeof *d);
  d->target = 1;
  d->length[0] = d->length[1] = 512;
  attach(d);
  struct ax_removal_record a = {.generation = 12,
                                .phase = AX_REMOVAL_DATA_VERIFIED,
                                .operation = 1,
                                .capture_sequence = 1,
                                .boot_sequence = 1,
                                .total = total};
  fill_bytes(a.transaction, 1, sizeof a.transaction);
  for (uint32_t i = 0; i <= AX_REMOVAL_PREVIOUS_RECORD; ++i)
    if (i != AX_REMOVAL_EXPECTED_CAPSULE)
      fill_bytes(a.hash[i], (int)i + 1, 32);
  assert(!ax_removal_encode(&a, d->slots[0]));
  a.phase = AX_REMOVAL_FINAL_PURGE_READY;
  ++a.generation;
  static const uint8_t indexes[] = {0, 1, 3, 4, 5, 6, 10};
  axl_copy(d->capsule, "AXUPURG1", 8);
  d->engine.capsule_bytes = AX_REMOVAL_PURGE_CAPSULE_HEADER + total * AX_REMOVAL_PURGE_BYTES;
  axl_w32(d->capsule + 8, d->engine.capsule_bytes);
  axl_w32(d->capsule + 12, total);
  axl_copy(d->capsule + 16, a.transaction, 16);
  for (uint32_t i = 0; i < sizeof indexes; ++i)
    axl_copy(d->capsule + 32 + i * 32, a.hash[indexes[i]], 32);
  for (uint32_t i = 0; i < total; ++i) {
    struct ax_removal_purge_action item;
    action(&item, i, total);
    axl_copy(d->capsule + AX_REMOVAL_PURGE_CAPSULE_HEADER + i * AX_REMOVAL_PURGE_BYTES, item.wire,
             AX_REMOVAL_PURGE_BYTES);
  }
  struct ax_sha256 hash;
  ax_sha256_begin(&hash);
  ax_sha256_update(&hash, d->capsule, d->engine.capsule_bytes);
  ax_sha256_end(&hash, a.hash[AX_REMOVAL_EXPECTED_CAPSULE]);
  ax_removal_digest(d->slots[0], a.hash[AX_REMOVAL_PREVIOUS_RECORD]);
  assert(!ax_removal_encode(&a, d->slots[1]));
  assert(!ax_removal_inspect(&d->journal, &d->expected));
  assert(d->expected.state == AX_REMOVAL_PAIR_CHAIN);
  action(&d->action, 0, total);
  for (uint32_t i = 0; i <= total; ++i)
    fill_bytes(d->inventories[i], AX_REMOVAL_TERMINAL_INVENTORY + (int)i - (int)total + 1, 32);
}
static void cold_restart(struct device* d) {
  /* An explicit simulated power cycle discards this mock's physical owners.
   * There is deliberately no equivalent reset operation in production code. */
  assert(!d->live);
  fill_bytes(&d->owner, 0, sizeof d->owner);
  fill_bytes(&d->engine, 0, sizeof d->engine);
  d->lease = d->serial = d->fault = d->proofs = d->writes = 0;
  attach(d);
  assert(!ax_removal_inspect(&d->journal, &d->expected));
}
static void normal_and_retry(void) {
  struct device d;
  struct ax_removal_snapshot result;
  setup(&d, 2);
  assert(!ax_removal_purge_step(&d.engine, &d.expected, &d.action, &result));
  assert(d.unlinks == 1 && d.proofs == 3 && d.writes == 2 && d.leaves == 1 && !d.lease);
  assert(d.reentries > 20 && ax_removal_owner_quiescent(&d.owner));
  d.expected = result;
  assert(ax_removal_purge_step(&d.engine, &d.expected, &d.action, &result) ==
         AX_REMOVAL_E_TRANSITION);
  action(&d.action, 1, 2);
  d.inventory_index = 1;
  d.target = 1;
  assert(!ax_removal_purge_step(&d.engine, &d.expected, &d.action, &result));
  assert(d.unlinks == 2 && d.writes == 4 && !d.engine.poisoned);

  setup(&d, 1);
  d.fault = 4;
  assert(ax_removal_purge_step(&d.engine, &d.expected, &d.action, &result));
  assert(d.target && d.writes == 1 && d.lease && d.engine.poisoned);
  cold_restart(&d);
  assert(!ax_removal_purge_step(&d.engine, &d.expected, &d.action, &result));
  assert(d.writes == 1 && d.proofs == 2 && !d.target);
}
static void interrupted_unlink(void) {
  struct device d;
  struct ax_removal_snapshot result;
  setup(&d, 1);
  d.half_unlink = 1;
  assert(ax_removal_purge_step(&d.engine, &d.expected, &d.action, &result));
  assert(!d.target && !d.chain_free && d.writes == 1);
  cold_restart(&d);
  uint32_t unlinks = d.unlinks;
  assert(ax_removal_purge_step(&d.engine, &d.expected, &d.action, &result) ==
         AX_REMOVAL_E_RECOVERY);
  assert(d.unlinks == unlinks && !d.writes);

  setup(&d, 1);
  d.fault = 5; /* unlink completed; no cursor or successful sync yet */
  assert(ax_removal_purge_step(&d.engine, &d.expected, &d.action, &result));
  assert(!d.target && d.chain_free && d.writes == 1);
  cold_restart(&d);
  unlinks = d.unlinks;
  assert(!ax_removal_purge_step(&d.engine, &d.expected, &d.action, &result));
  assert(d.unlinks == unlinks && d.writes == 1 && d.proofs == 2);

  for (uint32_t problem = 0; problem < 2; ++problem) {
    setup(&d, 1);
    d.fault = 5;
    assert(ax_removal_purge_step(&d.engine, &d.expected, &d.action, &result));
    cold_restart(&d);
    d.reused_cluster = !problem;
    d.retained_relocated = problem;
    unlinks = d.unlinks;
    assert(ax_removal_purge_step(&d.engine, &d.expected, &d.action, &result) ==
           AX_REMOVAL_E_CONFLICT);
    assert(!d.writes && d.unlinks == unlinks && d.engine.lease_owned);
  }
}
static void faults(void) {
  for (uint32_t fault = 1; fault <= 11; ++fault) {
    struct device d;
    struct ax_removal_snapshot result, before;
    setup(&d, 1);
    d.fault = fault;
    fill_bytes(&result, 0xa5, sizeof result);
    before = result;
    assert(ax_removal_purge_step(&d.engine, &d.expected, &d.action, &result));
    assert(d.engine.poisoned && d.engine.lease_owned && d.lease && !d.engine.busy);
    assert(!memcmp(&result, &before, sizeof result));
    uint32_t enters = d.enters;
    assert(ax_removal_purge_step(&d.engine, &d.expected, &d.action, &result) ==
           AX_REMOVAL_E_RECOVERY);
    assert(d.enters == enters);
    if (fault == 9 || fault == 11)
      assert(!d.unlinks && d.owner.poisoned);
    if (fault == 11)
      assert(d.live && d.owner.physical_live && d.owner.close_attempted);
  }
  for (uint32_t wrong = 1; wrong <= 6; ++wrong) {
    struct device d;
    struct ax_removal_snapshot result;
    setup(&d, 1);
    d.wrong = wrong;
    assert(ax_removal_purge_step(&d.engine, &d.expected, &d.action, &result));
    assert(!d.unlinks && d.engine.poisoned);
  }
}
static void reject_descriptors(void) {
  struct device d;
  uint8_t digest[32];
  setup(&d, 1);
  assert(!ax_removal_purge_digest(&d.action, digest));
  const uint32_t offsets[] = {0, 12, 28, 32, 43, 58, 60, 192, 197, 258, 319};
  for (uint32_t i = 0; i < sizeof offsets / sizeof offsets[0]; ++i) {
    struct ax_removal_purge_action a = d.action;
    a.wire[offsets[i]] ^= offsets[i] == 43 ? 1 : 0xff;
    if (offsets[i] == 32)
      a.wire[32] = 0xe5;
    assert(ax_removal_purge_digest(&a, digest) == AX_REMOVAL_E_FORMAT);
  }
  struct ax_removal_snapshot result;
  struct ax_removal_purge_action different = d.action;
  different.wire[65] ^= 1; /* A structurally valid but unselected action. */
  assert(!ax_removal_purge_digest(&different, digest));
  assert(ax_removal_purge_step(&d.engine, &d.expected, &different, &result) ==
         AX_REMOVAL_E_CONFLICT);
  assert(!d.enters);
  d.slots[0][4] ^= 1;
  assert(ax_removal_purge_step(&d.engine, &d.expected, &d.action, &result) == AX_REMOVAL_E_STALE);
  assert(!d.unlinks && d.engine.poisoned);
}
static void rebind_capsule(struct device* d) {
  struct ax_removal_record record;
  assert(!ax_removal_decode(d->slots[1], 512, &record));
  assert(record.phase == AX_REMOVAL_FINAL_PURGE_READY);
  struct ax_sha256 hash;
  ax_sha256_begin(&hash);
  ax_sha256_update(&hash, d->capsule, d->engine.capsule_bytes);
  ax_sha256_end(&hash, record.hash[AX_REMOVAL_EXPECTED_CAPSULE]);
  assert(!ax_removal_encode(&record, d->slots[1]));
  assert(!ax_removal_inspect(&d->journal, &d->expected));
}
static void independent_inventory_boundaries(void) {
  struct device d;
  struct ax_removal_snapshot result;
  setup(&d, 1);
  /* A newly bound capsule cannot define its own current inventory oracle. */
  d.capsule[AX_REMOVAL_PURGE_CAPSULE_HEADER + 128] ^= 1;
  axl_copy(d.action.wire, d.capsule + AX_REMOVAL_PURGE_CAPSULE_HEADER, sizeof d.action.wire);
  rebind_capsule(&d);
  assert(ax_removal_purge_step(&d.engine, &d.expected, &d.action, &result) ==
         AX_REMOVAL_E_CONFLICT);
  assert(d.enters == 1 && !d.unlinks && d.engine.lease_owned);
  setup(&d, 1);
  d.capsule[AX_REMOVAL_PURGE_CAPSULE_HEADER + 160] ^= 1;
  axl_copy(d.action.wire, d.capsule + AX_REMOVAL_PURGE_CAPSULE_HEADER, sizeof d.action.wire);
  rebind_capsule(&d);
  assert(ax_removal_purge_step(&d.engine, &d.expected, &d.action, &result) ==
         AX_REMOVAL_E_CONFLICT);
  assert(!d.enters && !d.unlinks);
}
static void external_inventory_fixture(const char* capsule_path, const char* inventory_path) {
  struct device d = {0};
  FILE* file = fopen(capsule_path, "rb");
  assert(file);
  uint32_t bytes = (uint32_t)fread(d.capsule, 1, sizeof d.capsule, file);
  assert(bytes == sizeof d.capsule && fgetc(file) == EOF && !fclose(file));
  file = fopen(inventory_path, "rb");
  assert(file);
  assert(fread(d.inventories, 1, sizeof d.inventories, file) == sizeof d.inventories);
  assert(fgetc(file) == EOF && !fclose(file));
  assert(axl_u32(d.capsule + 12) == 12 && axl_u32(d.capsule + 8) == bytes);
  assert(memcmp(d.inventories[0], d.inventories[12], 32));
  assert(!memcmp(d.inventories[12], d.capsule + 224, 32));
  d.length[0] = d.length[1] = 512;
  attach(&d);
  struct ax_removal_record record = {.generation = 12,
                                     .phase = AX_REMOVAL_DATA_VERIFIED,
                                     .operation = 1,
                                     .capture_sequence = 1,
                                     .boot_sequence = 1,
                                     .total = 12};
  axl_copy(record.transaction, d.capsule + 16, 16);
  for (uint32_t i = 0; i <= AX_REMOVAL_PREVIOUS_RECORD; ++i)
    if (i != AX_REMOVAL_EXPECTED_CAPSULE)
      fill_bytes(record.hash[i], (int)i + 1, 32);
  const uint8_t indexes[] = {0, 1, 3, 4, 5, 6, 10};
  for (uint32_t i = 0; i < sizeof indexes; ++i)
    axl_copy(record.hash[indexes[i]], d.capsule + 32 + i * 32, 32);
  assert(!ax_removal_encode(&record, d.slots[0]));
  ++record.generation;
  record.phase = AX_REMOVAL_FINAL_PURGE_READY;
  fill_bytes(record.hash[AX_REMOVAL_EXPECTED_CAPSULE], 1, 32);
  ax_removal_digest(d.slots[0], record.hash[AX_REMOVAL_PREVIOUS_RECORD]);
  assert(!ax_removal_encode(&record, d.slots[1]));
  rebind_capsule(&d);
  for (uint32_t i = 0; i < 12; ++i) {
    axl_copy(d.action.wire,
             d.capsule + AX_REMOVAL_PURGE_CAPSULE_HEADER + i * AX_REMOVAL_PURGE_BYTES,
             sizeof d.action.wire);
    d.inventory_index = i;
    d.target = 1;
    d.chain_free = 0;
    struct ax_removal_snapshot result;
    assert(!ax_removal_purge_step(&d.engine, &d.expected, &d.action, &result));
    d.expected = result;
  }
  assert(!ax_removal_decode(d.expected.slot[d.expected.selected].wire, 512, &record));
  assert(record.cursor == 12 && d.unlinks == 12 && d.writes == 24 && d.leaves == 12);
  puts("external 89-to-77 inventory sequence accepted; abstract callbacks and synthetic chains "
       "only");
}
int main(int argc, char** argv) {
  if (argc == 3) {
    external_inventory_fixture(argv[1], argv[2]);
    return 0;
  }
  assert(argc == 1);
  normal_and_retry();
  interrupted_unlink();
  faults();
  reject_descriptors();
  independent_inventory_boundaries();
  puts("purge ordering, physical owner retention, fresh proof and interrupted chains passed; "
       "abstract callbacks only");
  return 0;
}
