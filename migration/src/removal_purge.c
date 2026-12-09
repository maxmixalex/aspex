#include "ax_removal_purge.h"
#include "ax_sha256.h"

static uint32_t word(const uint8_t* p) {
  return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}
static int equal(const void* left, const void* right, uint32_t bytes) {
  const uint8_t *a = left, *b = right;
  uint32_t difference = 0;
  for (uint32_t i = 0; i < bytes; ++i)
    difference |= a[i] ^ b[i];
  return !difference;
}
static int present(const uint8_t* p, uint32_t bytes) {
  uint32_t bits = 0;
  for (uint32_t i = 0; i < bytes; ++i)
    bits |= p[i];
  return bits != 0;
}
static void copy(void* output, const void* input, uint32_t bytes) {
  uint8_t* a = output;
  const uint8_t* b = input;
  for (uint32_t i = 0; i < bytes; ++i)
    a[i] = b[i];
}
static void sha(const void* input, uint32_t bytes, uint8_t out[32]) {
  struct ax_sha256 hash;
  ax_sha256_begin(&hash);
  ax_sha256_update(&hash, input, bytes);
  ax_sha256_end(&hash, out);
}
static int name_equal(const uint8_t* name, uint32_t bytes, const char* expected) {
  uint32_t i = 0;
  for (; i < bytes / 2u && expected[i]; ++i)
    if (name[2u * i] != (uint8_t)expected[i] || name[2u * i + 1u])
      return 0;
  return i * 2u == bytes && !expected[i];
}
int32_t ax_removal_purge_digest(const struct ax_removal_purge_action* action, uint8_t out[32]) {
  static const char* const names[] = {"AXRTSTG.bin", "AXRT0.bin",    "AXRT1.bin",   "AXRJ0.dat",
                                      "AXRJ1.dat",   "ASPEXUSB.DAT", "AX3MIG0.DAT", "AX3MIG1.DAT",
                                      "AXMI0.dat",   "AXMI1.dat",    "AXMH0.axf",   "AXMH1.axf"};
  if (!action || !out)
    return AX_REMOVAL_E_ARGUMENT;
  const uint8_t* a = action->wire;
  uint32_t bytes = word(a + 192), found = 0;
  if (!equal(a, "AXPURGE1", 8) || word(a + 8) >= AX_REMOVAL_MAX_PURGES || !word(a + 12) ||
      word(a + 28) < 2 || word(a + 16) > 0x07ffffffu || word(a + 12) != word(a + 60) ||
      word(a + 28) != ((uint32_t)a[58] | (uint32_t)a[59] << 8 | (uint32_t)a[52] << 16 |
                       (uint32_t)a[53] << 24) ||
      !a[32] || a[32] == 0xe5 || (a[43] & 0x1du) || !bytes || bytes > 64 || bytes % 2 ||
      present(a + 196 + bytes, AX_REMOVAL_PURGE_BYTES - 196 - bytes))
    return AX_REMOVAL_E_FORMAT;
  for (uint32_t at = 64; at < 192; at += 32)
    if (!present(a + at, 32))
      return AX_REMOVAL_E_FORMAT;
  for (uint32_t i = 0; i < sizeof(names) / sizeof(names[0]); ++i)
    found += (uint32_t)name_equal(a + 196, bytes, names[i]);
  if (found != 1)
    return AX_REMOVAL_E_FORMAT;
  sha(a, AX_REMOVAL_PURGE_BYTES, out);
  return AX_REMOVAL_OK;
}
int32_t ax_removal_purge_capsule_check(const uint8_t* bytes, uint32_t size,
                                       const struct ax_removal_record* record) {
  static const uint8_t indexes[] = {AX_REMOVAL_PLAN,
                                    AX_REMOVAL_NATIVE_CAPTURE,
                                    AX_REMOVAL_BACKUP_RECEIPT,
                                    AX_REMOVAL_ACTIVE_IDENTITY,
                                    AX_REMOVAL_FINALIZER_IMAGE,
                                    AX_REMOVAL_ORIGINAL_IMAGE,
                                    AX_REMOVAL_TERMINAL_INVENTORY};
  if (!record || ax_removal_validate(record) || record->typed ||
      (record->phase != AX_REMOVAL_FINAL_PURGE_READY && record->phase != AX_REMOVAL_FINAL_PURGING))
    return AX_REMOVAL_E_TRANSITION;
  if (!bytes || size < AX_REMOVAL_PURGE_CAPSULE_HEADER ||
      size > AX_REMOVAL_PURGE_CAPSULE_HEADER + AX_REMOVAL_MAX_PURGES * AX_REMOVAL_PURGE_BYTES ||
      !equal(bytes, "AXUPURG1", 8) || word(bytes + 8) != size ||
      word(bytes + 12) != record->total ||
      size != AX_REMOVAL_PURGE_CAPSULE_HEADER + record->total * AX_REMOVAL_PURGE_BYTES ||
      !equal(bytes + 16, record->transaction, 16))
    return AX_REMOVAL_E_FORMAT;
  uint8_t digest[32];
  sha(bytes, size, digest);
  if (!equal(digest, record->hash[AX_REMOVAL_EXPECTED_CAPSULE], 32))
    return AX_REMOVAL_E_CONFLICT;
  for (uint32_t i = 0; i < sizeof(indexes); ++i)
    if (!equal(bytes + 32 + 32 * i, record->hash[indexes[i]], 32))
      return AX_REMOVAL_E_CONFLICT;
  const uint8_t* previous = 0;
  struct ax_removal_purge_action item;
  for (uint32_t i = 0; i < record->total; ++i) {
    const uint8_t* current = bytes + AX_REMOVAL_PURGE_CAPSULE_HEADER + i * AX_REMOVAL_PURGE_BYTES;
    copy(item.wire, current, AX_REMOVAL_PURGE_BYTES);
    if (word(current + 8) != i || ax_removal_purge_digest(&item, digest) ||
        (previous && !equal(current + 128, previous, 32)))
      return AX_REMOVAL_E_FORMAT;
    previous = current + 160;
    for (uint32_t j = 0; j < i; ++j) {
      const uint8_t* other = bytes + AX_REMOVAL_PURGE_CAPSULE_HEADER + j * AX_REMOVAL_PURGE_BYTES;
      if (equal(current + 192, other + 192, 68) || word(current + 16) == word(other + 16) ||
          equal(current + 20, other + 20, 8) || word(current + 28) == word(other + 28))
        return AX_REMOVAL_E_CONFLICT;
    }
  }
  return previous && equal(previous, record->hash[AX_REMOVAL_TERMINAL_INVENTORY], 32)
             ? AX_REMOVAL_OK
             : AX_REMOVAL_E_CONFLICT;
}
static int32_t fail(struct ax_removal_purge* engine, int32_t status) {
  if (!engine->poisoned)
    engine->first_status = status;
  engine->poisoned = 1;
  engine->busy = 0;
  return status;
}
static int32_t proof(struct ax_removal_purge* engine, const struct ax_removal_purge_action* action,
                     const uint8_t digest[32], const uint8_t capsule[32], uint32_t may_be_removed,
                     uint32_t* removed) {
  struct ax_removal_purge_proof p = {0};
  int32_t status = engine->backend.prove(engine->backend.user, action, &p);
  if (status)
    return status;
  if (p.lease != engine->lease || !p.sequence || p.sequence <= engine->sequence ||
      !equal(p.action, digest, 32) || !equal(p.chain, action->wire + 96, 32) ||
      !equal(p.capsule, capsule, 32))
    return AX_REMOVAL_E_STALE;
  if (p.presence != AX_REMOVAL_PURGE_PRESENT &&
      !(may_be_removed && p.presence == AX_REMOVAL_PURGE_REMOVED))
    return AX_REMOVAL_E_RECOVERY;
  *removed = p.presence == AX_REMOVAL_PURGE_REMOVED;
  if (!equal(p.inventory, action->wire + (*removed ? 160 : 128), 32))
    return AX_REMOVAL_E_CONFLICT;
  engine->sequence = p.sequence;
  return engine->backend.quiet(engine->backend.user);
}
static void next_record(const struct ax_removal_snapshot* pair, struct ax_removal_record* next) {
  ++next->generation;
  ax_removal_digest(pair->slot[pair->selected].wire, next->hash[AX_REMOVAL_PREVIOUS_RECORD]);
}
int32_t ax_removal_purge_step(struct ax_removal_purge* engine,
                              const struct ax_removal_snapshot* expected,
                              const struct ax_removal_purge_action* input,
                              struct ax_removal_snapshot* output) {
  if (!engine || !engine->journal || !expected || !input || !output || !engine->backend.enter ||
      !engine->backend.prove || !engine->backend.unlink || !engine->backend.sync ||
      !engine->backend.quiet || !engine->backend.leave)
    return AX_REMOVAL_E_ARGUMENT;
  if (engine->busy)
    return AX_REMOVAL_E_BUSY;
  if (engine->poisoned || engine->lease_owned)
    return AX_REMOVAL_E_RECOVERY;
  struct ax_removal_purge_action action = *input;
  uint8_t digest[32];
  int32_t status = ax_removal_purge_digest(&action, digest);
  if (status)
    return status;
  struct ax_removal_snapshot pair = *expected;
  struct ax_removal_record record;
  if (pair.state != AX_REMOVAL_PAIR_CHAIN || pair.selected > 1 ||
      ax_removal_decode(pair.slot[pair.selected].wire, 512, &record) ||
      (record.phase != AX_REMOVAL_FINAL_PURGE_READY && record.phase != AX_REMOVAL_FINAL_PURGING) ||
      record.typed || record.cursor != word(action.wire + 8) || record.cursor >= record.total)
    return AX_REMOVAL_E_TRANSITION;
  status = ax_removal_purge_capsule_check(engine->capsule, engine->capsule_bytes, &record);
  if (status)
    return status;
  if (!equal(engine->capsule + AX_REMOVAL_PURGE_CAPSULE_HEADER +
                 record.cursor * AX_REMOVAL_PURGE_BYTES,
             action.wire, AX_REMOVAL_PURGE_BYTES))
    return AX_REMOVAL_E_CONFLICT;
  uint32_t pending = (uint32_t)present(record.hash[AX_REMOVAL_PENDING_ACTION], 32), removed = 0;
  if (pending && !equal(record.hash[AX_REMOVAL_PENDING_ACTION], digest, 32))
    return AX_REMOVAL_E_CONFLICT;
  engine->busy = engine->lease_owned = 1;
  engine->sequence = engine->lease = 0;
  status = engine->backend.enter(engine->backend.user, &record, &engine->lease);
  if (status || !engine->lease)
    return fail(engine, status ? status : AX_REMOVAL_E_STALE);
  struct ax_removal_snapshot fresh;
  status = ax_removal_inspect(engine->journal, &fresh);
  if (status || !equal(&fresh, &pair, sizeof(pair)))
    return fail(engine, status ? status : AX_REMOVAL_E_STALE);
  status =
      proof(engine, &action, digest, record.hash[AX_REMOVAL_EXPECTED_CAPSULE], pending, &removed);
  if (status)
    return fail(engine, status);
  if (!pending) {
    struct ax_removal_evidence capsule = {.kind = AX_REMOVAL_EVIDENCE_CAPSULE};
    copy(capsule.digest, record.hash[AX_REMOVAL_EXPECTED_CAPSULE], 32);
    uint32_t first = record.phase == AX_REMOVAL_FINAL_PURGE_READY;
    next_record(&pair, &record);
    record.phase = AX_REMOVAL_FINAL_PURGING;
    copy(record.hash[AX_REMOVAL_PENDING_ACTION], digest, 32);
    status = ax_removal_publish(engine->journal, &pair, &record, first ? &capsule : 0, &fresh);
    if (status)
      return fail(engine, status);
    pair = fresh;
    /* Journal writes cannot reuse a stale target witness. */
    status = proof(engine, &action, digest, record.hash[AX_REMOVAL_EXPECTED_CAPSULE], 0, &removed);
    if (status)
      return fail(engine, status);
  }
  if (!removed) {
    status = engine->backend.unlink(engine->backend.user, &action);
    if (status)
      return fail(engine, status);
  }
  status = engine->backend.sync(engine->backend.user);
  if (status)
    return fail(engine, status);
  status = proof(engine, &action, digest, record.hash[AX_REMOVAL_EXPECTED_CAPSULE], 1, &removed);
  if (status || !removed)
    return fail(engine, status ? status : AX_REMOVAL_E_RECOVERY);
  next_record(&pair, &record);
  ++record.cursor;
  for (uint32_t i = 0; i < 32; ++i)
    record.hash[AX_REMOVAL_PENDING_ACTION][i] = 0;
  struct ax_removal_evidence done = {.kind = AX_REMOVAL_EVIDENCE_ACTION};
  copy(done.digest, digest, 32);
  status = ax_removal_publish(engine->journal, &pair, &record, &done, &fresh);
  if (status)
    return fail(engine, status);
  status = engine->backend.quiet(engine->backend.user);
  if (status)
    return fail(engine, status);
  status = engine->backend.leave(engine->backend.user);
  if (status)
    return fail(engine, status);
  engine->busy = engine->lease_owned = 0;
  *output = fresh;
  return AX_REMOVAL_OK;
}
