#include "ax_archive_binding.h"
#include "ax_archive_tree.h"
#include "aspex_boot.h"
#include "ax_sha256.h"
#if defined(ASPEX_MAINTENANCE_MODULE)
#include "maintenance_imports.h"
#endif

static uint32_t get32(const uint8_t* p) {
  return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}
static void put32(uint8_t* p, uint32_t value) {
  for (uint32_t i = 0; i < 4; ++i)
    p[i] = (uint8_t)(value >> (i * 8u));
}
static void copy(void* output, const void* input, uint32_t bytes) {
  uint8_t* out = output;
  const uint8_t* in = input;
  for (uint32_t i = 0; i < bytes; ++i)
    out[i] = in[i];
}
static uint32_t same(const void* left, const void* right, uint32_t bytes) {
  const uint8_t *a = left, *b = right;
  for (uint32_t i = 0; i < bytes; ++i)
    if (a[i] != b[i])
      return 0;
  return 1;
}
static void digest(const void* data, uint32_t bytes, uint8_t output[32]) {
  struct ax_sha256 hash;
  ax_sha256_begin(&hash);
  ax_sha256_update(&hash, data, bytes);
  ax_sha256_end(&hash, output);
}
static int identity_digest(const struct ax_archive_v2_identity* id,
                           const struct ax_archive_binding_join* joined, uint8_t output[32]) {
  if (id->long_bytes > sizeof id->long_name || id->alias_bytes > sizeof id->alias_name)
    return 0;
  const uint32_t fields[] = {id->ordinal,
                             id->size,
                             id->attributes,
                             id->sfn_slot,
                             id->slot_count,
                             id->boundary_kind,
                             id->chain_status,
                             id->token_low,
                             id->token_high,
                             id->long_bytes,
                             id->alias_bytes,
                             id->lfn_reason,
                             joined->previous_index,
                             joined->previous[0],
                             joined->previous[1]};
  struct ax_sha256 hash;
  ax_sha256_begin(&hash);
  for (uint32_t i = 0; i < sizeof fields / sizeof fields[0]; ++i) {
    uint8_t word[4];
    put32(word, fields[i]);
    ax_sha256_update(&hash, word, sizeof word);
  }
  ax_sha256_update(&hash, id->sha256, sizeof id->sha256);
  ax_sha256_update(&hash, id->long_name, id->long_bytes);
  ax_sha256_update(&hash, id->alias_name, id->alias_bytes);
  ax_sha256_end(&hash, output);
  return 1;
}
static int32_t assess_fields(const struct ax_archive_v2_identity* id, const uint8_t raw_sfn[32],
                             int32_t selected, const struct ax_archive_binding_snapshot* s,
                             const uint32_t* previous) {
  /* Pin the original resident pool before computing a descriptor address. */
  if (s->descriptor < 0 || s->directory < 0 || s->descriptor == s->directory ||
      s->descriptor != selected || s->count != AX_ARCHIVE_BINDING_HANDLES ||
      (uint32_t)s->descriptor >= s->count || (uint32_t)s->directory >= s->count ||
      s->table != AX_ARCHIVE_BINDING_TABLE ||
      s->address != s->table + (uint32_t)s->descriptor * 44u || s->thread < 0x1000u ||
      s->thread > 0x80000u - 156u || (s->thread & 3u) || s->fs_pointer != 0x1f84cu ||
      s->fs_magic != 0x4d555445u || s->fs_count != 1 || s->fs_owner != s->thread ||
      s->slot.role != AX_ARCHIVE_V2_SFN || s->slot.index != id->sfn_slot ||
      s->slot.token_low != id->token_low || s->slot.token_high != id->token_high ||
      !same(s->slot.raw, raw_sfn, 32))
    return AX_ARCHIVE_V2_E_BINDING;
  const uint8_t* h = s->handle;
  uint32_t cluster = (uint32_t)s->slot.raw[26] | (uint32_t)s->slot.raw[27] << 8 |
                     (uint32_t)s->slot.raw[20] << 16 | (uint32_t)s->slot.raw[21] << 24;
  if (h[0] != 1 || (h[1] & 128u) || h[2] != 1 || get32(h + 4) != cluster ||
      get32(h + 12) != cluster || get32(h + 8) || get32(h + 20) ||
      get32(h + 28) != (previous ? previous[0] : s->slot.token_low) || get32(h + 32) >= 4096u ||
      (((uint32_t)h[1] << 12) | get32(h + 32)) != (previous ? previous[1] : s->slot.token_high) ||
      get32(h + 40) != id->size)
    return AX_ARCHIVE_V2_E_BINDING;
  return 0;
}
static int32_t assess(const void* identity, uint32_t identity_bytes, const void* open,
                      uint32_t open_bytes, const struct ax_archive_binding_snapshot* s,
                      struct ax_archive_v2_identity* id) {
  if (!identity || !open || !s || !id)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  int32_t status = ax_archive_v2_identity_decode(identity, identity_bytes, id);
  struct ax_archive_v2_open observed;
  if (!status)
    status = ax_archive_v2_open_decode(open, open_bytes, id, &observed);
  if (status)
    return status;
  int32_t selected = observed.selected_kind == 1 ? observed.long_result : observed.alias_result;
  return assess_fields(id, (const uint8_t*)identity + 112u, selected, s, 0);
}

int32_t ax_archive_binding_join_identity(const void* data, uint32_t bytes,
                                         struct ax_archive_v2_identity* identity,
                                         struct ax_archive_binding_join* output) {
  if (!data || !identity || !output)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  struct ax_archive_v2_identity id;
  int32_t status = ax_archive_v2_identity_decode(data, bytes, &id);
  if (status)
    return status;
  struct ax_archive_binding_join joined = {0};
  copy(joined.raw_sfn, (const uint8_t*)data + 112u, 32);
  if (id.sfn_slot && id.slot_count > 1) {
    joined.previous[0] = get32((const uint8_t*)data + 152);
    joined.previous[1] = get32((const uint8_t*)data + 156);
    joined.previous_index = get32((const uint8_t*)data + 144);
  }
  if (!identity_digest(&id, &joined, joined.identity_fingerprint))
    return AX_ARCHIVE_V2_E_FORMAT;
  joined.stage = 1;
  copy(identity, &id, sizeof id);
  copy(output, &joined, sizeof joined);
  return 0;
}
static int same_identity(const struct ax_archive_v2_identity* identity,
                         const struct ax_archive_binding_join* joined) {
  uint8_t fingerprint[32];
  return identity_digest(identity, joined, fingerprint) &&
         same(fingerprint, joined->identity_fingerprint, sizeof fingerprint);
}
int32_t ax_archive_binding_join_open(const void* data, uint32_t bytes,
                                     const struct ax_archive_v2_identity* identity,
                                     struct ax_archive_binding_join* joined) {
  if (!data || !identity || !joined)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  if (joined->stage != 1 || !same_identity(identity, joined))
    return AX_ARCHIVE_V2_E_BINDING;
  struct ax_archive_v2_open observed;
  int32_t status = ax_archive_v2_open_decode(data, bytes, identity, &observed);
  if (status)
    return status;
  struct ax_archive_binding_join next = *joined;
  next.selected = observed.selected_kind == 1 ? observed.long_result : observed.alias_result;
  digest(data, bytes, next.open_sha256);
  next.stage = 2;
  copy(joined, &next, sizeof next);
  return 0;
}
static int32_t encode(const void* identity, uint32_t identity_bytes, const void* open,
                      uint32_t open_bytes, const struct ax_archive_binding_snapshot* s,
                      void* output, uint32_t capacity, uint32_t* written,
                      const struct ax_archive_tree_scope* scope) {
  if (!written)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  *written = 0;
  if (!output || !identity || !open || !s)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  if (capacity < AX_ARCHIVE_BINDING_BYTES)
    return AX_ARCHIVE_V2_E_RANGE;
  struct ax_archive_v2_identity id;
  int32_t status;
  if (scope) {
    struct ax_archive_binding_join joined;
    struct ax_archive_v2_open observed;
    status = ax_archive_binding_join_identity(identity, identity_bytes, &id, &joined);
    if (!status)
      status = ax_archive_v2_open_decode(open, open_bytes, &id, &observed);
    if (!status &&
        (scope->first_cluster < 2 || !scope->depth || !scope->id ||
         scope->descriptor != s->directory || scope->descriptor < 2 || s->descriptor < 2 ||
         id.sfn_slot < 2 || id.slot_count < 2 || joined.previous_index != id.sfn_slot - 1))
      status = AX_ARCHIVE_V2_E_BINDING;
    if (!status)
      status =
          assess_fields(&id, (const uint8_t*)identity + 112,
                        observed.selected_kind == 1 ? observed.long_result : observed.alias_result,
                        s, joined.previous);
  } else
    status = assess(identity, identity_bytes, open, open_bytes, s, &id);
  if (status)
    return status;
  uint8_t data[AX_ARCHIVE_BINDING_BYTES] = {0};
  copy(data, scope ? "AXHNDL02" : "AXHNDL01", 8);
  const uint32_t fields[] = {sizeof data,
                             scope ? 2u : 1u,
                             AX_BOOT_REVISION,
                             id.ordinal,
                             (uint32_t)s->directory,
                             (uint32_t)s->descriptor,
                             s->table,
                             s->count,
                             s->address,
                             s->thread,
                             s->fs_pointer,
                             s->fs_magic,
                             s->fs_count,
                             s->fs_owner,
                             s->slot.index,
                             s->slot.token_low,
                             s->slot.token_high};
  for (uint32_t i = 0; i < sizeof fields / sizeof fields[0]; ++i)
    put32(data + 8u + i * 4u, fields[i]);
  copy(data + 80, s->slot.raw, 32);
  copy(data + 112, s->handle, 44);
  copy(data + 160, id.sha256, 32);
  digest(open, open_bytes, data + 192);
  copy(output, data, sizeof data);
  *written = sizeof data;
  return 0;
}
static int32_t decode_snapshot(const void* data, uint32_t bytes, int32_t directory,
                               struct ax_archive_binding_snapshot* output, uint32_t version) {
  if (!data || !output)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  if (bytes != AX_ARCHIVE_BINDING_BYTES)
    return AX_ARCHIVE_V2_E_RANGE;
  const uint8_t* p = data;
  if (!same(p, version == 2 ? "AXHNDL02" : "AXHNDL01", 8) || get32(p + 8) != bytes ||
      get32(p + 12) != version || get32(p + 16) != AX_BOOT_REVISION || directory < 0 ||
      get32(p + 24) != (uint32_t)directory || get32(p + 28) > 0x7fffffffu || get32(p + 76) ||
      get32(p + 156))
    return AX_ARCHIVE_V2_E_FORMAT;
  struct ax_archive_binding_snapshot s = {.directory = directory,
                                          .descriptor = (int32_t)get32(p + 28),
                                          .table = get32(p + 32),
                                          .count = get32(p + 36),
                                          .address = get32(p + 40),
                                          .thread = get32(p + 44),
                                          .fs_pointer = get32(p + 48),
                                          .fs_magic = get32(p + 52),
                                          .fs_count = get32(p + 56),
                                          .fs_owner = get32(p + 60),
                                          .slot = {.index = get32(p + 64),
                                                   .role = AX_ARCHIVE_V2_SFN,
                                                   .token_low = get32(p + 68),
                                                   .token_high = get32(p + 72)}};
  copy(s.slot.raw, p + 80, 32);
  copy(s.handle, p + 112, 44);
  copy(output, &s, sizeof s);
  return 0;
}
int32_t ax_archive_binding_decode(const void* data, uint32_t bytes, const void* identity,
                                  uint32_t identity_bytes, const void* open, uint32_t open_bytes,
                                  int32_t directory, struct ax_archive_binding_snapshot* output) {
  if (!identity || !open || !output)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  struct ax_archive_binding_snapshot s;
  int32_t status = decode_snapshot(data, bytes, directory, &s, 1);
  if (status)
    return status;
  const uint8_t* p = data;
  struct ax_archive_v2_identity id;
  status = assess(identity, identity_bytes, open, open_bytes, &s, &id);
  if (status)
    return status;
  uint8_t open_hash[32];
  digest(open, open_bytes, open_hash);
  if (!status && (get32(p + 20) != id.ordinal || !same(p + 160, id.sha256, 32) ||
                  !same(p + 192, open_hash, 32)))
    status = AX_ARCHIVE_V2_E_BINDING;
  if (!status)
    copy(output, &s, sizeof s);
  return status;
}
int32_t ax_archive_binding_decode_joined(const void* data, uint32_t bytes,
                                         const struct ax_archive_v2_identity* id,
                                         const struct ax_archive_binding_join* joined,
                                         int32_t directory,
                                         struct ax_archive_binding_snapshot* output) {
  if (!id || !joined || !output)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  if (joined->stage != 2 || !same_identity(id, joined))
    return AX_ARCHIVE_V2_E_BINDING;
  struct ax_archive_binding_snapshot s;
  int32_t status = decode_snapshot(data, bytes, directory, &s, 1);
  if (status)
    return status;
  const uint8_t* p = data;
  status = assess_fields(id, joined->raw_sfn, joined->selected, &s, 0);
  if (!status && (get32(p + 20) != id->ordinal || !same(p + 160, id->sha256, 32) ||
                  !same(p + 192, joined->open_sha256, 32)))
    status = AX_ARCHIVE_V2_E_BINDING;
  if (!status)
    copy(output, &s, sizeof s);
  return status;
}

int32_t ax_archive_binding_encode(const void* identity, uint32_t identity_bytes, const void* open,
                                  uint32_t open_bytes, const struct ax_archive_binding_snapshot* s,
                                  void* output, uint32_t capacity, uint32_t* written) {
  return encode(identity, identity_bytes, open, open_bytes, s, output, capacity, written, 0);
}
int32_t ax_archive_tree_binding_encode(const void* identity, uint32_t identity_bytes,
                                       const void* open, uint32_t open_bytes,
                                       const struct ax_archive_binding_snapshot* s,
                                       const struct ax_archive_tree_scope* scope, void* output,
                                       uint32_t capacity, uint32_t* written) {
  if (!scope) {
    if (written)
      *written = 0;
    return AX_ARCHIVE_V2_E_ARGUMENT;
  }
  return encode(identity, identity_bytes, open, open_bytes, s, output, capacity, written, scope);
}
int32_t ax_archive_tree_binding_decode_joined(const void* data, uint32_t bytes,
                                              const struct ax_archive_v2_identity* id,
                                              const struct ax_archive_binding_join* joined,
                                              const struct ax_archive_tree_scope* scope,
                                              struct ax_archive_binding_snapshot* output) {
  if (!id || !joined || !scope || !output)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  if (joined->stage != 2 || !same_identity(id, joined) || !scope->id || !scope->depth ||
      scope->first_cluster < 2 || scope->descriptor < 2 || id->sfn_slot < 2 || id->slot_count < 2 ||
      joined->previous_index != id->sfn_slot - 1)
    return AX_ARCHIVE_V2_E_BINDING;
  struct ax_archive_binding_snapshot s;
  int32_t status = decode_snapshot(data, bytes, scope->descriptor, &s, 2);
  if (status)
    return status;
  if (s.descriptor < 2)
    return AX_ARCHIVE_V2_E_BINDING;
  const uint8_t* p = data;
  status = assess_fields(id, joined->raw_sfn, joined->selected, &s, joined->previous);
  if (!status && (get32(p + 20) != id->ordinal || !same(p + 160, id->sha256, 32) ||
                  !same(p + 192, joined->open_sha256, 32)))
    status = AX_ARCHIVE_V2_E_BINDING;
  if (!status)
    copy(output, &s, sizeof s);
  return status;
}

int32_t ax_archive_binding_tree_locator_decode(const void* data, uint32_t bytes,
                                               struct ax_archive_binding_tree_locator* output) {
  if (!data || !output)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  struct ax_archive_v2_identity id;
  int32_t status = ax_archive_v2_identity_decode(data, bytes, &id);
  if (status)
    return status;
  if (id.sfn_slot < 2 || id.slot_count < 2)
    return AX_ARCHIVE_V2_E_BINDING;
  const uint8_t* p = (const uint8_t*)data + 144u;
  struct ax_archive_binding_tree_locator result = {0};
  result.slot.index = get32(p);
  result.slot.role = get32(p + 4);
  result.slot.token_low = get32(p + 8);
  result.slot.token_high = get32(p + 12);
  copy(result.slot.raw, p + 16, 32);
  copy(result.identity_sha256, id.sha256, 32);
  if (result.slot.index != id.sfn_slot - 1u ||
      (result.slot.role != AX_ARCHIVE_V2_LFN && result.slot.role != AX_ARCHIVE_V2_OUTER))
    return AX_ARCHIVE_V2_E_BINDING;
  copy(output, &result, sizeof result);
  return 0;
}
static int tree_locator_valid(const struct ax_archive_v2_identity* id,
                              const struct ax_archive_tree_scope* scope,
                              const struct ax_archive_binding_tree_locator* locator) {
  if (!id || !scope || !locator || !scope->depth || scope->depth > AX_ARCHIVE_TREE_MAX_DEPTH ||
      !scope->id || scope->first_cluster < 2 || scope->first_cluster >= 0x0ffffff0u ||
      scope->descriptor < 2 || scope->descriptor >= 8 || scope->snapshot.phase != 4 ||
      scope->snapshot.revision != AX_BOOT_REVISION || scope->snapshot.thread != 0xa3c4u ||
      scope->snapshot.fs_owner != scope->snapshot.thread ||
      scope->snapshot.first_cluster != scope->first_cluster ||
      scope->snapshot.parent_cluster != scope->parent_cluster || scope->snapshot.handle[0] != 1 ||
      (scope->snapshot.handle[1] & 0x80u) ||
      get32(scope->snapshot.handle + 4) != scope->first_cluster || scope->handle[0] != 1 ||
      (scope->handle[1] & 0x80u) || scope->handle[2] != 0x11u ||
      get32(scope->handle + 4) != scope->first_cluster || id->sfn_slot < 2 ||
      locator->slot.index != id->sfn_slot - 1u ||
      (locator->slot.role != AX_ARCHIVE_V2_LFN && locator->slot.role != AX_ARCHIVE_V2_OUTER) ||
      !(locator->slot.token_low | locator->slot.token_high) ||
      (locator->slot.token_low == id->token_low && locator->slot.token_high == id->token_high) ||
      (locator->slot.token_high & 0x80000000u) || !same(locator->identity_sha256, id->sha256, 32))
    return 0;
  return 1;
}
int32_t ax_archive_binding_encode_tree(const void* identity, uint32_t identity_bytes,
                                       const void* open, uint32_t open_bytes,
                                       const struct ax_archive_binding_snapshot* sample,
                                       const struct ax_archive_tree_scope* scope,
                                       const struct ax_archive_binding_tree_locator* locator,
                                       void* output, uint32_t capacity, uint32_t* written) {
  if (!written)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  *written = 0;
  struct ax_archive_v2_identity id;
  struct ax_archive_binding_tree_locator actual;
  int32_t status = ax_archive_v2_identity_decode(identity, identity_bytes, &id);
  if (!status)
    status = ax_archive_binding_tree_locator_decode(identity, identity_bytes, &actual);
  if (status)
    return status;
  if (!tree_locator_valid(&id, scope, locator) || !same(&actual, locator, sizeof actual))
    return AX_ARCHIVE_V2_E_BINDING;
  return ax_archive_tree_binding_encode(identity, identity_bytes, open, open_bytes, sample, scope,
                                        output, capacity, written);
}
int32_t ax_archive_binding_decode_joined_tree(const void* data, uint32_t bytes,
                                              const struct ax_archive_v2_identity* id,
                                              const struct ax_archive_binding_join* joined,
                                              const struct ax_archive_tree_scope* scope,
                                              const struct ax_archive_binding_tree_locator* locator,
                                              struct ax_archive_binding_snapshot* output) {
  if (!joined || !tree_locator_valid(id, scope, locator) ||
      joined->previous_index != locator->slot.index ||
      joined->previous[0] != locator->slot.token_low ||
      joined->previous[1] != locator->slot.token_high)
    return AX_ARCHIVE_V2_E_BINDING;
  return ax_archive_tree_binding_decode_joined(data, bytes, id, joined, scope, output);
}
