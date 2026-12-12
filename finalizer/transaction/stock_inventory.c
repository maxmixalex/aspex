#include "ax_stock_inventory.h"
#include "stock_inventory_internal.h"

static uint32_t overlap(const void* a, uint32_t a_bytes, const void* b, uint32_t b_bytes) {
  uintptr_t x = (uintptr_t)a, y = (uintptr_t)b;
  if (!a_bytes || !b_bytes)
    return 0;
  if (x > UINTPTR_MAX - a_bytes || y > UINTPTR_MAX - b_bytes)
    return 1;
  return x < y + b_bytes && y < x + a_bytes;
}
static uint32_t metadata_overlap(const struct ax_stock_inventory_member* m, uint32_t count,
                                 const uint8_t* absent, const void* p, uint32_t bytes) {
  if (overlap(m, count * sizeof(*m), p, bytes) || (absent && overlap(absent, count, p, bytes)))
    return 1;
  for (uint32_t i = 0; i < count; ++i)
    if (overlap(m[i].name, m[i].name_units * 2u, p, bytes) ||
        overlap(m[i].slots, m[i].slot_count * sizeof(*m[i].slots), p, bytes) ||
        overlap(m[i].links, m[i].link_count * sizeof(*m[i].links), p, bytes))
      return 1;
  return 0;
}

static uint32_t same(const void* a, const void* b, uint32_t bytes) {
  const uint8_t *x = a, *y = b;
  for (uint32_t i = 0; i < bytes; ++i)
    if (x[i] != y[i])
      return 0;
  return 1;
}
static uint32_t word(const uint8_t* p) {
  return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}
static void hash_word(struct ax_sha256* hash, uint32_t value) {
  uint8_t bytes[4];
  for (uint32_t i = 0; i < 4; ++i)
    bytes[i] = (uint8_t)(value >> (8u * i));
  ax_sha256_update(hash, bytes, 4);
}
static uint32_t first_cluster(const struct ax_stock_inventory_member* m) {
  const uint8_t* p = m->slots[0].raw;
  return (uint32_t)p[26] | (uint32_t)p[27] << 8 | (uint32_t)p[20] << 16 | (uint32_t)p[21] << 24;
}
static uint32_t control_name(const uint16_t* name, uint32_t units) {
  static const char controls[2][10] = {"AXUR0.DAT", "AXUR1.DAT"};
  if (units != 9)
    return 0;
  for (uint32_t which = 0; which < 2; ++which) {
    uint32_t match = 1;
    for (uint32_t i = 0; i < units; ++i)
      match &= name[i] == (uint8_t)controls[which][i];
    if (match)
      return 1;
  }
  return 0;
}
static int32_t member_valid(const struct ax_stock_inventory_member* m) {
  if (!m || !m->name || !m->name_units || m->name_units > 255 || !m->slots || !m->slot_count ||
      m->slot_count > 21 || m->link_count > AX_STOCK_CHAIN_LIMIT - 2u ||
      (!m->links && m->link_count) || m->bytes > AX_ARCHIVE_V2_MAX_FILE_BYTES ||
      control_name(m->name, m->name_units))
    return AX_REMOVAL_E_ARGUMENT;
  uint8_t name[510];
  for (uint32_t i = 0; i < m->name_units; ++i) {
    name[2u * i] = (uint8_t)m->name[i];
    name[2u * i + 1u] = (uint8_t)(m->name[i] >> 8);
  }
  if (!ax_archive_v2_component(name, m->name_units * 2u))
    return AX_REMOVAL_E_FORMAT;
  const struct ax_archive_v2_slot* sfn = m->slots;
  if (sfn->role != AX_ARCHIVE_V2_SFN || !sfn->raw[0] || sfn->raw[0] == 0xe5u ||
      sfn->raw[11] == 15u || (sfn->raw[11] & 0xd8u) || word(sfn->raw + 28) != m->bytes ||
      !sfn->token_low || sfn->token_high >= 4096u || (sfn->token_high & 31u) ||
      sfn->index >= AX_ARCHIVE_V2_MAX_FILES || sfn->index + 1u < m->slot_count)
    return AX_REMOVAL_E_FORMAT;
  for (uint32_t i = 1; i < m->slot_count; ++i) {
    const struct ax_archive_v2_slot* slot = m->slots + i;
    if (slot->role != AX_ARCHIVE_V2_LFN || slot->index != sfn->index - i || slot->raw[11] != 15u ||
        !slot->token_low || slot->token_high >= 4096u || (slot->token_high & 31u))
      return AX_REMOVAL_E_FORMAT;
  }
  uint32_t first = first_cluster(m);
  if ((m->link_count ? m->links[0].cluster != first : first != 0) || (m->bytes && !m->link_count))
    return AX_REMOVAL_E_FORMAT;
  for (uint32_t i = 0; i < m->link_count; ++i)
    if (m->links[i].cluster < 2 || m->links[i].cluster >= AX_STOCK_CHAIN_LIMIT ||
        m->links[i].next !=
            (i + 1u == m->link_count ? AX_STOCK_CHAIN_EOF : m->links[i + 1u].cluster))
      return AX_REMOVAL_E_FORMAT;
  return 0;
}
static int32_t members_valid(const struct ax_stock_inventory_member* members, uint32_t count,
                             const uint8_t* absent, uint8_t* visited) {
  if (!members || !absent || !count || count > AX_ARCHIVE_V2_MAX_FILES - 2u)
    return AX_REMOVAL_E_ARGUMENT;
  for (uint32_t i = 0; i < count; ++i) {
    int32_t status = member_valid(members + i);
    if (status || absent[i] > 1)
      return status ? status : AX_REMOVAL_E_ARGUMENT;
    if (i &&
        members[i].slots[0].index - (members[i].slot_count - 1u) <= members[i - 1u].slots[0].index)
      return AX_REMOVAL_E_CONFLICT;
    for (uint32_t j = 0; j < i; ++j) {
      if (members[i].name_units == members[j].name_units &&
          same(members[i].name, members[j].name, members[i].name_units * 2u))
        return AX_REMOVAL_E_CONFLICT;
      for (uint32_t a = 0; a < members[i].slot_count; ++a)
        for (uint32_t b = 0; b < members[j].slot_count; ++b)
          if (members[i].slots[a].token_low == members[j].slots[b].token_low &&
              members[i].slots[a].token_high == members[j].slots[b].token_high)
            return AX_REMOVAL_E_CONFLICT;
    }
    for (uint32_t a = 0; a < members[i].slot_count; ++a)
      for (uint32_t b = 0; b < a; ++b)
        if (members[i].slots[a].token_low == members[i].slots[b].token_low &&
            members[i].slots[a].token_high == members[i].slots[b].token_high)
          return AX_REMOVAL_E_CONFLICT;
  }
  if (metadata_overlap(members, count, absent, visited, AX_STOCK_CHAIN_LIMIT / 8u))
    return AX_REMOVAL_E_ARGUMENT;
  for (uint32_t i = 0; i < AX_STOCK_CHAIN_LIMIT / 8u; ++i)
    visited[i] = 0;
  for (uint32_t i = 0; i < count; ++i)
    for (uint32_t j = 0; j < members[i].link_count; ++j) {
      uint32_t cluster = members[i].links[j].cluster, byte = cluster / 8u;
      uint8_t mask = (uint8_t)(1u << (cluster & 7u));
      if (visited[byte] & mask)
        return AX_REMOVAL_E_CONFLICT;
      visited[byte] |= mask;
    }
  return 0;
}
static void chain_digest(const struct ax_stock_inventory_member* m, uint8_t output[32]) {
  struct ax_sha256 hash;
  ax_sha256_begin(&hash);
  ax_sha256_update(&hash, "AXCHAIN1", 8);
  hash_word(&hash, m->link_count);
  for (uint32_t i = 0; i < m->link_count; ++i) {
    hash_word(&hash, m->links[i].cluster);
    hash_word(&hash, m->links[i].next);
  }
  ax_sha256_end(&hash, output);
}
int32_t ax_stock_inventory_chain_digest(const struct ax_stock_inventory_member* m,
                                        uint8_t output[32]) {
  if (!output)
    return AX_REMOVAL_E_ARGUMENT;
  uint8_t absent = 0, visited[AX_STOCK_CHAIN_LIMIT / 8u];
  int32_t status = members_valid(m, 1, &absent, visited);
  if (status || metadata_overlap(m, 1, &absent, output, 32))
    return status ? status : AX_REMOVAL_E_ARGUMENT;
  chain_digest(m, output);
  return 0;
}
static void digest_validated(const struct ax_stock_inventory_member* members, uint32_t count,
                             const uint8_t* absent, uint8_t output[32]) {
  struct ax_sha256 hash;
  ax_sha256_begin(&hash);
  ax_sha256_update(&hash, "AXINV001", 8);
  uint32_t present = 0;
  for (uint32_t i = 0; i < count; ++i)
    present += !absent[i];
  hash_word(&hash, present);
  for (uint32_t i = 0; i < count; ++i) {
    if (absent[i])
      continue;
    const struct ax_stock_inventory_member* m = members + i;
    hash_word(&hash, m->name_units);
    for (uint32_t j = 0; j < m->name_units; ++j) {
      uint8_t unit[2] = {(uint8_t)m->name[j], (uint8_t)(m->name[j] >> 8)};
      ax_sha256_update(&hash, unit, 2);
    }
    hash_word(&hash, m->bytes);
    hash_word(&hash, m->slot_count);
    for (uint32_t j = 0; j < m->slot_count; ++j) {
      const struct ax_archive_v2_slot* slot = m->slots + j;
      hash_word(&hash, slot->index);
      hash_word(&hash, slot->role);
      hash_word(&hash, slot->token_low);
      hash_word(&hash, slot->token_high);
      ax_sha256_update(&hash, slot->raw, 32);
    }
    uint8_t chain[32];
    chain_digest(m, chain);
    ax_sha256_update(&hash, chain, 32);
    ax_sha256_update(&hash, m->content_sha256, 32);
  }
  ax_sha256_end(&hash, output);
}
int32_t ax_stock_inventory_digest(const struct ax_stock_inventory_member* members, uint32_t count,
                                  const uint8_t* absent, uint8_t output[32]) {
  if (!output)
    return AX_REMOVAL_E_ARGUMENT;
  uint8_t visited[AX_STOCK_CHAIN_LIMIT / 8u];
  int32_t status = members_valid(members, count, absent, visited);
  if (status || metadata_overlap(members, count, absent, output, 32))
    return status ? status : AX_REMOVAL_E_ARGUMENT;
  digest_validated(members, count, absent, output);
  return 0;
}
static int32_t fail(struct ax_stock_inventory* s, int32_t status) {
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
int32_t ax_stock_inventory_init(struct ax_stock_inventory* s, struct ax_stock_journal* parent) {
  if (!s || !parent || overlap(s, sizeof(*s), parent, sizeof(*parent)))
    return AX_REMOVAL_E_ARGUMENT;
  if (s->initialized || s->busy || s->poisoned || s->parent ||
      !ax_stock_journal_quiescent(parent) || !parent->lease_owned)
    return AX_REMOVAL_E_RECOVERY;
  s->initialized = 1;
  s->parent = parent;
  int32_t status = ax_stock_chain_init(&s->chain, parent);
  return status ? fail(s, status) : 0;
}
int32_t ax_stock_inventory_verify_root_census(struct ax_stock_inventory* s,
                                              const struct ax_stock_inventory_member* members,
                                              uint32_t count, const uint8_t* absent,
                                              uint32_t controls, uint8_t output[32],
                                              uint32_t directories) {
  if (!s || !output || s->initialized != 1 || controls > 2)
    return AX_REMOVAL_E_ARGUMENT;
  if (s->busy)
    return AX_REMOVAL_E_BUSY;
  if (s->poisoned || s->sequence == UINT32_MAX || !ax_stock_journal_quiescent(s->parent) ||
      !s->parent->lease_owned)
    return AX_REMOVAL_E_RECOVERY;
  if (overlap(s, sizeof(*s), output, 32) || overlap(s->parent, sizeof(*s->parent), output, 32))
    return AX_REMOVAL_E_ARGUMENT;
  if (!members || !absent || !count || count > AX_ARCHIVE_V2_MAX_FILES - 2u)
    return AX_REMOVAL_E_ARGUMENT;
  /* Validate lengths before any range arithmetic or workspace write. */
  for (uint32_t i = 0; i < count; ++i) {
    int32_t status = member_valid(members + i);
    if (status)
      return status;
  }
  if (metadata_overlap(members, count, absent, s, sizeof(*s)) ||
      metadata_overlap(members, count, absent, s->parent, sizeof(*s->parent)) ||
      metadata_overlap(members, count, absent, output, 32))
    return AX_REMOVAL_E_ARGUMENT;
  int32_t status = members_valid(members, count, absent, s->chain.visited);
  if (status)
    return status;
  uint32_t cluster_bytes = s->chain.geometry.sector_bytes * s->chain.geometry.cluster_sectors;
  if (!cluster_bytes)
    return AX_REMOVAL_E_RECOVERY;
  for (uint32_t i = 0; i < count; ++i)
    if (members[i].link_count <
        members[i].bytes / cluster_bytes + ((members[i].bytes % cluster_bytes) != 0))
      return AX_REMOVAL_E_CONFLICT;
  uint32_t expected_files = controls;
  for (uint32_t i = 0; i < count; ++i)
    expected_files += !absent[i];
  s->busy = 1;
  for (s->current = 0; s->current < count; ++s->current) {
    const struct ax_stock_inventory_member* m = members + s->current;
    /* Reuse is allowed only after certain closes and a completed healthy
     * borrow. A failed instance keeps its exact physical owners intact. */
    s->child = (struct ax_stock_fs_borrow){0};
    s->reader = (struct ax_stock_file_reader){0};
    status = ax_stock_fs_borrow_begin(&s->child, s->parent);
    if (!status)
      status = ax_stock_file_reader_init(&s->reader, &s->child);
    if (!status)
      status = ax_stock_file_scan_exact(&s->reader, m->name, m->name_units);
    if (!status &&
        (s->reader.observed_files != expected_files || s->reader.observed_nonfiles != directories))
      status = AX_REMOVAL_E_CONFLICT;
    uint32_t missing = absent[s->current];
    if (!status && s->reader.phase != (missing ? AX_STOCK_FILE_ABSENT : AX_STOCK_FILE_PRESENT))
      status = AX_REMOVAL_E_CONFLICT;
    if (!status && !missing) {
      uint32_t observed = s->reader.slot_count -
                          (s->reader.boundary_kind == AX_ARCHIVE_V2_OUTER_BOUNDARY ? 1u : 0u);
      if (s->reader.bytes != m->bytes || observed != m->slot_count ||
          !same(s->reader.slots, m->slots, observed * sizeof(*m->slots)))
        status = AX_REMOVAL_E_CONFLICT;
      if (!status)
        status = ax_stock_file_open_bound(&s->reader);
      if (!status)
        status = ax_stock_file_read_digest(&s->reader, &s->content);
      if (!status &&
          (s->content.bytes != m->bytes || !same(s->content.sha256, m->content_sha256, 32)))
        status = AX_REMOVAL_E_CONFLICT;
    }
    if (status) {
      /* No guessed cleanup after unknown open/close. The retained native
       * reader remains available to the enclosing recovery owner. */
      return fail(s, status);
    }
    status = ax_stock_file_reader_end(&s->reader);
    if (!status)
      status = ax_stock_fs_borrow_end(&s->child);
    if (!status)
      status = ax_stock_chain_check(&s->chain, m->links, m->link_count, missing);
    if (status)
      return fail(s, status);
  }
  uint8_t digest[32];
  digest_validated(members, count, absent, digest);
  if (!ax_stock_journal_quiescent(s->parent))
    return fail(s, AX_REMOVAL_E_RECOVERY);
  for (uint32_t i = 0; i < 32; ++i)
    output[i] = digest[i];
  ++s->sequence;
  s->busy = 0;
  return 0;
}
int32_t ax_stock_inventory_verify(struct ax_stock_inventory* s,
                                  const struct ax_stock_inventory_member* members, uint32_t count,
                                  const uint8_t* absent, uint8_t output[32]) {
  return ax_stock_inventory_verify_controls(s, members, count, absent, 2, output);
}

int32_t ax_stock_inventory_verify_controls(struct ax_stock_inventory* s,
                                           const struct ax_stock_inventory_member* members,
                                           uint32_t count, const uint8_t* absent, uint32_t controls,
                                           uint8_t output[32]) {
  return ax_stock_inventory_verify_root_census(s, members, count, absent, controls, output, 0);
}
