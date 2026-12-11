#include "ax_stock_purge.h"
#include "ax_finalizer_admission.h"
#include "stock_fs_borrow_internal.h"
#include "stock_journal_native.h"
#include "stock_purge_native.h"

static uint32_t same(const void* a, const void* b, uint32_t bytes) {
  const uint8_t *x = a, *y = b;
  uint32_t different = 0;
  for (uint32_t i = 0; i < bytes; ++i)
    different |= x[i] ^ y[i];
  return !different;
}
static uint32_t word(const uint8_t* p) {
  return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}
static uint32_t any(const void* input, uint32_t bytes) {
  const uint8_t* p = input;
  uint32_t result = 0;
  for (uint32_t i = 0; i < bytes; ++i)
    result |= p[i];
  return result;
}
static void copy(void* output, const void* input, uint32_t bytes) {
  uint8_t* out = output;
  const uint8_t* in = input;
  for (uint32_t i = 0; i < bytes; ++i)
    out[i] = in[i];
}
static uint32_t overlap(const void* a, uint32_t bytes, const void* b, uint32_t count) {
  uintptr_t x = (uintptr_t)a, y = (uintptr_t)b;
  if (!bytes || !count)
    return 0;
  return x > UINTPTR_MAX - bytes || y > UINTPTR_MAX - count || (x < y + count && y < x + bytes);
}
static void sha(const uint8_t* p, uint32_t bytes, uint8_t output[32]) {
  struct ax_sha256 hash;
  ax_sha256_begin(&hash);
  ax_sha256_update(&hash, p, bytes);
  ax_sha256_end(&hash, output);
}
static int32_t fail(struct ax_stock_purge* s, int32_t status) {
  if (!status)
    status = AX_REMOVAL_E_RECOVERY;
  if (!s->poisoned)
    s->first_status = status;
  s->poisoned = 1;
  s->busy = 0;
  if (s->parent && !s->parent->poisoned) {
    s->parent->first_status = status;
    s->parent->poisoned = 1;
  }
  return status;
}
static int32_t quiet(void* user) {
  struct ax_stock_purge* s = user;
  if (!s || s->initialized != 1)
    return AX_REMOVAL_E_ARGUMENT;
  if (s->poisoned || !s->active || !s->parent || !s->producer || !s->worker ||
      s->engine.journal != &s->parent->journal || s->engine.backend.user != s ||
      s->producer->worker != s->worker || s->producer->power_live != 1 ||
      s->worker->power_live != 1 || !s->parent->lease_owned ||
      !ax_stock_journal_quiescent(s->parent))
    return fail(s, AX_REMOVAL_E_RECOVERY);
  int32_t status = ax_stock_journal_check_lease(s->parent, 0);
  if (!status)
    status = ax_stock_continuity_check(s->worker);
  if (!status)
    status = ax_stock_producer_check(s->producer);
  return status ? fail(s, status) : 0;
}
static int32_t inspect(struct ax_stock_purge* s) {
  int32_t status = quiet(s);
  if (!status)
    status = ax_removal_inspect(&s->parent->journal, &s->observed);
  if (!status && (s->observed.state != AX_REMOVAL_PAIR_CHAIN || s->observed.selected > 1))
    status = AX_REMOVAL_E_CONFLICT;
  if (!status)
    status = ax_removal_decode(s->observed.slot[s->observed.selected].wire, 512, &s->record);
  if (!status)
    status = ax_removal_purge_capsule_check(s->engine.capsule, s->engine.capsule_bytes, &s->record);
  if (!status)
    status = quiet(s);
  if (status)
    return fail(s, status);
  sha(s->engine.capsule, s->engine.capsule_bytes, s->capsule_digest);
  return 0;
}
static uint32_t name_matches(const struct ax_stock_inventory_member* m, const uint8_t* a) {
  if (m->name_units * 2u != word(a + 192))
    return 0;
  for (uint32_t i = 0; i < m->name_units; ++i)
    if (m->name[i] != ((uint16_t)a[196 + 2u * i] | (uint16_t)a[197 + 2u * i] << 8))
      return 0;
  return 1;
}
static int32_t bind_action(struct ax_stock_purge* s, const uint8_t* a, uint32_t* member) {
  uint32_t found = 0;
  for (uint32_t i = 0; i < s->member_count; ++i)
    if (name_matches(s->members + i, a)) {
      *member = i;
      ++found;
    }
  if (found != 1)
    return AX_REMOVAL_E_CONFLICT;
  const struct ax_stock_inventory_member* m = s->members + *member;
  uint8_t chain[32];
  int32_t status = ax_stock_inventory_chain_digest(m, chain);
  if (status)
    return status;
  if (m->bytes != word(a + 12) || m->slots[0].index != word(a + 16) ||
      m->slots[0].token_low != word(a + 20) || m->slots[0].token_high != word(a + 24) ||
      !same(m->slots[0].raw, a + 32, 32) || !same(m->content_sha256, a + 64, 32) ||
      !same(chain, a + 96, 32))
    return AX_REMOVAL_E_CONFLICT;
  return 0;
}
static int32_t inventory_digest(struct ax_stock_purge* s, uint8_t output[32]) {
  if (s->tree_count)
    return ax_stock_inventory_tree_digest(
        s->members, s->member_count, s->absent, s->tree, s->tree_count,
        (struct ax_stock_tree_workspace*)s->inventory.chain.visited, output);
  return ax_stock_inventory_digest(s->members, s->member_count, s->absent, output);
}
static int32_t inventory_verify(struct ax_stock_purge* s, uint32_t controls, uint8_t output[32]) {
  if (s->tree_count)
    return ax_stock_inventory_verify_tree_controls(&s->inventory, s->members, s->member_count,
                                                   s->absent, s->tree, s->tree_count, s->producer,
                                                   s->worker, controls, output);
  return ax_stock_inventory_verify_controls(&s->inventory, s->members, s->member_count, s->absent,
                                            controls, output);
}
static int32_t bind_manifest(struct ax_stock_purge* s) {
  for (uint32_t i = 0; i < s->member_count; ++i)
    s->absent[i] = 0;
  uint8_t digest[32];
  int32_t status = inventory_digest(s, digest);
  for (uint32_t i = 0; i < s->record.total && !status; ++i) {
    const uint8_t* a =
        s->engine.capsule + AX_REMOVAL_PURGE_CAPSULE_HEADER + i * AX_REMOVAL_PURGE_BYTES;
    status = bind_action(s, a, s->member_for_action + i);
    if (!status && (!same(digest, a + 128, 32) || s->absent[s->member_for_action[i]]))
      status = AX_REMOVAL_E_CONFLICT;
    if (!status) {
      s->absent[s->member_for_action[i]] = 1;
      status = inventory_digest(s, digest);
      if (!status && !same(digest, a + 160, 32))
        status = AX_REMOVAL_E_CONFLICT;
    }
  }
  return status;
}
static uint32_t fixed_record(const struct ax_stock_purge* s) {
  const struct ax_removal_record *a = &s->entry, *b = &s->record;
  if (a->operation != b->operation || a->flags != b->flags ||
      !same(a->transaction, b->transaction, 16) || a->capture_sequence != b->capture_sequence ||
      a->boot_sequence != b->boot_sequence || a->total != b->total || a->status != b->status ||
      b->typed ||
      (b->phase != AX_REMOVAL_FINAL_PURGE_READY && b->phase != AX_REMOVAL_FINAL_PURGING))
    return 0;
  for (uint32_t i = 0; i < AX_REMOVAL_HASHES; ++i)
    if (i != AX_REMOVAL_PREVIOUS_RECORD && i != AX_REMOVAL_PENDING_ACTION &&
        !same(a->hash[i], b->hash[i], 32))
      return 0;
  return 1;
}
static int32_t enter(void* user, const struct ax_removal_record* expected, uint32_t* lease) {
  struct ax_stock_purge* s = user;
  if (!s || !expected || !lease || s->initialized != 1)
    return AX_REMOVAL_E_ARGUMENT;
  if (s->poisoned || s->busy || s->active || s->epoch == UINT32_MAX)
    return AX_REMOVAL_E_RECOVERY;
  s->active = s->busy = 1;
  ++s->epoch;
  s->proof_sequence = s->presence = 0;
  s->unlink_attempted = s->unlink_inflight = s->unlink_completed = 0;
  s->unlink_status = s->cache_status = s->media_status = 0;
  int32_t status = inspect(s);
  if (!status && (!same(expected, &s->record, sizeof(*expected)) ||
                  !same(s->parent->transaction, expected->transaction, 16) ||
                  expected->cursor >= expected->total))
    status = AX_REMOVAL_E_STALE;
  if (!status) {
    s->entry = s->record;
    status = bind_manifest(s);
  }
  if (!status && !s->inventory.initialized)
    status = ax_stock_inventory_init(&s->inventory, s->parent);
  if (status)
    return fail(s, status);
  *lease = s->epoch;
  s->busy = 0;
  return 0;
}
static int32_t presence(struct ax_stock_purge* s, uint32_t member, uint32_t* missing) {
  struct ax_stock_inventory* v = &s->inventory;
  const struct ax_stock_inventory_member* m = s->members + member;
  v->child = (struct ax_stock_fs_borrow){0};
  v->reader = (struct ax_stock_file_reader){0};
  int32_t status = ax_stock_fs_borrow_begin(&v->child, s->parent);
  if (!status)
    status = ax_stock_file_reader_init(&v->reader, &v->child);
  if (!status)
    status = ax_stock_file_scan_exact(&v->reader, m->name, m->name_units);
  if (!status && v->reader.phase != AX_STOCK_FILE_PRESENT &&
      v->reader.phase != AX_STOCK_FILE_ABSENT)
    status = AX_REMOVAL_E_RECOVERY;
  if (status)
    return status; /* Keep any exact unknown open/close owner. */
  *missing = v->reader.phase == AX_STOCK_FILE_ABSENT;
  status = ax_stock_file_reader_end(&v->reader);
  return status ? status : ax_stock_fs_borrow_end(&v->child);
}
static int32_t prove(void* user, const struct ax_removal_purge_action* input,
                     struct ax_removal_purge_proof* output) {
  struct ax_stock_purge* s = user;
  if (!s || !input || !output || s->initialized != 1)
    return AX_REMOVAL_E_ARGUMENT;
  if (s->busy || s->poisoned || !s->active || s->proof_sequence == UINT32_MAX)
    return fail(s, AX_REMOVAL_E_RECOVERY);
  s->busy = 1;
  int32_t status = inspect(s);
  uint32_t pending = any(s->record.hash[AX_REMOVAL_PENDING_ACTION], 32);
  uint32_t initial_pending = any(s->entry.hash[AX_REMOVAL_PENDING_ACTION], 32);
  uint32_t generation = s->entry.generation + (!initial_pending && pending ? 1u : 0u);
  if (!status &&
      (!fixed_record(s) || s->record.cursor != s->entry.cursor || (initial_pending && !pending) ||
       s->record.generation != generation || generation < s->entry.generation ||
       !same(input->wire,
             s->engine.capsule + AX_REMOVAL_PURGE_CAPSULE_HEADER +
                 s->record.cursor * AX_REMOVAL_PURGE_BYTES,
             AX_REMOVAL_PURGE_BYTES)))
    status = AX_REMOVAL_E_STALE;
  if (!status) {
    s->action = *input;
    status = ax_removal_purge_digest(&s->action, s->action_digest);
  }
  if (!status && pending && !same(s->record.hash[AX_REMOVAL_PENDING_ACTION], s->action_digest, 32))
    status = AX_REMOVAL_E_CONFLICT;
  if (!status)
    status = bind_action(s, s->action.wire, &s->target);
  uint32_t missing = 0;
  if (!status)
    status = presence(s, s->target, &missing);
  if (!status && missing && !pending)
    status = AX_REMOVAL_E_RECOVERY;
  uint8_t digest[32];
  if (!status) {
    for (uint32_t i = 0; i < s->member_count; ++i)
      s->absent[i] = 0;
    for (uint32_t i = 0; i < s->record.cursor; ++i)
      s->absent[s->member_for_action[i]] = 1;
    s->absent[s->target] = (uint8_t)missing;
    status = inventory_verify(s, 2, digest);
  }
  if (!status && !same(digest, s->action.wire + (missing ? 160 : 128), 32))
    status = AX_REMOVAL_E_CONFLICT;
  /* Native reads must not leave a stale actual-capsule witness for unlink. */
  if (!status)
    status = ax_removal_purge_capsule_check(s->engine.capsule, s->engine.capsule_bytes, &s->record);
  if (!status)
    sha(s->engine.capsule, s->engine.capsule_bytes, s->capsule_digest);
  if (!status)
    status = quiet(s);
  if (status)
    return fail(s, status);
  struct ax_removal_purge_proof proof = {.lease = s->epoch,
                                         .sequence = ++s->proof_sequence,
                                         .presence = missing ? AX_REMOVAL_PURGE_REMOVED
                                                             : AX_REMOVAL_PURGE_PRESENT};
  copy(proof.action, s->action_digest, 32);
  copy(proof.inventory, digest, 32);
  copy(proof.chain, s->action.wire + 96, 32);
  copy(proof.capsule, s->capsule_digest, 32);
  s->presence = proof.presence;
  *output = proof;
  s->busy = 0;
  return 0;
}
static int32_t unlink_action(void* user, const struct ax_removal_purge_action* action) {
  struct ax_stock_purge* s = user;
  if (!s || s->unlink_attempted || s->unlink_inflight || s->unlink_completed)
    return s ? fail(s, AX_REMOVAL_E_RECOVERY) : AX_REMOVAL_E_ARGUMENT;
  /* Reprove after the durable intent, immediately before the native call. */
  struct ax_removal_purge_proof proof;
  int32_t status = prove(s, action, &proof);
  if (!status && (proof.presence != AX_REMOVAL_PURGE_PRESENT ||
                  !same(s->record.hash[AX_REMOVAL_PENDING_ACTION], s->action_digest, 32)))
    status = AX_REMOVAL_E_RECOVERY;
  if (status)
    return fail(s, status);
  s->busy = 1;
  uint32_t units = word(s->action.wire + 192) / 2u;
  for (uint32_t i = 0; i < units; ++i)
    s->unlink_name[i] =
        (uint16_t)s->action.wire[196 + 2u * i] | (uint16_t)s->action.wire[197 + 2u * i] << 8;
  s->unlink_name[units] = 0;
  s->operation = (struct ax_stock_fs_borrow){0};
  status = ax_stock_fs_borrow_begin(&s->operation, s->parent);
  struct ax_stock_fs_io io = {0};
  if (!status)
    status = ax_stock_fs_io_begin(&s->operation, &io);
  if (!status) {
    s->unlink_attempted = s->unlink_inflight = 1;
    s->unlink_status = ax_sp_unlink(s->unlink_name);
    status = ax_stock_fs_io_end(&io, s->unlink_status ? AX_REMOVAL_E_IO : 0);
    if (!status) {
      s->unlink_inflight = 0;
      s->unlink_completed = 1;
      status = ax_stock_fs_borrow_end(&s->operation);
    }
  }
  if (!status)
    status = quiet(s);
  if (status)
    return fail(s, status);
  s->busy = 0;
  return 0;
}
static int32_t sync_storage(void* user) {
  struct ax_stock_purge* s = user;
  int32_t status = quiet(s);
  if (status)
    return status;
  s->busy = 1;
  s->operation = (struct ax_stock_fs_borrow){0};
  status = ax_stock_fs_borrow_begin(&s->operation, s->parent);
  for (uint32_t media = 0; media < 2 && !status; ++media) {
    struct ax_stock_fs_io io = {0};
    status = ax_stock_fs_io_begin(&s->operation, &io);
    if (!status) {
      int32_t native = media ? ax_sj_media_flush() : ax_sj_cache_flush();
      if (media)
        s->media_status = native;
      else
        s->cache_status = native;
      status = ax_stock_fs_io_end(&io, native ? AX_REMOVAL_E_IO : 0);
    }
  }
  if (!status)
    status = ax_stock_fs_borrow_end(&s->operation);
  if (!status)
    status = quiet(s);
  if (status)
    return fail(s, status);
  s->busy = 0;
  return 0;
}
static int32_t leave(void* user) {
  struct ax_stock_purge* s = user;
  int32_t status = inspect(s);
  uint32_t generations = any(s->entry.hash[AX_REMOVAL_PENDING_ACTION], 32) ? 1u : 2u;
  if (!status && (!fixed_record(s) || s->record.phase != AX_REMOVAL_FINAL_PURGING ||
                  s->record.cursor != s->entry.cursor + 1u ||
                  s->record.generation != s->entry.generation + generations ||
                  s->record.generation < s->entry.generation ||
                  any(s->record.hash[AX_REMOVAL_PENDING_ACTION], 32) || s->unlink_inflight))
    status = AX_REMOVAL_E_RECOVERY;
  if (status)
    return fail(s, status);
  s->active = 0; /* Only the logical action ends. Original FS/fence owners stay. */
  return 0;
}
static uint32_t metadata_overlap(const struct ax_stock_inventory_member* m, uint32_t count,
                                 const void* p, uint32_t bytes) {
  if (overlap(m, count * sizeof(*m), p, bytes))
    return 1;
  for (uint32_t i = 0; i < count; ++i)
    if (overlap(m[i].name, m[i].name_units * 2u, p, bytes) ||
        overlap(m[i].slots, m[i].slot_count * sizeof(*m[i].slots), p, bytes) ||
        overlap(m[i].links, m[i].link_count * sizeof(*m[i].links), p, bytes))
      return 1;
  return 0;
}
static uint32_t tree_metadata_overlap(const struct ax_stock_tree_member* tree, uint32_t count,
                                      const void* p, uint32_t bytes) {
  if (overlap(tree, count * sizeof *tree, p, bytes))
    return 1;
  for (uint32_t i = 0; i < count; ++i)
    if (metadata_overlap(&tree[i].member, 1, p, bytes))
      return 1;
  return 0;
}
int32_t ax_stock_purge_init(struct ax_stock_purge* s, struct ax_stock_journal* parent,
                            struct ax_stock_producer_fence* producer,
                            struct ax_stock_worker_continuity* worker,
                            const struct ax_stock_inventory_member* members, uint32_t count,
                            uint8_t* absent, uint32_t absent_bytes, const uint8_t* capsule,
                            uint32_t capsule_bytes) {
  if (!s || !parent || !producer || !worker || !members || !count ||
      count > AX_ARCHIVE_V2_MAX_FILES - 2u || !absent || absent_bytes < count ||
      absent_bytes > AX_ARCHIVE_V2_MAX_FILES || !capsule ||
      capsule_bytes < AX_REMOVAL_PURGE_CAPSULE_HEADER ||
      capsule_bytes >
          AX_REMOVAL_PURGE_CAPSULE_HEADER + AX_REMOVAL_MAX_PURGES * AX_REMOVAL_PURGE_BYTES)
    return AX_REMOVAL_E_ARGUMENT;
  for (uint32_t i = 0; i < count; ++i)
    if (!members[i].name || !members[i].name_units || members[i].name_units > 255 ||
        !members[i].slots || !members[i].slot_count || members[i].slot_count > 21 ||
        members[i].link_count > AX_STOCK_CHAIN_LIMIT - 2u ||
        (!members[i].links && members[i].link_count))
      return AX_REMOVAL_E_ARGUMENT;
  const void* mutable[] = {s, parent, producer, worker, absent};
  const uint32_t sizes[] = {sizeof(*s), sizeof(*parent), sizeof(*producer), sizeof(*worker),
                            absent_bytes};
  for (uint32_t i = 0; i < 5; ++i) {
    if (overlap(mutable[i], sizes[i], capsule, capsule_bytes) ||
        metadata_overlap(members, count, mutable[i], sizes[i]))
      return AX_REMOVAL_E_ARGUMENT;
    for (uint32_t j = 0; j < i; ++j)
      if (overlap(mutable[i], sizes[i], mutable[j], sizes[j]))
        return AX_REMOVAL_E_ARGUMENT;
  }
  if (any(s, sizeof(*s)))
    return AX_REMOVAL_E_RECOVERY;
  s->parent = parent;
  s->producer = producer;
  s->worker = worker;
  s->members = members;
  s->member_count = count;
  s->absent = absent;
  s->absent_bytes = absent_bytes;
  s->engine = (struct ax_removal_purge){.journal = &parent->journal,
                                        .backend = {.user = s,
                                                    .enter = enter,
                                                    .prove = prove,
                                                    .unlink = unlink_action,
                                                    .sync = sync_storage,
                                                    .quiet = quiet,
                                                    .leave = leave},
                                        .capsule = capsule,
                                        .capsule_bytes = capsule_bytes};
  s->initialized = 1;
  return 0;
}

int32_t ax_stock_purge_init_tree(struct ax_stock_purge* s, struct ax_stock_journal* parent,
                                 struct ax_stock_producer_fence* producer,
                                 struct ax_stock_worker_continuity* worker,
                                 const struct ax_stock_inventory_member* members, uint32_t count,
                                 uint8_t* absent, uint32_t absent_bytes, const uint8_t* capsule,
                                 uint32_t capsule_bytes, const struct ax_stock_tree_member* tree,
                                 uint32_t tree_count) {
  if (!s || !parent || !producer || !worker || !members || !absent || !capsule || !tree ||
      !tree_count || !count || count > 256 || tree_count > 256 - count)
    return AX_REMOVAL_E_ARGUMENT;
  /* Check lengths before arithmetic. Pure metadata proof does not acquire any
   * native owner, and all root purge actions remain outside this retained tree. */
  for (uint32_t i = 0; i < tree_count; ++i) {
    const struct ax_stock_inventory_member* m = &tree[i].member;
    if (!m->name || !m->name_units || m->name_units > 255 || !m->slots || !m->slot_count ||
        m->slot_count > 21 || (!m->links && m->link_count) ||
        m->link_count > AX_STOCK_CHAIN_LIMIT - 2u)
      return AX_REMOVAL_E_ARGUMENT;
  }
  const void* owners[] = {s, parent, producer, worker, absent, capsule};
  const uint32_t sizes[] = {sizeof *s,      sizeof *parent, sizeof *producer,
                            sizeof *worker, absent_bytes,   capsule_bytes};
  for (uint32_t i = 0; i < 6; ++i)
    if (tree_metadata_overlap(tree, tree_count, owners[i], sizes[i]))
      return AX_REMOVAL_E_ARGUMENT;
  int32_t status = ax_stock_purge_init(s, parent, producer, worker, members, count, absent,
                                       absent_bytes, capsule, capsule_bytes);
  if (!status) {
    s->tree = tree;
    s->tree_count = tree_count;
  }
  return status;
}

static uint32_t owner_overlap(const struct ax_stock_purge* s, const void* p, uint32_t bytes) {
  return overlap(s, sizeof(*s), p, bytes) || overlap(s->parent, sizeof(*s->parent), p, bytes) ||
         overlap(s->producer, sizeof(*s->producer), p, bytes) ||
         overlap(s->worker, sizeof(*s->worker), p, bytes) ||
         overlap(s->absent, s->absent_bytes, p, bytes);
}
static uint32_t protected_overlap(const struct ax_stock_purge* s, const void* p, uint32_t bytes) {
  return owner_overlap(s, p, bytes) ||
         overlap(s->engine.capsule, s->engine.capsule_bytes, p, bytes) ||
         metadata_overlap(s->members, s->member_count, p, bytes) ||
         tree_metadata_overlap(s->tree, s->tree_count, p, bytes);
}
static uint32_t binding_lengths(const struct ax_stock_purge* s) {
  if (!s->parent || !s->producer || !s->worker || !s->members || !s->member_count ||
      s->member_count > AX_ARCHIVE_V2_MAX_FILES - 2u || !s->absent ||
      s->absent_bytes < s->member_count || s->absent_bytes > AX_ARCHIVE_V2_MAX_FILES ||
      !s->engine.capsule || s->engine.capsule_bytes < AX_REMOVAL_PURGE_CAPSULE_HEADER ||
      s->engine.capsule_bytes >
          AX_REMOVAL_PURGE_CAPSULE_HEADER + AX_REMOVAL_MAX_PURGES * AX_REMOVAL_PURGE_BYTES)
    return 0;
  if (s->tree_count && (!s->tree || s->member_count > 256 || s->tree_count > 256 - s->member_count))
    return 0;
  if ((!s->tree_count && s->tree) || (s->tree_count && !s->tree))
    return 0;
  for (uint32_t i = 0; i < s->tree_count; ++i) {
    const struct ax_stock_inventory_member* m = &s->tree[i].member;
    if (!m->name || !m->name_units || m->name_units > 255 || !m->slots || !m->slot_count ||
        m->slot_count > 21 || m->link_count > AX_STOCK_CHAIN_LIMIT - 2u ||
        (!m->links && m->link_count))
      return 0;
  }
  for (uint32_t i = 0; i < s->member_count; ++i) {
    const struct ax_stock_inventory_member* m = s->members + i;
    if (!m->name || !m->name_units || m->name_units > 255 || !m->slots || !m->slot_count ||
        m->slot_count > 21 || m->link_count > AX_STOCK_CHAIN_LIMIT - 2u ||
        (!m->links && m->link_count))
      return 0;
  }
  return 1;
}
int32_t ax_stock_purge_step(struct ax_stock_purge* s, const struct ax_removal_snapshot* expected,
                            const struct ax_removal_purge_action* action,
                            struct ax_removal_snapshot* output) {
  if (!s || !expected || !action || !output || s->initialized != 1)
    return AX_REMOVAL_E_ARGUMENT;
  if (s->busy || s->engine.busy)
    return AX_REMOVAL_E_BUSY;
  if (!binding_lengths(s))
    return AX_REMOVAL_E_ARGUMENT;
  /* Before any poison or native observation: output must never overwrite
   * retained physical ownership, immutable evidence or its input snapshot. */
  if (protected_overlap(s, output, sizeof(*output)) ||
      protected_overlap(s, expected, sizeof(*expected)) ||
      owner_overlap(s, action, sizeof(*action)) ||
      overlap(output, sizeof(*output), expected, sizeof(*expected)) ||
      overlap(output, sizeof(*output), action, sizeof(*action)))
    return AX_REMOVAL_E_ARGUMENT;
  const struct ax_removal_purge_backend* b = &s->engine.backend;
  if (s->engine.journal != &s->parent->journal || b->user != s || b->enter != enter ||
      b->prove != prove || b->unlink != unlink_action || b->sync != sync_storage ||
      b->quiet != quiet || b->leave != leave)
    return fail(s, AX_REMOVAL_E_RECOVERY);
  if (s->poisoned || s->active || s->engine.poisoned || s->engine.lease_owned ||
      s->terminal_started)
    return AX_REMOVAL_E_RECOVERY;
  return ax_removal_purge_step(&s->engine, expected, action, output);
}

int32_t ax_stock_purge_verify_checkpoint(struct ax_stock_purge* s,
                                         const struct ax_removal_snapshot* expected) {
  if (!s || !expected || s->initialized != 1 || !binding_lengths(s) ||
      protected_overlap(s, expected, sizeof(*expected)))
    return AX_REMOVAL_E_ARGUMENT;
  if (s->busy || s->engine.busy)
    return AX_REMOVAL_E_BUSY;
  if (s->poisoned || s->active || s->engine.poisoned || s->engine.lease_owned ||
      s->terminal_started || s->epoch == UINT32_MAX)
    return AX_REMOVAL_E_RECOVERY;
  s->active = s->busy = 1;
  ++s->epoch;
  s->proof_sequence = 0;
  int32_t status = inspect(s);
  if (!status && (!same(expected, &s->observed, sizeof(*expected)) ||
                  !same(s->parent->transaction, s->record.transaction, 16)))
    status = AX_REMOVAL_E_STALE;
  if (!status) {
    s->entry = s->record;
    status = bind_manifest(s);
  }
  if (!status && !s->inventory.initialized)
    status = ax_stock_inventory_init(&s->inventory, s->parent);
  if (!status && s->record.cursor < s->record.total) {
    /* Reuse the same complete pending-action proof as the native unlink gate,
     * without acquiring the generic mutation engine's logical lease. */
    struct ax_removal_purge_proof proof;
    const struct ax_removal_purge_action* action =
        (const struct ax_removal_purge_action*)(s->engine.capsule +
                                                AX_REMOVAL_PURGE_CAPSULE_HEADER +
                                                s->record.cursor * AX_REMOVAL_PURGE_BYTES);
    s->busy = 0;
    status = prove(s, action, &proof);
    s->busy = 1;
  } else if (!status) {
    uint8_t digest[32];
    /* bind_manifest derived exactly all completed actions, including original
     * chains of now absent resources; caller scratch never grants absence. */
    status = inventory_verify(s, 2, digest);
    if (!status && !same(digest, s->record.hash[AX_REMOVAL_TERMINAL_INVENTORY], 32))
      status = AX_REMOVAL_E_CONFLICT;
  }
  if (!status)
    status = inspect(s);
  if (!status && !same(expected, &s->observed, sizeof(*expected)))
    status = AX_REMOVAL_E_STALE;
  if (status)
    return fail(s, status);
  s->active = s->busy = 0;
  return 0;
}

static void hash_word(struct ax_sha256* hash, uint32_t value) {
  uint8_t bytes[4];
  for (uint32_t i = 0; i < 4; ++i)
    bytes[i] = (uint8_t)(value >> (8u * i));
  ax_sha256_update(hash, bytes, 4);
}
static uint32_t control_lengths(const struct ax_stock_inventory_member* controls) {
  if (!controls)
    return 0;
  for (uint32_t i = 0; i < 2; ++i) {
    const struct ax_stock_inventory_member* m = controls + i;
    if (!m->name || m->name_units != 9 || m->bytes != 512 || !m->slots || !m->slot_count ||
        m->slot_count > 2 || !m->links || !m->link_count ||
        m->link_count > AX_STOCK_CHAIN_LIMIT - 2u)
      return 0;
    static const char name[] = "AXUR0.DAT";
    for (uint32_t n = 0; n < 9; ++n)
      if (m->name[n] != (n == 4 ? (uint16_t)('0' + i) : (uint8_t)name[n]))
        return 0;
  }
  return 1;
}
static int32_t control_digest(struct ax_stock_purge* s, uint8_t digest[32]) {
  if (!control_lengths(s->terminal_controls))
    return AX_REMOVAL_E_ARGUMENT;
  uint8_t sealed_hash[32];
  sha(s->terminal_sealed, 512, sealed_hash);
  uint8_t* visited = s->inventory.chain.visited;
  for (uint32_t i = 0; i < AX_STOCK_CHAIN_LIMIT / 8u; ++i)
    visited[i] = 0;
  /* Controls cannot share a cluster with any captured resource/retained file,
   * nor with each other, even after some original resource became absent. */
  for (uint32_t i = 0; i < s->member_count; ++i)
    for (uint32_t j = 0; j < s->members[i].link_count; ++j) {
      uint32_t cluster = s->members[i].links[j].cluster;
      if (cluster < 2 || cluster >= AX_STOCK_CHAIN_LIMIT)
        return AX_REMOVAL_E_RANGE;
      visited[cluster / 8u] |= (uint8_t)(1u << (cluster & 7u));
    }
  for (uint32_t i = 0; i < s->tree_count; ++i)
    for (uint32_t j = 0; j < s->tree[i].member.link_count; ++j) {
      uint32_t cluster = s->tree[i].member.links[j].cluster;
      if (cluster < 2 || cluster >= AX_STOCK_CHAIN_LIMIT)
        return AX_REMOVAL_E_RANGE;
      visited[cluster / 8u] |= (uint8_t)(1u << (cluster & 7u));
    }
  struct ax_sha256 hash;
  ax_sha256_begin(&hash);
  ax_sha256_update(&hash, "AXCTRL01", 8);
  for (uint32_t i = 0; i < 2; ++i) {
    const struct ax_stock_inventory_member* m = s->terminal_controls + i;
    if (!same(sealed_hash, m->content_sha256, 32) || m->slots[0].role != AX_ARCHIVE_V2_SFN ||
        word(m->slots[0].raw + 28) != 512 ||
        ((uint32_t)m->slots[0].raw[26] | (uint32_t)m->slots[0].raw[27] << 8 |
         (uint32_t)m->slots[0].raw[20] << 16 | (uint32_t)m->slots[0].raw[21] << 24) !=
            m->links[0].cluster)
      return AX_REMOVAL_E_CONFLICT;
    hash_word(&hash, i);
    hash_word(&hash, m->slot_count);
    hash_word(&hash, m->link_count);
    for (uint32_t j = 0; j < m->slot_count; ++j) {
      const struct ax_archive_v2_slot* slot = m->slots + j;
      hash_word(&hash, slot->index);
      hash_word(&hash, slot->role);
      hash_word(&hash, slot->token_low);
      hash_word(&hash, slot->token_high);
      ax_sha256_update(&hash, slot->raw, 32);
      for (uint32_t member = 0; member < s->member_count; ++member)
        for (uint32_t k = 0; k < s->members[member].slot_count; ++k) {
          const struct ax_archive_v2_slot* other = s->members[member].slots + k;
          if (slot->index == other->index ||
              (slot->token_low == other->token_low && slot->token_high == other->token_high))
            return AX_REMOVAL_E_CONFLICT;
        }
      for (uint32_t t = 0; t < s->tree_count; ++t) {
        const struct ax_stock_inventory_member* tm = &s->tree[t].member;
        for (uint32_t k = 0; k < tm->slot_count + ((tm->slots[0].raw[11] & 0x10u) ? 2u : 0u); ++k) {
          const struct ax_archive_v2_slot* other =
              k < tm->slot_count ? tm->slots + k
                                 : (k == tm->slot_count ? &s->tree[t].dot : &s->tree[t].dotdot);
          if ((s->tree[t].parent_index == AX_STOCK_TREE_ROOT && k < tm->slot_count &&
               slot->index == other->index) ||
              (slot->token_low == other->token_low && slot->token_high == other->token_high))
            return AX_REMOVAL_E_CONFLICT;
        }
      }
      for (uint32_t previous = 0; previous < i; ++previous)
        for (uint32_t k = 0; k < s->terminal_controls[previous].slot_count; ++k) {
          const struct ax_archive_v2_slot* other = s->terminal_controls[previous].slots + k;
          if (slot->index == other->index ||
              (slot->token_low == other->token_low && slot->token_high == other->token_high))
            return AX_REMOVAL_E_CONFLICT;
        }
    }
    for (uint32_t j = 0; j < m->link_count; ++j) {
      const struct ax_stock_chain_link* link = m->links + j;
      if (link->cluster < 2 || link->cluster >= AX_STOCK_CHAIN_LIMIT ||
          link->next != (j + 1u < m->link_count ? m->links[j + 1u].cluster : AX_STOCK_CHAIN_EOF))
        return AX_REMOVAL_E_FORMAT;
      uint8_t bit = (uint8_t)(1u << (link->cluster & 7u));
      if (visited[link->cluster / 8u] & bit)
        return AX_REMOVAL_E_CONFLICT;
      visited[link->cluster / 8u] |= bit;
      hash_word(&hash, link->cluster);
      hash_word(&hash, link->next);
    }
    ax_sha256_update(&hash, m->content_sha256, 32);
  }
  ax_sha256_end(&hash, digest);
  return 0;
}
static int32_t control_observe(struct ax_stock_purge* s, uint32_t index, uint32_t* missing) {
  const struct ax_stock_inventory_member* m = s->terminal_controls + index;
  struct ax_stock_inventory* v = &s->inventory;
  v->child = (struct ax_stock_fs_borrow){0};
  v->reader = (struct ax_stock_file_reader){0};
  int32_t status = ax_stock_fs_borrow_begin(&v->child, s->parent);
  if (!status)
    status = ax_stock_file_reader_init(&v->reader, &v->child);
  if (!status)
    status = ax_stock_file_scan_exact(&v->reader, m->name, m->name_units);
  if (!status && v->reader.phase != AX_STOCK_FILE_PRESENT &&
      v->reader.phase != AX_STOCK_FILE_ABSENT)
    status = AX_REMOVAL_E_RECOVERY;
  if (status)
    return status;
  *missing = v->reader.phase == AX_STOCK_FILE_ABSENT;
  if (!*missing) {
    uint32_t count =
        v->reader.slot_count - (v->reader.boundary_kind == AX_ARCHIVE_V2_OUTER_BOUNDARY);
    if (v->reader.bytes != 512 || count != m->slot_count ||
        !same(v->reader.slots, m->slots, count * sizeof(*m->slots)))
      status = AX_REMOVAL_E_CONFLICT;
    if (!status)
      status = ax_stock_file_open_bound(&v->reader);
    if (!status)
      status = ax_stock_file_read_digest(&v->reader, &v->content);
    if (!status && (v->content.bytes != 512 || !same(v->content.sha256, m->content_sha256, 32)))
      status = AX_REMOVAL_E_CONFLICT;
  }
  if (!status)
    status = ax_stock_file_reader_end(&v->reader);
  if (!status)
    status = ax_stock_fs_borrow_end(&v->child);
  if (!status)
    status = ax_stock_chain_check(&v->chain, m->links, m->link_count, *missing);
  return status;
}
static int32_t terminal_proof(struct ax_stock_purge* s) {
  int32_t status = quiet(s);
  if (!status)
    status = ax_finalizer_admission_terminal(s->terminal_admission, s->terminal_sealed);
  uint8_t digest[32];
  if (!status)
    status = control_digest(s, digest);
  if (!status && !same(digest, s->terminal_control_digest, 32))
    status = AX_REMOVAL_E_CONFLICT;
  uint32_t controls = 0;
  for (uint32_t i = 0; i < 2 && !status; ++i) {
    uint32_t missing = 0;
    status = control_observe(s, i, &missing);
    if (!status && missing != ((s->controls_removed >> i) & 1u))
      status = AX_REMOVAL_E_RECOVERY;
    controls += !missing;
  }
  if (!status)
    status = inventory_verify(s, controls, digest);
  if (!status && !same(digest, s->record.hash[AX_REMOVAL_TERMINAL_INVENTORY], 32))
    status = AX_REMOVAL_E_CONFLICT;
  if (!status)
    status = ax_finalizer_admission_terminal(s->terminal_admission, s->terminal_sealed);
  if (!status)
    status = control_digest(s, digest);
  if (!status && !same(digest, s->terminal_control_digest, 32))
    status = AX_REMOVAL_E_CONFLICT;
  if (!status)
    status = quiet(s);
  return status ? fail(s, status) : 0;
}
static int32_t terminal_entry(struct ax_stock_purge* s,
                              const struct ax_finalizer_admission* admission) {
  if (!s || s->initialized != 1 || !binding_lengths(s))
    return AX_REMOVAL_E_ARGUMENT;
  if (s->busy || s->engine.busy)
    return AX_REMOVAL_E_BUSY;
  if (s->poisoned || s->active || s->engine.poisoned || s->engine.lease_owned ||
      s->terminal_started)
    return AX_REMOVAL_E_RECOVERY;
  int32_t status = ax_finalizer_admission_check(admission);
  if (status)
    return status;
  const void* owners[] = {s, s->parent, s->producer, s->worker, s->absent};
  const uint32_t sizes[] = {sizeof(*s), sizeof(*s->parent), sizeof(*s->producer),
                            sizeof(*s->worker), s->absent_bytes};
  for (uint32_t i = 0; i < 5; ++i)
    if (ax_finalizer_admission_overlap(admission, owners[i], sizes[i]))
      return AX_REMOVAL_E_ARGUMENT;
  return 0;
}
static int32_t terminal_bind(struct ax_stock_purge* s) {
  int32_t status = ax_finalizer_admission_terminal(s->terminal_admission, s->terminal_sealed);
  if (!status)
    status = ax_removal_decode(s->terminal_sealed, 512, &s->record);
  if (!status && !same(s->parent->transaction, s->record.transaction, 16))
    status = AX_REMOVAL_E_CONFLICT;
  if (!status) {
    struct ax_removal_record prospective = s->record;
    prospective.phase = AX_REMOVAL_FINAL_PURGING;
    status =
        ax_removal_purge_capsule_check(s->engine.capsule, s->engine.capsule_bytes, &prospective);
  }
  if (!status)
    status = bind_manifest(s);
  if (!status && !s->inventory.initialized)
    status = ax_stock_inventory_init(&s->inventory, s->parent);
  if (!status)
    status = control_digest(s, s->terminal_control_digest);
  return status ? fail(s, status) : 0;
}
int32_t ax_stock_purge_prepare_controls(struct ax_stock_purge* s,
                                        const struct ax_finalizer_admission* admission,
                                        const struct ax_stock_inventory_member controls[2]) {
  if (!control_lengths(controls))
    return AX_REMOVAL_E_ARGUMENT;
  int32_t status = terminal_entry(s, admission);
  if (status)
    return status;
  /* The validated outer admission header selects stage zero. This is not a
   * v2 journal field and does not authorize any unlink. */
  if (word(admission->package + AX_FINALIZER_ADMISSION_MODE_OFFSET) !=
      AX_FINALIZER_ADMISSION_CAPTURE_MODE)
    return AX_REMOVAL_E_RECOVERY;
  const void* owners[] = {s, s->parent, s->producer, s->worker, s->absent};
  const uint32_t sizes[] = {sizeof(*s), sizeof(*s->parent), sizeof(*s->producer),
                            sizeof(*s->worker), s->absent_bytes};
  for (uint32_t i = 0; i < 5; ++i)
    if (metadata_overlap(controls, 2, owners[i], sizes[i]))
      return AX_REMOVAL_E_ARGUMENT;
  s->terminal_started = s->active = s->busy = 1;
  s->terminal_admission = admission;
  s->terminal_controls = controls;
  status = quiet(s);
  if (!status)
    status = ax_removal_inspect(&s->parent->journal, &s->observed);
  if (!status && (s->observed.state != AX_REMOVAL_PAIR_TERMINAL_MIRROR ||
                  !same(s->observed.slot[0].wire, s->observed.slot[1].wire, 512)))
    status = AX_REMOVAL_E_RECOVERY;
  if (!status) {
    copy(s->terminal_sealed, s->observed.slot[0].wire, 512);
    status = terminal_bind(s);
  }
  if (!status)
    status = terminal_proof(s);
  if (status)
    return fail(s, status);
  s->busy = 0; /* Park with both controls intact and the outer owners retained. */
  return 0;
}
int32_t ax_stock_purge_resume_controls(struct ax_stock_purge* s,
                                       const struct ax_finalizer_admission* admission) {
  int32_t status = terminal_entry(s, admission);
  if (status)
    return status;
  const uint8_t* proof = 0;
  status = ax_finalizer_admission_control_proof(admission, &proof);
  if (status)
    return status;
  s->terminal_started = s->active = s->busy = 1;
  s->terminal_admission = admission;
  s->terminal_controls = s->resumed_controls;
  copy(s->terminal_sealed, proof + 64, 512);
  for (uint32_t i = 0; i < 2; ++i) {
    const uint8_t* c = proof + 576u + 224u * i;
    struct ax_stock_inventory_member* m = s->resumed_controls + i;
    m->name = (const uint16_t*)c;
    m->name_units = 9;
    m->bytes = word(c + 20);
    m->slot_count = word(c + 24);
    m->link_count = word(c + 28);
    m->slots = (const struct ax_archive_v2_slot*)(c + 32);
    m->links = (const struct ax_stock_chain_link*)(c + 128);
    copy(m->content_sha256, c + 136, 32);
  }
  status = quiet(s);
  if (!status)
    status = terminal_bind(s);
  if (!status)
    status = ax_removal_inspect(&s->parent->journal, &s->observed);
  if (!status && s->observed.state != AX_REMOVAL_PAIR_TERMINAL_MIRROR &&
      s->observed.state != AX_REMOVAL_PAIR_SINGLE && s->observed.state != AX_REMOVAL_PAIR_EMPTY)
    status = AX_REMOVAL_E_RECOVERY;
  for (uint32_t i = 0; i < 2 && !status; ++i) {
    const struct ax_removal_slot* slot = s->observed.slot + i;
    if (slot->state == AX_REMOVAL_SLOT_ABSENT)
      s->controls_removed |= 1u << i;
    else if (slot->state != AX_REMOVAL_SLOT_VALID || slot->bytes != 512 || slot->trailing ||
             !same(slot->wire, s->terminal_sealed, 512))
      status = AX_REMOVAL_E_CONFLICT;
  }
  if (status)
    return fail(s, status);
  /* bind_manifest leaves exactly all completed resource actions absent. */
  for (uint32_t index = 0; index < 2; ++index) {
    status = terminal_proof(s);
    if (status)
      return status;
    if (s->controls_removed & (1u << index))
      continue;
    s->operation = (struct ax_stock_fs_borrow){0};
    status = ax_stock_fs_borrow_begin(&s->operation, s->parent);
    struct ax_stock_fs_io io = {0};
    if (!status)
      status = ax_stock_fs_io_begin(&s->operation, &io);
    if (!status) {
      for (uint32_t i = 0; i < 9; ++i)
        s->unlink_name[i] = s->terminal_controls[index].name[i];
      s->unlink_name[9] = 0;
      s->control_attempted[index] = s->control_inflight[index] = 1;
      s->control_status[index] = ax_sp_unlink(s->unlink_name);
      status = ax_stock_fs_io_end(&io, s->control_status[index] ? AX_REMOVAL_E_IO : 0);
      if (!status)
        status = ax_stock_fs_borrow_end(&s->operation);
      if (!status)
        s->control_inflight[index] = 0;
    }
    if (!status)
      status = sync_storage(s);
    if (status)
      return fail(s, status);
    s->busy = 1;
    s->controls_removed |= 1u << index;
    status = terminal_proof(s);
    if (status)
      return status;
  }
  s->terminal_complete = 1;
  s->active = s->busy = 0;
  return 0;
}
