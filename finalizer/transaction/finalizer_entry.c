#include "ax_finalizer_entry.h"
#include "ax_stock_purge.h"
#include "ax_stock_tree.h"
#include "ax_stock_boot_quiet.h"
#include "stock_fs_borrow_internal.h"
#include "finalizer_recovery.h"
#if defined(ASPEX_FINALIZER_OUTPUT)
#include "ax_finalizer_output.h"
#endif
#ifndef AX_FINALIZER_MEMBER_CAPACITY
#define AX_FINALIZER_MEMBER_CAPACITY 256u
#endif
_Static_assert(AX_FINALIZER_MEMBER_CAPACITY >= 1 && AX_FINALIZER_MEMBER_CAPACITY <= 256,
               "Complete native manifest capacity must be within the protocol limit");
#define MEMBERS AX_FINALIZER_MEMBER_CAPACITY
#ifndef AX_FINALIZER_TREE_CAPACITY
#define AX_FINALIZER_TREE_CAPACITY 0u
#endif
_Static_assert(AX_FINALIZER_TREE_CAPACITY <= 256u,
               "Retained tree capacity must fit the immutable manifest budget");
#define TREES AX_FINALIZER_TREE_CAPACITY
struct ax_finalizer_state {
  struct ax_finalizer_admission admission;
  struct ax_stock_boot_quiet boot;
  struct ax_stock_producer_fence producer;
  struct ax_stock_worker_continuity worker;
  struct ax_stock_journal journal;
  struct ax_stock_purge purge;
  struct ax_removal_snapshot pair, next;
  struct ax_removal_record ready, record;
  struct ax_stock_inventory_member members[MEMBERS], controls[2];
  struct ax_stock_tree_member tree[TREES ? TREES : 1u];
  struct ax_archive_v2_slot control_slots[2][2];
  struct ax_stock_chain_link control_links[2][1];
  uint8_t absent[MEMBERS], inventory[32];
  uint32_t count, tree_count;
};
struct ax_finalizer_state ax_finalizer_state;
uint32_t ax_finalizer_resident_end;
struct ax_finalizer_terminal_report ax_finalizer_terminal_report;
uint8_t ax_finalizer_control_proof[1024];
static const uint16_t control_names[2][10] = {{'A', 'X', 'U', 'R', '0', '.', 'D', 'A', 'T', 0},
                                              {'A', 'X', 'U', 'R', '1', '.', 'D', 'A', 'T', 0}};
static uint32_t word(const uint8_t* p) {
  return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}
static int same(const void* a, const void* b, uint32_t n) {
  const uint8_t *x = a, *y = b;
  while (n--)
    if (*x++ != *y++)
      return 0;
  return 1;
}
static void copy(void* a, const void* b, uint32_t n) {
  uint8_t* x = a;
  const uint8_t* y = b;
  while (n--)
    *x++ = *y++;
}
static void hash(const uint8_t* p, uint32_t n, uint8_t out[32]) {
  struct ax_sha256 h;
  ax_sha256_begin(&h);
  ax_sha256_update(&h, p, n);
  ax_sha256_end(&h, out);
}
static int32_t quiet(struct ax_finalizer_state* s) {
  int32_t status = ax_finalizer_admission_check(&s->admission);
  if (!status)
    status = ax_stock_continuity_check(&s->worker);
  if (!status)
    status = ax_stock_producer_check(&s->producer);
  if (!status && (!s->journal.lease_owned || !ax_stock_journal_quiescent(&s->journal)))
    status = AX_REMOVAL_E_RECOVERY;
  return status;
}
#if defined(ASPEX_FINALIZER_OUTPUT)
void ax_finalizer_export(const struct ax_finalizer_terminal_report* report) {
  struct ax_finalizer_state* s = &ax_finalizer_state;
  const uint8_t* proof = ax_finalizer_control_proof;
  if (report != &ax_finalizer_terminal_report || report->status || quiet(s))
    return;
  if (report->stage == 9 && ax_finalizer_admission_control_proof(&s->admission, &proof))
    return;
  ax_finalizer_output_native(&s->admission, &s->producer, report, proof);
}
#endif
/* Variable fields must follow their table exactly: no aliases, hidden bytes,
 * unaligned views or overlapping names/slots/chains enter the resident state. */
static int32_t plan_member(struct ax_stock_inventory_member* m, const uint8_t* p, uint32_t n,
                           const uint8_t* d, uint32_t* cursor) {
  uint32_t end = *cursor;
  m->name_units = word(d + 4);
  m->bytes = word(d + 8);
  m->slot_count = word(d + 16);
  m->link_count = word(d + 24);
  if (end > n || word(d) != end || !m->name_units || m->name_units > 255u ||
      m->name_units * 2u > n - end || word(d + 28))
    return AX_REMOVAL_E_FORMAT;
  m->name = (const uint16_t*)(p + end);
  end += m->name_units * 2u;
  uint32_t padding = (0u - end) & 3u;
  if (padding > n - end)
    return AX_REMOVAL_E_RANGE;
  for (uint32_t j = 0; j < padding; ++j)
    if (p[end + j])
      return AX_REMOVAL_E_FORMAT;
  end += padding;
  if (word(d + 12) != end || !m->slot_count || m->slot_count > 21u ||
      m->slot_count > (n - end) / 48u)
    return AX_REMOVAL_E_RANGE;
  m->slots = (const struct ax_archive_v2_slot*)(p + end);
  end += m->slot_count * 48u;
  if (word(d + 20) != end || m->link_count > (n - end) / 8u)
    return AX_REMOVAL_E_RANGE;
  m->links = (const struct ax_stock_chain_link*)(p + end);
  end += m->link_count * 8u;
  copy(m->content_sha256, d + 32, 32);
  *cursor = end;
  return 0;
}
/* Complete immutable post-Catalog manifest. Version 2 adds only retained
 * original directories/children. Root resource/action indexes stay unchanged. */
static int32_t plan(struct ax_finalizer_state* s, const uint8_t* p, uint32_t n) {
  if (n < 64u || word(p + 12) != n || !word(p + 16) || word(p + 16) > MEMBERS ||
      word(p + 20) != 64u || word(p + 24) != 1u)
    return AX_REMOVAL_E_FORMAT;
  uint32_t version = word(p + 8);
  if ((version == 1u && (!same(p, "AXFPLN01", 8) || word(p + 28))) ||
      (version == 2u && !same(p, "AXFPLN02", 8)) || (version != 1u && version != 2u))
    return AX_REMOVAL_E_FORMAT;
  s->count = word(p + 16);
  s->tree_count = 0;
  uint32_t limit = version == 2u ? word(p + 28) : n;
  uint32_t end = 64u + s->count * 64u;
  if (limit > n || end > limit)
    return AX_REMOVAL_E_RANGE;
  for (uint32_t i = 0; i < s->count; ++i) {
    struct ax_stock_inventory_member* m = s->members + i;
    int32_t status = plan_member(m, p, limit, p + 64u + 64u * i, &end);
    if (status)
      return status;
    static const char installed[] = "aspex.hpapp";
    if (m->name_units == sizeof installed - 1) {
      uint32_t match = 1;
      for (uint32_t j = 0; j < m->name_units; ++j) {
        uint16_t ch = m->name[j];
        if (ch >= 'A' && ch <= 'Z')
          ch += 'a' - 'A';
        match &= ch == (uint8_t)installed[j];
      }
      if (match)
        return AX_REMOVAL_E_RECOVERY;
    }
  }
  if (end != limit)
    return AX_REMOVAL_E_FORMAT;
  if (version == 2u) {
    if (n - end < 16u)
      return AX_REMOVAL_E_RANGE;
    const uint8_t* tail = p + end;
    uint32_t count = word(tail);
    if (!count || count > TREES || count > 256u - s->count || word(tail + 4) != 176u ||
        word(tail + 8) || word(tail + 12))
      return AX_REMOVAL_E_FORMAT;
    end += 16u;
    if (count > (n - end) / 176u)
      return AX_REMOVAL_E_RANGE;
    const uint8_t* table = p + end;
    end += count * 176u;
    for (uint32_t i = 0; i < count; ++i) {
      const uint8_t* d = table + i * 176u;
      struct ax_stock_tree_member* t = s->tree + i;
      int32_t status = plan_member(&t->member, p, n, d, &end);
      if (status)
        return status;
      t->parent_index = word(d + 64);
      uint32_t kind = word(d + 68);
      uint32_t directory = (t->member.slots[0].raw[11] & 0x10u) != 0;
      if (kind != (directory ? 2u : 1u) || word(d + 72) || word(d + 76) ||
          (t->parent_index == AX_STOCK_TREE_ROOT && !directory) ||
          (t->parent_index != AX_STOCK_TREE_ROOT &&
           (t->parent_index >= i || !(s->tree[t->parent_index].member.slots[0].raw[11] & 0x10u))))
        return AX_REMOVAL_E_FORMAT;
      uint32_t depth = directory, parent = t->parent_index;
      while (parent != AX_STOCK_TREE_ROOT) {
        if (++depth > 4u)
          return AX_REMOVAL_E_RANGE;
        parent = s->tree[parent].parent_index;
      }
      copy(&t->dot, d + 80, 48);
      copy(&t->dotdot, d + 128, 48);
      if (directory) {
        if (t->dot.role != AX_ARCHIVE_V2_SFN || t->dotdot.role != AX_ARCHIVE_V2_SFN)
          return AX_REMOVAL_E_FORMAT;
      } else {
        for (uint32_t j = 80u; j < 176u; ++j)
          if (d[j])
            return AX_REMOVAL_E_FORMAT;
      }
    }
    if (end != n)
      return AX_REMOVAL_E_FORMAT;
    s->tree_count = count;
  }
  struct ax_stock_tree_workspace* work =
      (struct ax_stock_tree_workspace*)(void*)s->purge.inventory.chain.visited;
  _Static_assert(sizeof *work == sizeof s->purge.inventory.chain.visited,
                 "Plan validation reuses the existing chain bitmap");
  int32_t status = s->tree_count
                       ? ax_stock_inventory_tree_digest(s->members, s->count, s->absent, s->tree,
                                                        s->tree_count, work, s->inventory)
                       : ax_stock_inventory_digest(s->members, s->count, s->absent, s->inventory);
  /* The tree digest borrows only this bitmap before purge initialization.
   * Retire the scratch on success and failure; other purge state stays intact. */
  if (s->tree_count)
    for (uint32_t i = 0; i < sizeof work->visited; ++i)
      work->visited[i] = 0;
  return status ? status : same(s->inventory, p + 32, 32) ? 0 : AX_REMOVAL_E_CONFLICT;
}
static int32_t verify_inventory(struct ax_finalizer_state* s, uint32_t controls) {
  return s->tree_count
             ? ax_stock_inventory_verify_tree_controls(
                   &s->purge.inventory, s->members, s->count, s->absent, s->tree, s->tree_count,
                   &s->producer, &s->worker, controls, s->inventory)
             : ax_stock_inventory_verify_controls(&s->purge.inventory, s->members, s->count,
                                                  s->absent, controls, s->inventory);
}
static int32_t publish(struct ax_finalizer_state* s, uint32_t phase) {
  int32_t status = quiet(s);
  if (!status)
    status = ax_removal_decode(s->pair.slot[s->pair.selected].wire, 512, &s->record);
  if (status)
    return status;
  struct ax_removal_record* r = &s->record;
  ++r->generation;
  ax_removal_digest(s->pair.slot[s->pair.selected].wire, r->hash[AX_REMOVAL_PREVIOUS_RECORD]);
  r->phase = phase;
  if (phase == AX_REMOVAL_CAPTURED) {
    r->capture_sequence = s->ready.capture_sequence;
    r->total = s->ready.total;
    for (uint32_t i = 0; i < 3; ++i)
      copy(r->hash[i], s->ready.hash[i], 32);
  } else if (phase == AX_REMOVAL_BACKUP_VERIFIED)
    copy(r->hash[3], s->ready.hash[3], 32);
  else if (phase == AX_REMOVAL_AUTHORIZED)
    copy(r->hash[9], s->ready.hash[9], 32);
  else if (phase == AX_REMOVAL_DATA_VERIFIED)
    copy(r->hash[10], s->ready.hash[10], 32);
  else if (phase == AX_REMOVAL_FINAL_PURGE_READY)
    copy(r->hash[7], s->ready.hash[7], 32);
  status = ax_removal_publish(&s->journal.journal, &s->pair, r, 0, &s->next);
  if (!status)
    s->pair = s->next;
  return status ? status : quiet(s);
}
static int32_t capture_control(struct ax_finalizer_state* s, uint32_t index) {
  struct ax_stock_inventory* v = &s->purge.inventory;
  struct ax_stock_inventory_member* m = s->controls + index;
  if (v->poisoned || v->child.active || v->child.poisoned)
    return AX_REMOVAL_E_RECOVERY;
  v->child = (struct ax_stock_fs_borrow){0};
  v->reader = (struct ax_stock_file_reader){0};
  int32_t status = ax_stock_fs_borrow_begin(&v->child, &s->journal);
  if (!status)
    status = ax_stock_file_reader_init(&v->reader, &v->child);
  if (!status)
    status = ax_stock_file_scan_exact(&v->reader, control_names[index], 9);
  if (!status &&
      (v->reader.phase != AX_STOCK_FILE_PRESENT || v->reader.bytes != 512 ||
       v->reader.slot_count > 2u + (v->reader.boundary_kind == AX_ARCHIVE_V2_OUTER_BOUNDARY)))
    status = AX_REMOVAL_E_CONFLICT;
  if (!status)
    status = ax_stock_file_open_bound(&v->reader);
  if (!status)
    status = ax_stock_file_read_digest(&v->reader, &v->content);
  if (!status)
    status = ax_stock_file_reader_end(&v->reader);
  if (!status)
    status = ax_stock_fs_borrow_end(&v->child);
  if (status)
    return status;
  m->name = control_names[index];
  m->name_units = 9;
  m->bytes = v->content.bytes;
  m->slots = s->control_slots[index];
  m->slot_count = v->reader.slot_count - (v->reader.boundary_kind == AX_ARCHIVE_V2_OUTER_BOUNDARY);
  copy(s->control_slots[index], v->reader.slots, m->slot_count * sizeof(*m->slots));
  copy(m->content_sha256, v->content.sha256, 32);
  uint8_t sealed_digest[32];
  ax_removal_digest(s->pair.slot[0].wire, sealed_digest);
  if (!same(m->content_sha256, sealed_digest, 32))
    return AX_REMOVAL_E_CONFLICT;
  m->links = s->control_links[index];
  status =
      ax_stock_chain_collect(&v->chain, v->reader.first_cluster, 512, s->control_links[index], 1);
  if (!status)
    m->link_count = v->chain.count;
  return status;
}
static void put(uint8_t* p, uint32_t value) {
  for (uint32_t i = 0; i < 4; ++i)
    p[i] = (uint8_t)(value >> (8u * i));
}
static void serialize_controls(const struct ax_finalizer_state* s) {
  uint8_t* p = ax_finalizer_control_proof;
  copy(p, "AXFCTL01", 8);
  put(p + 8, 1);
  put(p + 12, 1024);
  copy(p + 16, s->ready.transaction, 16);
  hash(s->purge.terminal_sealed, 512, p + 32);
  copy(p + 64, s->purge.terminal_sealed, 512);
  for (uint32_t i = 0; i < 2; ++i) {
    const struct ax_stock_inventory_member* m = s->controls + i;
    uint8_t* c = p + 576u + 224u * i;
    copy(c, m->name, 18);
    put(c + 20, 512);
    put(c + 24, m->slot_count);
    put(c + 28, m->link_count);
    copy(c + 32, m->slots, m->slot_count * 48u);
    copy(c + 128, m->links, 8);
    copy(c + 136, m->content_sha256, 32);
  }
}
int32_t ax_finalizer_entry(const struct ax_finalizer_admission* input) {
  struct ax_finalizer_state* s = &ax_finalizer_state;
  struct ax_finalizer_terminal_report* report = &ax_finalizer_terminal_report;
  if (report->stage)
    return AX_REMOVAL_E_RECOVERY;
  copy(report->magic, "AXFTERM2", 8);
  report->version = 2;
  report->bytes = sizeof *report;
  report->stage = 1;
  int32_t status = ax_finalizer_admission_check(input);
  if (status)
    return status;
  /* The caller's descriptor is on the immutable loader's old stack. The
   * package and loaded code cannot overlap any mutable resident state. */
  if (ax_finalizer_admission_overlap(input, s, sizeof *s) ||
      ax_finalizer_admission_overlap(input, report, sizeof *report))
    return AX_REMOVAL_E_ARGUMENT;
  if (input->package != input->live_image + input->live_bytes ||
      input->package_bytes > AX_FINALIZER_ADMISSION_MAX_PACKAGE)
    return AX_REMOVAL_E_ARGUMENT;
  ax_finalizer_resident_end =
      (uint32_t)(uintptr_t)input->package + ((input->stored_package_bytes + 7u) & ~7u);
  s->admission = *input;
  status = ax_removal_decode(input->package + 128, 512, &s->ready);
  const uint8_t *plan_bytes = 0, *capsule = 0;
  uint32_t plan_size = 0, capsule_size = 0;
  if (!status)
    status = ax_finalizer_admission_segment(input, AX_REMOVAL_PLAN, &plan_bytes, &plan_size);
  if (!status)
    status = plan(s, plan_bytes, plan_size);
  if (!status)
    status =
        ax_finalizer_admission_segment(input, AX_REMOVAL_EXPECTED_CAPSULE, &capsule, &capsule_size);
  if (!status)
    status = ax_removal_purge_capsule_check(capsule, capsule_size, &s->ready);
  if (status)
    return status;
  status = ax_finalizer_admission_digest(input, report->admission_sha256);
  if (status)
    return status;
  copy(report->code_sha256, s->ready.hash[5], 32);
  copy(report->plan_sha256, s->ready.hash[0], 32);
  copy(report->capsule_sha256, s->ready.hash[7], 32);
  report->member_count = s->count;
  report->stage = 2;
  status = ax_stock_boot_quiet_begin(&s->boot);
  if (!status)
    status = ax_stock_producer_acquire_power_live(&s->producer, &s->worker);
  if (!status)
    status = ax_stock_continuity_acquire_power_live(&s->worker);
  if (!status)
    status = ax_stock_producer_check(&s->producer);
  if (!status)
    status = ax_stock_journal_acquire(&s->journal, s->ready.transaction);
  if (status)
    return status;
  status = s->tree_count
               ? ax_stock_purge_init_tree(&s->purge, &s->journal, &s->producer, &s->worker,
                                          s->members, s->count, s->absent, sizeof s->absent,
                                          capsule, capsule_size, s->tree, s->tree_count)
               : ax_stock_purge_init(&s->purge, &s->journal, &s->producer, &s->worker, s->members,
                                     s->count, s->absent, sizeof s->absent, capsule, capsule_size);
  if (status)
    return status;
  if (word(input->package + AX_FINALIZER_ADMISSION_MODE_OFFSET) ==
      AX_FINALIZER_ADMISSION_CONTINUE_MODE) {
    report->stage = 8;
    status = ax_stock_purge_resume_controls(&s->purge, &s->admission);
    if (!status)
      status = quiet(s);
    if (status)
      return status;
    goto completed;
  }
  report->stage = 3;
  status = quiet(s);
  if (!status)
    status = ax_removal_inspect(&s->journal.journal, &s->pair);
  if (status)
    return status;
  struct ax_removal_record seed = {0};
  seed.generation = seed.phase = seed.operation = 1;
  seed.boot_sequence = s->ready.boot_sequence;
  copy(seed.transaction, s->ready.transaction, 16);
  static const uint8_t initial[] = {4, 5, 6, 8};
  for (uint32_t i = 0; i < sizeof initial; ++i)
    copy(seed.hash[initial[i]], s->ready.hash[initial[i]], 32);
  if (s->pair.state == AX_REMOVAL_PAIR_EMPTY)
    status = ax_removal_start(&s->journal.journal, &seed, &s->pair);
  else if (s->pair.state == AX_REMOVAL_PAIR_SINGLE) {
    uint8_t initial_wire[512];
    status = ax_removal_encode(&seed, initial_wire);
    if (!status && (s->pair.selected != 0 || s->pair.slot[1].state != AX_REMOVAL_SLOT_ABSENT ||
                    !same(s->pair.slot[0].wire, initial_wire, 512)))
      status = AX_REMOVAL_E_RECOVERY;
    if (!status)
      status = ax_stock_inventory_init(&s->purge.inventory, &s->journal);
    if (!status)
      status = verify_inventory(s, 1);
    if (!status && !same(s->inventory, plan_bytes + 32, 32))
      status = AX_REMOVAL_E_CONFLICT;
    if (!status)
      status = quiet(s);
    if (!status)
      status = ax_removal_finish_initial(&s->journal.journal, &s->pair, &seed, &s->next);
    if (!status)
      s->pair = s->next;
  }
  if (!status)
    status = ax_finalizer_recovery_record(&s->ready, &s->pair, &s->record);
  if (status)
    return status;
  if (s->record.phase < AX_REMOVAL_FINAL_PURGE_READY) {
    /* No resource action is legal in this prefix. Reprove every original
     * manifest member before completing only its still-unpublished phases. */
    if (!s->purge.inventory.initialized)
      status = ax_stock_inventory_init(&s->purge.inventory, &s->journal);
    if (!status)
      status = verify_inventory(s, 2);
    if (!status && !same(s->inventory, plan_bytes + 32, 32))
      status = AX_REMOVAL_E_CONFLICT;
    if (status)
      return status;
    report->stage = 4;
    static const uint8_t phases[] = {2, 3, 4, 6, 7};
    for (uint32_t i = 0; i < sizeof phases; ++i) {
      if (phases[i] <= s->record.phase)
        continue;
      status = publish(s, phases[i]);
      if (status)
        return status;
    }
    status = ax_finalizer_recovery_record(&s->ready, &s->pair, &s->record);
    if (status)
      return status;
  }
  if (s->record.phase < AX_REMOVAL_TERMINAL_SEALED) {
    report->stage = 5;
    status = ax_stock_purge_verify_checkpoint(&s->purge, &s->pair);
    if (status)
      return status;
    while (s->record.cursor < s->record.total) {
      uint32_t cursor = s->record.cursor;
      status = quiet(s);
      if (!status)
        status = ax_stock_purge_step(
            &s->purge, &s->pair,
            (const struct ax_removal_purge_action*)(capsule + 256u + cursor * 320u), &s->next);
      if (status)
        return status;
      s->pair = s->next;
      status = ax_finalizer_recovery_record(&s->ready, &s->pair, &s->record);
      if (status || s->record.cursor != cursor + 1u)
        return status ? status : AX_REMOVAL_E_STALE;
    }
    report->stage = 6;
    status = ax_stock_purge_verify_checkpoint(&s->purge, &s->pair);
    if (!status)
      status = publish(s, AX_REMOVAL_TERMINAL_SEALED);
    if (status)
      return status;
  }
  /* A cold return to an already sealed pair preserves the same generation.
   * Mirroring alone may still be incomplete, and is exact-byte idempotent. */
  if (s->pair.state != AX_REMOVAL_PAIR_TERMINAL_MIRROR) {
    status = quiet(s);
    if (!status)
      status = ax_removal_mirror_terminal(&s->journal.journal, &s->pair, &s->next);
    if (status)
      return status;
    s->pair = s->next;
  }
  if (!s->purge.inventory.initialized) {
    status = ax_stock_inventory_init(&s->purge.inventory, &s->journal);
    if (status)
      return status;
  }
  report->stage = 7;
  for (uint32_t i = 0; i < 2; ++i) {
    status = quiet(s);
    if (!status)
      status = capture_control(s, i);
    if (status)
      return status;
  }
  status = ax_stock_purge_prepare_controls(&s->purge, &s->admission, s->controls);
  if (!status)
    status = quiet(s);
  if (status)
    return status;
  serialize_controls(s);
  goto reported;
completed:
  if (!s->purge.terminal_complete || s->purge.controls_removed != 3)
    return AX_REMOVAL_E_RECOVERY;
  report->removed_controls = report->absent_controls = 2;
  report->freed_control_clusters =
      s->purge.terminal_controls[0].link_count + s->purge.terminal_controls[1].link_count;
reported:
  copy(report->sealed_record, s->purge.terminal_sealed, 512);
  copy(report->inventory_sha256, s->ready.hash[10], 32);
  copy(report->control_manifest_sha256, s->purge.terminal_control_digest, 32);
  report->fs_owned = s->journal.lease_owned;
  report->producer_owned = s->producer.ready && !s->producer.released;
  report->worker_owned = !!s->worker.owned;
  report->poisoned =
      s->journal.poisoned | s->producer.poisoned | s->worker.poisoned | s->purge.poisoned;
  report->unknown_owners = s->journal.unknown_open_owner | s->purge.unlink_inflight |
                           s->purge.control_inflight[0] | s->purge.control_inflight[1];
  report->stage = s->purge.terminal_complete ? 9 : 7;
  return 0;
}
