#include "ax_finalizer_entry.h"
#include "ax_stock_purge.h"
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
  struct ax_archive_v2_slot control_slots[2][2];
  struct ax_stock_chain_link control_links[2][1];
  uint8_t absent[MEMBERS], inventory[32];
  uint32_t count;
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
/* Complete immutable post-Catalog manifest. Variable metadata remains inside
 * the package; only internal pointer views occupy mutable BSS. */
static int32_t plan(struct ax_finalizer_state* s, const uint8_t* p, uint32_t n) {
  if (n < 64 || !same(p, "AXFPLN01", 8) || word(p + 8) != 1 || word(p + 12) != n || !word(p + 16) ||
      word(p + 16) > MEMBERS || word(p + 20) != 64 || word(p + 24) != 1 || word(p + 28))
    return AX_REMOVAL_E_FORMAT;
  s->count = word(p + 16);
  uint32_t end = 64 + s->count * 64;
  if (end > n)
    return AX_REMOVAL_E_RANGE;
  for (uint32_t i = 0; i < s->count; ++i) {
    const uint8_t* d = p + 64 + 64 * i;
    struct ax_stock_inventory_member* m = s->members + i;
    m->name_units = word(d + 4);
    m->bytes = word(d + 8);
    m->slot_count = word(d + 16);
    m->link_count = word(d + 24);
    if (word(d) != end || !m->name_units || m->name_units > 255 || m->name_units * 2 > n - end ||
        word(d + 28))
      return AX_REMOVAL_E_FORMAT;
    m->name = (const uint16_t*)(p + end);
    end += m->name_units * 2;
    uint32_t padding = (0u - end) & 3u;
    if (padding > n - end)
      return AX_REMOVAL_E_RANGE;
    for (uint32_t j = 0; j < padding; ++j)
      if (p[end + j])
        return AX_REMOVAL_E_FORMAT;
    end += padding;
    if (word(d + 12) != end || !m->slot_count || m->slot_count > 21 ||
        m->slot_count > (n - end) / 48u)
      return AX_REMOVAL_E_RANGE;
    m->slots = (const struct ax_archive_v2_slot*)(p + end);
    end += m->slot_count * 48;
    if (word(d + 20) != end || m->link_count > (n - end) / 8u)
      return AX_REMOVAL_E_RANGE;
    m->links = (const struct ax_stock_chain_link*)(p + end);
    end += m->link_count * 8;
    copy(m->content_sha256, d + 32, 32);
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
  if (end != n)
    return AX_REMOVAL_E_FORMAT;
  int32_t status = ax_stock_inventory_digest(s->members, s->count, s->absent, s->inventory);
  return status ? status : same(s->inventory, p + 32, 32) ? 0 : AX_REMOVAL_E_CONFLICT;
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
      (uint32_t)(uintptr_t)input->package + ((input->package_bytes + 7u) & ~7u);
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
  hash(input->package, input->package_bytes, report->admission_sha256);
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
  status = ax_stock_purge_init(&s->purge, &s->journal, &s->producer, &s->worker, s->members,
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
      status = ax_stock_inventory_verify_controls(&s->purge.inventory, s->members, s->count,
                                                  s->absent, 1, s->inventory);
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
      status = ax_stock_inventory_verify(&s->purge.inventory, s->members, s->count, s->absent,
                                         s->inventory);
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
