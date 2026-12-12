#include "ax_archive_tree.h"
#include "aspex_boot.h"
#if defined(ASPEX_MAINTENANCE_MODULE)
#include "maintenance_imports.h"
#endif

static uint32_t word(const uint8_t* p) {
  return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}
static void put(uint8_t* p, uint32_t value) {
  for (uint32_t i = 0; i < 4; ++i)
    p[i] = (uint8_t)(value >> (8u * i));
}
static void copy(void* output, const void* input, uint32_t bytes) {
  uint8_t* out = output;
  const uint8_t* in = input;
  for (uint32_t i = 0; i < bytes; ++i)
    out[i] = in[i];
}
static int same(const void* left, const void* right, uint32_t bytes) {
  const uint8_t *a = left, *b = right;
  for (uint32_t i = 0; i < bytes; ++i)
    if (a[i] != b[i])
      return 0;
  return 1;
}
static int zero(const void* data, uint32_t bytes) {
  const uint8_t* p = data;
  for (uint32_t i = 0; i < bytes; ++i)
    if (p[i])
      return 0;
  return 1;
}
static uint32_t cluster(const uint8_t* p) {
  return (uint32_t)p[26] | (uint32_t)p[27] << 8 | (uint32_t)p[20] << 16 | (uint32_t)p[21] << 24;
}
static int dot(const uint8_t* p, uint32_t index, uint32_t expected) {
  const uint8_t* raw = p + 16;
  if (word(p) != index || word(p + 4) != AX_ARCHIVE_V2_SFN || !(word(p + 8) | word(p + 12)) ||
      (word(p + 12) & 0x80000000u) || raw[0] != '.' || (index && raw[1] != '.') ||
      raw[11] != 0x10u || word(raw + 28) || cluster(raw) != expected)
    return 0;
  for (uint32_t i = index ? 2u : 1u; i < 11; ++i)
    if (raw[i] != ' ')
      return 0;
  return 1;
}
static void hash(const void* data, uint32_t bytes, uint8_t output[32]) {
  struct ax_sha256 s;
  ax_sha256_begin(&s);
  ax_sha256_update(&s, data, bytes);
  ax_sha256_end(&s, output);
}
int32_t ax_archive_tree_scope_decode(const void* data, uint32_t bytes,
                                     const struct ax_archive_tree_scope* parent,
                                     const void* identity_wire, uint32_t identity_bytes,
                                     struct ax_archive_tree_scope* output) {
  if (!data || !output || (!parent && (identity_wire || identity_bytes)))
    return AX_ARCHIVE_V2_E_ARGUMENT;
  struct ax_archive_v2_identity id;
  const struct ax_archive_v2_identity* identity = parent ? &id : 0;
  if (parent && ax_archive_directory_identity_decode(identity_wire, identity_bytes, &id))
    return AX_ARCHIVE_V2_E_BINDING;
  const uint8_t* p = data;
  if (bytes != AX_ARCHIVE_TREE_SCOPE_BYTES || !same(p, "AXTREE04", 8) || word(p + 8) != bytes ||
      word(p + 12) != AX_BOOT_REVISION || !same(p + 312, "*.*", 4) || !zero(p + 316, 4))
    return AX_ARCHIVE_V2_E_FORMAT;
  struct ax_archive_tree_scope s = {.id = word(p + 16),
                                    .parent = word(p + 20),
                                    .depth = word(p + 24),
                                    .descriptor = (int32_t)word(p + 28),
                                    .first_cluster = word(p + 32),
                                    .parent_cluster = word(p + 36)};
  if (s.descriptor < 2 || s.descriptor >= 8 || s.depth > AX_ARCHIVE_TREE_MAX_DEPTH)
    return AX_ARCHIVE_V2_E_RANGE;
  const uint8_t* n = p + 104;
  if (word(n) != 4 || word(n + 4) != AX_BOOT_REVISION || word(n + 8) != 0xa3c4u ||
      word(n + 12) != word(n + 8) || word(n + 16) != s.first_cluster ||
      word(n + 20) != s.parent_cluster || n[24] != 1 || (n[25] & 0x80u) ||
      word(n + 28) != s.first_cluster || p[268] != 1 || (p[269] & 0x80u) || p[270] != 0x11u ||
      word(p + 272) != s.first_cluster)
    return AX_ARCHIVE_V2_E_BINDING;
  if (!parent) {
    if (identity || s.id || s.parent != AX_ARCHIVE_TREE_ROOT_PARENT || s.depth || s.first_cluster ||
        s.parent_cluster || !zero(p + 40, 64) || !zero(n + 68, 96))
      return AX_ARCHIVE_V2_E_BINDING;
  } else if (!identity || !(identity->attributes & 0x10u) || (identity->attributes & 0xc8u) ||
             identity->size || identity->ordinal >= AX_ARCHIVE_V2_MAX_FILES ||
             s.id != identity->ordinal + 1u || s.parent != parent->id ||
             s.depth != parent->depth + 1u || s.parent_cluster != parent->first_cluster ||
             s.descriptor == parent->descriptor || s.first_cluster < 2 ||
             s.first_cluster >= 0x0ffffff0u ||
             s.first_cluster != cluster((const uint8_t*)identity_wire + 112) ||
             !same(p + 40, identity->sha256, 32) || !same(p + 72, parent->sha256, 32) ||
             !dot(n + 68, 0, s.first_cluster) || !dot(n + 116, 1, s.parent_cluster)) {
    return AX_ARCHIVE_V2_E_BINDING;
  }
  /* Native struct fields are encoded explicitly; no padding is a wire field. */
  s.snapshot.phase = word(n);
  s.snapshot.revision = word(n + 4);
  s.snapshot.thread = word(n + 8);
  s.snapshot.fs_owner = word(n + 12);
  s.snapshot.first_cluster = word(n + 16);
  s.snapshot.parent_cluster = word(n + 20);
  copy(s.snapshot.handle, n + 24, 44);
  for (uint32_t i = 0; i < 2; ++i) {
    const uint8_t* q = n + 68 + 48u * i;
    s.snapshot.dots[i].index = word(q);
    s.snapshot.dots[i].role = word(q + 4);
    s.snapshot.dots[i].token_low = word(q + 8);
    s.snapshot.dots[i].token_high = word(q + 12);
    copy(s.snapshot.dots[i].raw, q + 16, 32);
  }
  copy(s.handle, p + 268, 44);
  hash(data, bytes, s.sha256);
  *output = s;
  return 0;
}
int32_t ax_archive_tree_scope_encode(const struct ax_archive_tree_scope* parent,
                                     const void* identity_wire, uint32_t identity_bytes,
                                     const struct ax_archive_directory_snapshot* n,
                                     int32_t descriptor, const uint8_t handle[44], void* output,
                                     uint32_t capacity, uint32_t* written) {
  if (!written)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  *written = 0;
  if (!n || !handle || !output || (!parent && (identity_wire || identity_bytes)))
    return AX_ARCHIVE_V2_E_ARGUMENT;
  struct ax_archive_v2_identity id;
  const struct ax_archive_v2_identity* identity = parent ? &id : 0;
  if (parent && ax_archive_directory_identity_decode(identity_wire, identity_bytes, &id))
    return AX_ARCHIVE_V2_E_BINDING;
  if (capacity < AX_ARCHIVE_TREE_SCOPE_BYTES)
    return AX_ARCHIVE_V2_E_RANGE;
  uint8_t data[AX_ARCHIVE_TREE_SCOPE_BYTES] = {0};
  copy(data, "AXTREE04", 8);
  put(data + 8, sizeof data);
  put(data + 12, AX_BOOT_REVISION);
  put(data + 16, parent ? identity->ordinal + 1u : 0);
  put(data + 20, parent ? parent->id : AX_ARCHIVE_TREE_ROOT_PARENT);
  put(data + 24, parent ? parent->depth + 1u : 0);
  put(data + 28, (uint32_t)descriptor);
  put(data + 32, n->first_cluster);
  put(data + 36, n->parent_cluster);
  if (parent) {
    copy(data + 40, identity->sha256, 32);
    copy(data + 72, parent->sha256, 32);
  }
  const uint32_t fields[] = {n->phase,    n->revision,      n->thread,
                             n->fs_owner, n->first_cluster, n->parent_cluster};
  for (uint32_t i = 0; i < 6; ++i)
    put(data + 104 + 4u * i, fields[i]);
  copy(data + 128, n->handle, 44);
  for (uint32_t i = 0; i < 2; ++i) {
    uint8_t* q = data + 172 + 48u * i;
    const struct ax_archive_v2_slot* d = n->dots + i;
    put(q, d->index);
    put(q + 4, d->role);
    put(q + 8, d->token_low);
    put(q + 12, d->token_high);
    copy(q + 16, d->raw, 32);
  }
  copy(data + 268, handle, 44);
  copy(data + 312, "*.*", 4);
  struct ax_archive_tree_scope checked;
  int32_t status = ax_archive_tree_scope_decode(data, sizeof data, parent, identity_wire,
                                                identity_bytes, &checked);
  if (status)
    return status;
  copy(output, data, sizeof data);
  *written = sizeof data;
  return 0;
}
int32_t ax_archive_tree_raw_decode(const void* data, uint32_t bytes, uint32_t expected,
                                   struct ax_archive_v2_slot* output) {
  if (!data || !output)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  if (bytes != AX_ARCHIVE_TREE_RAW_BYTES || expected >= AX_ARCHIVE_TREE_MAX_SLOTS)
    return AX_ARCHIVE_V2_E_RANGE;
  const uint8_t* p = data;
  if (word(p) != expected || !(word(p + 4) | word(p + 8)) || (word(p + 8) & 0x80000000u))
    return AX_ARCHIVE_V2_E_BINDING;
  struct ax_archive_v2_slot s = {
      .index = expected, .role = 0, .token_low = word(p + 4), .token_high = word(p + 8)};
  copy(s.raw, p + 12, 32);
  *output = s;
  return 0;
}
static void digest_begin(struct ax_archive_tree_digest* s, uint32_t first, uint32_t parent) {
  *s = (struct ax_archive_tree_digest){0};
  uint8_t fields[12];
  put(fields, AX_BOOT_REVISION);
  put(fields + 4, first);
  put(fields + 8, parent);
  ax_sha256_begin(&s->hash);
  ax_sha256_update(&s->hash, "AXDIRS01", 8);
  ax_sha256_update(&s->hash, fields, sizeof fields);
}
static int32_t digest_add(struct ax_archive_tree_digest* s, uint32_t first,
                          const struct ax_archive_v2_slot dots[2], const void* data, uint32_t bytes,
                          uint32_t empty) {
  if (!s || !data || s->ended)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  struct ax_archive_v2_slot slot;
  int32_t status = ax_archive_tree_raw_decode(data, bytes, s->count, &slot);
  if (status)
    return status;
  if (first && s->count < 2) {
    const struct ax_archive_v2_slot* d = dots + s->count;
    if (d->token_low != slot.token_low || d->token_high != slot.token_high ||
        !same(d->raw, slot.raw, 32))
      return AX_ARCHIVE_V2_E_BINDING;
  }
  if (empty && s->count >= 2 && slot.raw[0] && slot.raw[0] != 0xe5u)
    return AX_ARCHIVE_V2_E_FORMAT;
  uint32_t member = 0, ended = 0;
  if (!slot.raw[0]) {
    if (first && s->count < 2)
      return AX_ARCHIVE_V2_E_BINDING;
    ended = 1;
  } else if (slot.raw[0] != 0xe5u && slot.raw[11] != 0x0fu) {
    if (slot.raw[11] & 0xc8u)
      return AX_ARCHIVE_V2_E_FORMAT;
    member = !(first && s->count < 2);
  }
  ax_sha256_update(&s->hash, data, bytes);
  ++s->count;
  s->members += member;
  s->ended = ended;
  return 0;
}

void ax_archive_tree_digest_begin(struct ax_archive_tree_digest* s,
                                  const struct ax_archive_tree_scope* scope) {
  digest_begin(s, scope->first_cluster, scope->parent_cluster);
}
int32_t ax_archive_tree_digest_add(struct ax_archive_tree_digest* s,
                                   const struct ax_archive_tree_scope* scope, const void* data,
                                   uint32_t bytes) {
  return scope ? digest_add(s, scope->first_cluster, scope->snapshot.dots, data, bytes, 0)
               : AX_ARCHIVE_V2_E_ARGUMENT;
}
void ax_archive_tree_empty_digest_begin(struct ax_archive_tree_digest* s,
                                        const struct ax_archive_tree_empty_scope* scope) {
  digest_begin(s, scope->proof.first_cluster, scope->proof.parent_cluster);
}
int32_t ax_archive_tree_empty_digest_add(struct ax_archive_tree_digest* s,
                                         const struct ax_archive_tree_empty_scope* scope,
                                         const void* data, uint32_t bytes) {
  if (!scope || !s || s->count > scope->proof.eof_index)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  return digest_add(s, scope->proof.first_cluster, scope->proof.dots, data, bytes, 1);
}
int32_t ax_archive_tree_digest_end(const struct ax_archive_tree_digest* s, uint8_t output[32]) {
  if (!s || !output || !s->ended || !s->count || s->count > AX_ARCHIVE_TREE_MAX_SLOTS)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  struct ax_sha256 hash_state = s->hash;
  uint8_t last[4];
  put(last, s->count - 1u);
  ax_sha256_update(&hash_state, last, sizeof last);
  ax_sha256_end(&hash_state, output);
  return 0;
}
int32_t ax_archive_tree_end_decode(const void* data, uint32_t bytes,
                                   const struct ax_archive_tree_scope* scope, uint32_t members,
                                   uint32_t last_slot, const struct ax_archive_tree_digest* before,
                                   const struct ax_archive_tree_digest* after) {
  if (!data || !scope || !before || !after)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  const uint8_t* p = data;
  uint8_t a[32], b[32];
  if (bytes != AX_ARCHIVE_TREE_END_BYTES || !same(p, "AXTEND04", 8) || word(p + 8) != bytes ||
      word(p + 12) != scope->id || word(p + 16) != members || word(p + 20) != last_slot ||
      word(p + 24) != AX_ARCHIVE_V2_DIRECTORY_END || word(p + 28) ||
      !same(p + 32, scope->sha256, 32) || ax_archive_tree_digest_end(before, a) ||
      ax_archive_tree_digest_end(after, b) || !same(p + 64, a, 32) || !same(p + 96, b, 32) ||
      !same(a, b, 32) || before->count != after->count || before->members != members ||
      after->members != members || word(p + 128) != before->count || word(p + 132) != 7 ||
      !zero(p + 136, 8))
    return AX_ARCHIVE_V2_E_BINDING;
  return 0;
}
int32_t ax_archive_tree_end_encode(const struct ax_archive_tree_scope* scope, uint32_t members,
                                   uint32_t last_slot, const struct ax_archive_tree_digest* before,
                                   const struct ax_archive_tree_digest* after, void* output,
                                   uint32_t capacity, uint32_t* written) {
  if (!written)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  *written = 0;
  if (!scope || !before || !after || !output)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  if (capacity < AX_ARCHIVE_TREE_END_BYTES)
    return AX_ARCHIVE_V2_E_RANGE;
  uint8_t data[AX_ARCHIVE_TREE_END_BYTES] = {0};
  copy(data, "AXTEND04", 8);
  put(data + 8, sizeof data);
  put(data + 12, scope->id);
  put(data + 16, members);
  put(data + 20, last_slot);
  put(data + 24, AX_ARCHIVE_V2_DIRECTORY_END);
  copy(data + 32, scope->sha256, 32);
  if (ax_archive_tree_digest_end(before, data + 64) || ax_archive_tree_digest_end(after, data + 96))
    return AX_ARCHIVE_V2_E_BINDING;
  put(data + 128, before->count);
  put(data + 132, 7);
  int32_t status =
      ax_archive_tree_end_decode(data, sizeof data, scope, members, last_slot, before, after);
  if (status)
    return status;
  copy(output, data, sizeof data);
  *written = sizeof data;
  return 0;
}

int32_t ax_archive_tree_empty_decode(const void* data, uint32_t bytes,
                                     const struct ax_archive_tree_scope* parent,
                                     const void* identity_wire, uint32_t identity_bytes,
                                     struct ax_archive_tree_empty_scope* output) {
  if (!data || !parent || !identity_wire || !output)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  struct ax_archive_v2_identity id;
  if (ax_archive_directory_identity_decode(identity_wire, identity_bytes, &id))
    return AX_ARCHIVE_V2_E_BINDING;
  const uint8_t* p = data;
  if (bytes != AX_ARCHIVE_TREE_EMPTY_BYTES || !same(p, "AXEMPTY4", 8) || word(p + 8) != bytes ||
      word(p + 12) != AX_BOOT_REVISION)
    return AX_ARCHIVE_V2_E_FORMAT;
  const uint8_t* q = p + 112;
  struct ax_archive_tree_empty_scope s = {.id = word(p + 16),
                                          .parent = word(p + 20),
                                          .depth = word(p + 24),
                                          .proof = {.revision = word(q),
                                                    .first_cluster = word(q + 4),
                                                    .parent_cluster = word(q + 8),
                                                    .eof_index = word(q + 12),
                                                    .passes = word(q + 16),
                                                    .chain_count = word(q + 20),
                                                    .thread = word(q + 24),
                                                    .fs_owner = word(q + 28),
                                                    .completed = word(q + 32)}};
  struct ax_archive_empty_proof* e = &s.proof;
  if (!(id.attributes & 0x10u) || (id.attributes & 0xc8u) || id.size ||
      id.ordinal >= AX_ARCHIVE_V2_MAX_FILES || s.id != id.ordinal + 1u || s.parent != parent->id ||
      s.depth != parent->depth + 1u || s.depth > AX_ARCHIVE_TREE_MAX_DEPTH ||
      e->revision != AX_BOOT_REVISION || e->first_cluster < 2 || e->first_cluster >= 0x0ffffff0u ||
      e->first_cluster != cluster((const uint8_t*)identity_wire + 112) ||
      e->parent_cluster != parent->first_cluster || e->eof_index < 2 ||
      e->eof_index >= AX_ARCHIVE_TREE_MAX_SLOTS || e->passes != 2 || !e->chain_count ||
      e->chain_count > 65534u || e->thread != 0xa3c4u || e->fs_owner != e->thread ||
      e->completed != 1 || word(p + 28) != e->first_cluster || word(p + 32) != e->parent_cluster ||
      word(p + 36) != e->eof_index || word(p + 40) != e->chain_count || word(p + 44) != e->passes ||
      !same(p + 48, id.sha256, 32) || !same(p + 80, parent->sha256, 32) || q[36] != 1 ||
      (q[37] & 0x80u) || word(q + 40) != e->first_cluster || !dot(q + 80, 0, e->first_cluster) ||
      !dot(q + 128, 1, e->parent_cluster) || zero(q + 176, 32) || !same(q + 176, q + 208, 32) ||
      zero(q + 240, 32))
    return AX_ARCHIVE_V2_E_BINDING;
  copy(e->handle, q + 36, 44);
  for (uint32_t i = 0; i < 2; ++i) {
    const uint8_t* d = q + 80 + i * 48u;
    e->dots[i].index = word(d);
    e->dots[i].role = word(d + 4);
    e->dots[i].token_low = word(d + 8);
    e->dots[i].token_high = word(d + 12);
    copy(e->dots[i].raw, d + 16, 32);
  }
  copy(e->scope_sha256, q + 176, 32);
  copy(e->second_scope_sha256, q + 208, 32);
  copy(e->chain_sha256, q + 240, 32);
  hash(data, bytes, s.sha256);
  *output = s;
  return 0;
}
int32_t ax_archive_tree_empty_encode(const struct ax_archive_tree_scope* parent,
                                     const void* identity_wire, uint32_t identity_bytes,
                                     const struct ax_archive_empty_proof* e, void* output,
                                     uint32_t capacity, uint32_t* written) {
  if (!written)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  *written = 0;
  if (!parent || !identity_wire || !e || !output)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  if (capacity < AX_ARCHIVE_TREE_EMPTY_BYTES)
    return AX_ARCHIVE_V2_E_RANGE;
  struct ax_archive_v2_identity id;
  if (ax_archive_directory_identity_decode(identity_wire, identity_bytes, &id))
    return AX_ARCHIVE_V2_E_BINDING;
  uint8_t data[AX_ARCHIVE_TREE_EMPTY_BYTES] = {0};
  copy(data, "AXEMPTY4", 8);
  const uint32_t header[] = {sizeof data,        AX_BOOT_REVISION, id.ordinal + 1u,   parent->id,
                             parent->depth + 1u, e->first_cluster, e->parent_cluster, e->eof_index,
                             e->chain_count,     e->passes};
  for (uint32_t i = 0; i < 10; ++i)
    put(data + 8 + i * 4u, header[i]);
  copy(data + 48, id.sha256, 32);
  copy(data + 80, parent->sha256, 32);
  const uint32_t fields[] = {e->revision,  e->first_cluster, e->parent_cluster,
                             e->eof_index, e->passes,        e->chain_count,
                             e->thread,    e->fs_owner,      e->completed};
  for (uint32_t i = 0; i < 9; ++i)
    put(data + 112 + i * 4u, fields[i]);
  copy(data + 148, e->handle, 44);
  for (uint32_t i = 0; i < 2; ++i) {
    const struct ax_archive_v2_slot* d = e->dots + i;
    uint8_t* q = data + 192 + 48u * i;
    put(q, d->index);
    put(q + 4, d->role);
    put(q + 8, d->token_low);
    put(q + 12, d->token_high);
    copy(q + 16, d->raw, 32);
  }
  copy(data + 288, e->scope_sha256, 32);
  copy(data + 320, e->second_scope_sha256, 32);
  copy(data + 352, e->chain_sha256, 32);
  struct ax_archive_tree_empty_scope checked;
  int32_t status = ax_archive_tree_empty_decode(data, sizeof data, parent, identity_wire,
                                                identity_bytes, &checked);
  if (status)
    return status;
  copy(output, data, sizeof data);
  *written = sizeof data;
  return 0;
}
int32_t ax_archive_tree_empty_end_decode(const void* data, uint32_t bytes,
                                         const struct ax_archive_tree_empty_scope* scope,
                                         const struct ax_archive_tree_digest* before,
                                         const struct ax_archive_tree_digest* after) {
  if (!data || !scope || !before || !after)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  const uint8_t* p = data;
  uint8_t a[32], b[32];
  if (bytes != AX_ARCHIVE_TREE_END_BYTES || !same(p, "AXEEND04", 8) || word(p + 8) != bytes ||
      word(p + 12) != scope->id || word(p + 16) || word(p + 20) || word(p + 24) != 2 ||
      word(p + 28) != 1 || !same(p + 32, scope->sha256, 32) ||
      ax_archive_tree_digest_end(before, a) || ax_archive_tree_digest_end(after, b) ||
      !same(a, scope->proof.scope_sha256, 32) || !same(b, scope->proof.second_scope_sha256, 32) ||
      !same(a, b, 32) || !same(p + 64, a, 32) || !same(p + 96, b, 32) ||
      before->count != scope->proof.eof_index + 1u || before->count != after->count ||
      before->members || after->members || word(p + 128) != before->count || word(p + 132) != 3 ||
      !zero(p + 136, 8))
    return AX_ARCHIVE_V2_E_BINDING;
  return 0;
}
int32_t ax_archive_tree_empty_end_encode(const struct ax_archive_tree_empty_scope* scope,
                                         const struct ax_archive_tree_digest* before,
                                         const struct ax_archive_tree_digest* after, void* output,
                                         uint32_t capacity, uint32_t* written) {
  if (!written)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  *written = 0;
  if (!scope || !before || !after || !output)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  if (capacity < AX_ARCHIVE_TREE_END_BYTES)
    return AX_ARCHIVE_V2_E_RANGE;
  uint8_t data[AX_ARCHIVE_TREE_END_BYTES] = {0};
  copy(data, "AXEEND04", 8);
  put(data + 8, sizeof data);
  put(data + 12, scope->id);
  put(data + 24, 2);
  put(data + 28, 1);
  copy(data + 32, scope->sha256, 32);
  if (ax_archive_tree_digest_end(before, data + 64) || ax_archive_tree_digest_end(after, data + 96))
    return AX_ARCHIVE_V2_E_BINDING;
  put(data + 128, before->count);
  put(data + 132, 3);
  int32_t status = ax_archive_tree_empty_end_decode(data, sizeof data, scope, before, after);
  if (status)
    return status;
  copy(output, data, sizeof data);
  *written = sizeof data;
  return 0;
}

void ax_archive_tree_empty_chain_begin(struct ax_archive_tree_chain_digest* s,
                                       const struct ax_archive_tree_empty_scope* scope) {
  *s = (struct ax_archive_tree_chain_digest){.next = scope->proof.first_cluster};
  uint8_t fields[8];
  put(fields, AX_BOOT_REVISION);
  put(fields + 4, scope->proof.first_cluster);
  ax_sha256_begin(&s->hash);
  ax_sha256_update(&s->hash, "AXDCHAIN1", 9);
  ax_sha256_update(&s->hash, fields, sizeof fields);
}
int32_t ax_archive_tree_empty_chain_add(struct ax_archive_tree_chain_digest* s,
                                        const struct ax_archive_tree_empty_scope* scope,
                                        const void* data, uint32_t bytes, uint32_t index,
                                        uint8_t visited[8192]) {
  if (!s || !scope || !data || !visited || s->complete || index != s->count || bytes != 8 ||
      s->count >= scope->proof.chain_count)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  const uint8_t* p = data;
  uint32_t current = word(p), next = word(p + 4);
  if (current != s->next || current < 2 || current >= 65536u ||
      (visited[current / 8u] & (1u << (current & 7u))) ||
      (s->count + 1u == scope->proof.chain_count ? next != 0xf0305008u
                                                 : (next < 2 || next >= 65536u)))
    return AX_ARCHIVE_V2_E_BINDING;
  visited[current / 8u] |= (uint8_t)(1u << (current & 7u));
  ax_sha256_update(&s->hash, data, bytes);
  ++s->count;
  s->next = next;
  if (s->count == scope->proof.chain_count) {
    uint8_t actual[32];
    ax_sha256_end(&s->hash, actual);
    if (!same(actual, scope->proof.chain_sha256, 32))
      return AX_ARCHIVE_V2_E_BINDING;
    s->complete = 1;
  }
  return 0;
}
