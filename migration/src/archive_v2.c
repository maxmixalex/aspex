#include "ax_archive_v2.h"
#include "aspex_boot.h"
#include "ax_sha256.h"
#if defined(ASPEX_MAINTENANCE_MODULE)
#include "maintenance_imports.h"
#endif

static uint32_t get32(const uint8_t* p) {
  return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}
static uint32_t get16(const uint8_t* p) {
  return (uint32_t)p[0] | (uint32_t)p[1] << 8;
}
static int32_t signed32(uint32_t value) {
  return value <= 0x7fffffffu ? (int32_t)value : -1 - (int32_t)(0xffffffffu - value);
}
static void put32(uint8_t* p, uint32_t value) {
  for (uint32_t i = 0; i < 4; ++i)
    p[i] = (uint8_t)(value >> (8u * i));
}
static void copy(void* destination, const void* source, uint32_t bytes) {
  uint8_t* out = destination;
  const uint8_t* in = source;
  for (uint32_t i = 0; i < bytes; ++i)
    out[i] = in[i];
}
static void zero(void* destination, uint32_t bytes) {
  uint8_t* out = destination;
  for (uint32_t i = 0; i < bytes; ++i)
    out[i] = 0;
}
static int same(const void* left, const void* right, uint32_t bytes) {
  const uint8_t *a = left, *b = right;
  for (uint32_t i = 0; i < bytes; ++i)
    if (a[i] != b[i])
      return 0;
  return 1;
}
static int empty(const uint8_t* p, uint32_t bytes) {
  for (uint32_t i = 0; i < bytes; ++i)
    if (p[i])
      return 0;
  return 1;
}
static void digest(const void* data, uint32_t bytes, uint8_t output[32]) {
  struct ax_sha256 hash;
  ax_sha256_begin(&hash);
  ax_sha256_update(&hash, data, bytes);
  ax_sha256_end(&hash, output);
}
int ax_archive_v2_component(const void* data, uint32_t bytes) {
  if (!data || !bytes || bytes > 510u || (bytes & 1u))
    return 0;
  const uint8_t* p = data;
  if ((bytes == 2u && get16(p) == '.') || (bytes == 4u && get16(p) == '.' && get16(p + 2) == '.'))
    return 0;
  uint32_t last = get16(p + bytes - 2);
  if (last == ' ' || last == '.')
    return 0;
  for (uint32_t i = 0; i < bytes; i += 2) {
    uint32_t unit = get16(p + i);
    if (unit < 32u || unit == 0xffffu || unit == '"' || unit == '*' || unit == '/' || unit == ':' ||
        unit == '<' || unit == '>' || unit == '?' || unit == '\\' || unit == '|')
      return 0;
  }
  return 1;
}
uint8_t ax_archive_v2_lfn_checksum(const uint8_t raw_sfn[32]) {
  uint32_t result = 0;
  if (!raw_sfn)
    return 0;
  for (uint32_t i = 0; i < 11; ++i)
    result = (((result & 1u) << 7) + (result >> 1) + raw_sfn[i]) & 255u;
  return (uint8_t)result;
}
static int32_t alias_kind(const uint8_t raw[32], uint8_t alias[30], uint32_t* bytes,
                          uint32_t directory) {
  if (!raw || !alias || !bytes)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  if (!raw[0] || raw[0] == 0xe5u || (raw[11] & 0x08u) || !!(raw[11] & 0x10u) != directory ||
      (directory &&
       ((raw[11] & 0xc0u) || get32(raw + 28) || ((get16(raw + 20) << 16) | get16(raw + 26)) < 2u ||
        ((get16(raw + 20) << 16) | get16(raw + 26)) >= 0x0ffffff0u)))
    return AX_ARCHIVE_V2_E_FORMAT;
  uint32_t base = 8, extension = 3;
  while (base && raw[base - 1] == ' ')
    --base;
  while (extension && raw[8 + extension - 1] == ' ')
    --extension;
  if (!base)
    return AX_ARCHIVE_V2_E_FORMAT;
  uint8_t candidate[30];
  zero(candidate, sizeof candidate);
  uint32_t used = 0;
  for (uint32_t i = 0; i < base; ++i) {
    if (raw[i] == ' ')
      return AX_ARCHIVE_V2_E_FORMAT;
    candidate[used] = i == 0 && raw[0] == 5u ? 0xe5u : raw[i];
    used += 2;
  }
  if (extension) {
    candidate[used] = '.';
    used += 2;
    for (uint32_t i = 0; i < extension; ++i) {
      if (raw[8 + i] == ' ')
        return AX_ARCHIVE_V2_E_FORMAT;
      candidate[used] = raw[8 + i];
      used += 2;
    }
  }
  if (!ax_archive_v2_component(candidate, used))
    return AX_ARCHIVE_V2_E_FORMAT;
  copy(alias, candidate, sizeof candidate);
  *bytes = used;
  return AX_ARCHIVE_V2_OK;
}
int32_t ax_archive_v2_alias(const uint8_t raw[32], uint8_t alias[30], uint32_t* bytes) {
  return alias_kind(raw, alias, bytes, 0);
}
static void unresolved(struct ax_archive_v2_names* names, uint32_t reason) {
  names->chain_status = AX_ARCHIVE_V2_UNRESOLVED_LFN;
  names->reason = reason;
  names->long_bytes = 0;
  zero(names->long_name, sizeof names->long_name);
}
static int32_t classify_kind(const uint8_t sfn[32], const uint8_t* const* lfn, uint32_t count,
                             struct ax_archive_v2_names* output, uint32_t directory) {
  if (!sfn || !output || (count && !lfn))
    return AX_ARCHIVE_V2_E_ARGUMENT;
  if (count > AX_ARCHIVE_V2_MAX_LFN_SLOTS)
    return AX_ARCHIVE_V2_E_RANGE;
  for (uint32_t i = 0; i < count; ++i)
    if (!lfn[i])
      return AX_ARCHIVE_V2_E_ARGUMENT;
  struct ax_archive_v2_names names;
  zero(&names, sizeof names);
  int32_t status = alias_kind(sfn, names.alias_name, &names.alias_bytes, directory);
  if (status)
    return status;
  names.chain_status = AX_ARCHIVE_V2_SFN_ONLY;
  names.reason = AX_ARCHIVE_V2_NAME_SFN;
  if (!count) {
    copy(output, &names, sizeof names);
    return AX_ARCHIVE_V2_OK;
  }
  uint8_t checksum = ax_archive_v2_lfn_checksum(sfn);
  for (uint32_t i = 0; i < count; ++i) {
    const uint8_t* p = lfn[i];
    uint32_t ordinal = i + 1u + (i + 1u == count ? 0x40u : 0u);
    if (p[0] != ordinal || p[11] != 15u || p[12] || p[13] != checksum || get16(p + 26)) {
      unresolved(&names, AX_ARCHIVE_V2_NAME_HEADER);
      copy(output, &names, sizeof names);
      return AX_ARCHIVE_V2_OK;
    }
  }
  static const uint8_t offsets[13] = {1, 3, 5, 7, 9, 14, 16, 18, 20, 22, 24, 28, 30};
  uint32_t units = 0, ended = 0, padding_error = 0, embedded_padding = 0;
  for (uint32_t i = 0; i < count; ++i)
    for (uint32_t j = 0; j < 13; ++j) {
      const uint8_t* p = lfn[i] + offsets[j];
      uint32_t value = get16(p);
      if (ended) {
        if (value != 0xffffu)
          padding_error = 1;
      } else if (!value) {
        ended = 1;
      } else {
        if (value == 0xffffu)
          embedded_padding = 1;
        if (units < 255u) {
          names.long_name[units * 2u] = p[0];
          names.long_name[units * 2u + 1u] = p[1];
        }
        ++units;
      }
    }
  if (padding_error)
    unresolved(&names, AX_ARCHIVE_V2_NAME_PADDING);
  else if (!units || units > 255u || embedded_padding)
    unresolved(&names, AX_ARCHIVE_V2_NAME_LENGTH);
  else if (units <= (count - 1u) * 13u || units > count * 13u)
    unresolved(&names, AX_ARCHIVE_V2_NAME_REDUNDANT);
  else if (!ax_archive_v2_component(names.long_name, units * 2u))
    unresolved(&names, AX_ARCHIVE_V2_NAME_COMPONENT);
  else {
    names.chain_status = AX_ARCHIVE_V2_VALID_LFN;
    names.reason = AX_ARCHIVE_V2_NAME_VALID;
    names.long_bytes = units * 2u;
  }
  copy(output, &names, sizeof names);
  return AX_ARCHIVE_V2_OK;
}
int32_t ax_archive_v2_classify(const uint8_t sfn[32], const uint8_t* const* lfn, uint32_t count,
                               struct ax_archive_v2_names* output) {
  return classify_kind(sfn, lfn, count, output, 0);
}
int32_t ax_archive_directory_classify(const uint8_t sfn[32], const uint8_t* const* lfn,
                                      uint32_t count, struct ax_archive_v2_names* output) {
  return classify_kind(sfn, lfn, count, output, 1);
}
static int32_t identity_decode_kind(const void* data, uint32_t bytes,
                                    struct ax_archive_v2_identity* output, uint32_t directory) {
  if (!data || !output)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  if (bytes < 144u || bytes > AX_ARCHIVE_V2_MAX_IDENTITY)
    return AX_ARCHIVE_V2_E_RANGE;
  const uint8_t *p = data, *entry = p + 32;
  uint32_t ordinal = get32(p + 8), slot = get32(p + 16), count = get32(p + 20);
  uint32_t boundary = get32(p + 80);
  if (!same(p, "AXI2", 4) || get32(p + 4) != bytes || get32(p + 12) ||
      ordinal >= AX_ARCHIVE_V2_MAX_FILES || slot > AX_ARCHIVE_V2_MAX_SLOT || !count ||
      count > AX_ARCHIVE_V2_MAX_SLOTS || bytes != 96u + count * 48u || get32(p + 24) != 3u ||
      get32(p + 76) != 1u || !empty(p + 84, 12) || get32(entry + 12) != slot + 1u ||
      get32(entry + 4) > AX_ARCHIVE_V2_MAX_FILE_BYTES)
    return AX_ARCHIVE_V2_E_FORMAT;
  for (uint32_t i = 0; i < count; ++i) {
    const uint8_t* record = p + 96u + i * 48u;
    if (i > slot || get32(record) != slot - i || (get32(record + 12) & 0x80000000u))
      return AX_ARCHIVE_V2_E_FORMAT;
  }
  const uint8_t *first = p + 96, *raw = first + 16;
  if (get32(first + 4) != AX_ARCHIVE_V2_SFN || !(get32(first + 8) | get32(first + 12)) ||
      !same(first + 8, entry + 32, 8) || raw[11] != entry[0] || get32(raw + 28) != get32(entry + 4))
    return AX_ARCHIVE_V2_E_BINDING;
  uint32_t lfn_count;
  const uint8_t* last = p + 96u + (count - 1u) * 48u;
  if (boundary == AX_ARCHIVE_V2_DIRECTORY_START) {
    if (get32(last))
      return AX_ARCHIVE_V2_E_FORMAT;
    lfn_count = count - 1u;
  } else if (boundary == AX_ARCHIVE_V2_OUTER_BOUNDARY) {
    if (count < 2u || get32(last + 4) != AX_ARCHIVE_V2_OUTER || last[27] == 15u)
      return AX_ARCHIVE_V2_E_FORMAT;
    lfn_count = count - 2u;
  } else {
    return AX_ARCHIVE_V2_E_FORMAT;
  }
  if (lfn_count > AX_ARCHIVE_V2_MAX_LFN_SLOTS)
    return AX_ARCHIVE_V2_E_RANGE;
  const uint8_t* lfn[AX_ARCHIVE_V2_MAX_LFN_SLOTS];
  for (uint32_t i = 0; i < lfn_count; ++i) {
    const uint8_t* record = p + 144u + i * 48u;
    if (get32(record + 4) != AX_ARCHIVE_V2_LFN || record[27] != 15u)
      return AX_ARCHIVE_V2_E_FORMAT;
    lfn[i] = record + 16;
  }
  struct ax_archive_v2_names names;
  int32_t status = classify_kind(raw, lfn, lfn_count, &names, directory);
  if (status)
    return status;
  uint8_t alias[16];
  zero(alias, sizeof alias);
  for (uint32_t i = 0; i < names.alias_bytes / 2u; ++i)
    alias[i] = names.alias_name[i * 2u];
  if (!same(entry + 16, alias, sizeof alias) || get32(p + 28) != names.chain_status ||
      get32(p + 72) != names.long_bytes / 2u)
    return AX_ARCHIVE_V2_E_BINDING;
  struct ax_archive_v2_identity result;
  zero(&result, sizeof result);
  result.ordinal = ordinal;
  result.size = get32(entry + 4);
  result.attributes = entry[0];
  result.sfn_slot = slot;
  result.slot_count = count;
  result.boundary_kind = boundary;
  result.chain_status = names.chain_status;
  result.token_low = get32(first + 8);
  result.token_high = get32(first + 12);
  result.long_bytes = names.long_bytes;
  result.alias_bytes = names.alias_bytes;
  result.lfn_reason = names.reason;
  digest(data, bytes, result.sha256);
  copy(result.long_name, names.long_name, sizeof result.long_name);
  copy(result.alias_name, names.alias_name, sizeof result.alias_name);
  copy(output, &result, sizeof result);
  return AX_ARCHIVE_V2_OK;
}
int32_t ax_archive_v2_identity_decode(const void* data, uint32_t bytes,
                                      struct ax_archive_v2_identity* output) {
  return identity_decode_kind(data, bytes, output, 0);
}
int32_t ax_archive_directory_identity_decode(const void* data, uint32_t bytes,
                                             struct ax_archive_v2_identity* output) {
  return identity_decode_kind(data, bytes, output, 1);
}
/* Dependent records take a previously decoded identity. Check every bound again
 * before using its owned arrays, without pretending to recreate its raw proof. */
static int identity_bounds(const struct ax_archive_v2_identity* id) {
  return id && id->ordinal < AX_ARCHIVE_V2_MAX_FILES && id->size <= AX_ARCHIVE_V2_MAX_FILE_BYTES &&
         id->attributes <= 255u && !(id->attributes & 0x18u) &&
         id->sfn_slot <= AX_ARCHIVE_V2_MAX_SLOT && id->slot_count &&
         id->slot_count <= AX_ARCHIVE_V2_MAX_SLOTS &&
         (id->boundary_kind == 1u || id->boundary_kind == 2u) &&
         (id->token_low || id->token_high) && !(id->token_high & 0x80000000u) &&
         id->chain_status >= 1u && id->chain_status <= 3u && id->alias_bytes <= 30u &&
         ax_archive_v2_component(id->alias_name, id->alias_bytes) &&
         (id->chain_status == AX_ARCHIVE_V2_VALID_LFN
              ? ax_archive_v2_component(id->long_name, id->long_bytes)
              : !id->long_bytes);
}
int32_t ax_archive_v2_open_decode(const void* data, uint32_t bytes,
                                  const struct ax_archive_v2_identity* id,
                                  struct ax_archive_v2_open* output) {
  if (!data || !output || !identity_bounds(id))
    return AX_ARCHIVE_V2_E_ARGUMENT;
  if (bytes < 80u || bytes > AX_ARCHIVE_V2_MAX_OPEN)
    return AX_ARCHIVE_V2_E_RANGE;
  const uint8_t* p = data;
  uint32_t long_bytes = get32(p + 60), alias_bytes = get32(p + 64);
  uint32_t selected_bytes = get32(p + 68);
  if (!same(p, "AXO2", 4) || get32(p + 4) != bytes || !same(p + 8, id->sha256, 32) ||
      get32(p + 40) > 1u || get32(p + 48) > 1u || long_bytes > 510u || !alias_bytes ||
      alias_bytes > 30u || !selected_bytes || selected_bytes > 510u ||
      ((long_bytes | alias_bytes | selected_bytes) & 1u) ||
      bytes != 80u + long_bytes + alias_bytes + selected_bytes || get32(p + 72) != 1u ||
      get32(p + 76))
    return AX_ARCHIVE_V2_E_FORMAT;
  const uint8_t *long_name = p + 80, *alias_name = long_name + long_bytes;
  const uint8_t* selected = alias_name + alias_bytes;
  if (long_bytes != id->long_bytes || alias_bytes != id->alias_bytes ||
      !same(long_name, id->long_name, long_bytes) || !same(alias_name, id->alias_name, alias_bytes))
    return AX_ARCHIVE_V2_E_BINDING;
  struct ax_archive_v2_open result = {.long_attempted = get32(p + 40),
                                      .long_result = signed32(get32(p + 44)),
                                      .alias_attempted = get32(p + 48),
                                      .alias_result = signed32(get32(p + 52)),
                                      .selected_kind = get32(p + 56)};
  uint32_t alias_expected;
  if (id->chain_status == AX_ARCHIVE_V2_VALID_LFN) {
    if (!result.long_attempted)
      return AX_ARCHIVE_V2_E_FORMAT;
    if (result.long_result >= 0) {
      alias_expected = 0;
    } else if ((uint32_t)result.long_result == AX_ARCHIVE_V2_NOT_FOUND) {
      alias_expected = 1;
    } else {
      return AX_ARCHIVE_V2_E_FORMAT;
    }
  } else {
    if (result.long_attempted || result.long_result)
      return AX_ARCHIVE_V2_E_FORMAT;
    alias_expected = 1;
  }
  if (alias_expected) {
    if (result.alias_attempted != 1u || result.alias_result < 0 || result.selected_kind != 2u ||
        selected_bytes != alias_bytes || !same(selected, alias_name, alias_bytes))
      return AX_ARCHIVE_V2_E_BINDING;
  } else if (result.alias_attempted || result.alias_result || result.selected_kind != 1u ||
             selected_bytes != long_bytes || !same(selected, long_name, long_bytes)) {
    return AX_ARCHIVE_V2_E_BINDING;
  }
  copy(output, &result, sizeof result);
  return AX_ARCHIVE_V2_OK;
}
int32_t ax_archive_v2_scope_decode(const void* data, uint32_t bytes,
                                   struct ax_archive_v2_scope* output) {
  if (!data || !output)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  if (bytes != AX_ARCHIVE_V2_SCOPE_BYTES)
    return AX_ARCHIVE_V2_E_RANGE;
  const uint8_t* p = data;
  if (!same(p, "AXD2", 4) || get32(p + 4) != 67u || get32(p + 8) || get32(p + 12) != 1u ||
      get32(p + 16) != AX_BOOT_REVISION || get32(p + 20) != 3u || (get32(p + 24) & 0x80000000u) ||
      get32(p + 28) != 1u || get32(p + 32) != 1u || get32(p + 36) != 1u || !empty(p + 40, 24) ||
      !same(p + 64, "*.*", 3))
    return AX_ARCHIVE_V2_E_FORMAT;
  struct ax_archive_v2_scope result;
  result.descriptor = (int32_t)get32(p + 24);
  digest(data, bytes, result.sha256);
  copy(output, &result, sizeof result);
  return AX_ARCHIVE_V2_OK;
}
int32_t ax_archive_v2_end_decode(const void* data, uint32_t bytes,
                                 const struct ax_archive_v2_scope* scope, uint32_t count,
                                 uint32_t last_slot) {
  if (!data || !scope || scope->descriptor < 0)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  if (bytes != AX_ARCHIVE_V2_END_BYTES || count > AX_ARCHIVE_V2_MAX_FILES ||
      last_slot > AX_ARCHIVE_V2_MAX_SLOT)
    return AX_ARCHIVE_V2_E_RANGE;
  const uint8_t* p = data;
  if (!same(p, "AXE2", 4) || get32(p + 4) != 80u || get32(p + 8) || get32(p + 12) != count ||
      get32(p + 16) != last_slot || get32(p + 20) != AX_ARCHIVE_V2_DIRECTORY_END || get32(p + 24) ||
      get32(p + 28) != 1u || !same(p + 32, scope->sha256, 32) || get32(p + 64) != 1u ||
      !empty(p + 68, 12))
    return AX_ARCHIVE_V2_E_BINDING;
  return AX_ARCHIVE_V2_OK;
}
int32_t ax_archive_v2_seal_decode(const void* data, uint32_t bytes,
                                  const struct ax_archive_v2_identity* id, uint32_t content_bytes,
                                  uint32_t content_crc, uint32_t excluded) {
  if (!data || !identity_bounds(id) || excluded > 1u)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  if (bytes != AX_ARCHIVE_V2_SEAL_BYTES)
    return AX_ARCHIVE_V2_E_RANGE;
  const uint8_t* p = data;
  if (!same(p, id->sha256, 32) || get32(p + 32) != content_bytes || get32(p + 36) != content_crc ||
      !empty(p + 40, 12) || get32(p + 52) != id->slot_count || get32(p + 56) != 1u ||
      get32(p + 60) != (excluded ? 12u : 7u) ||
      (excluded ? (content_bytes || content_crc) : content_bytes != id->size))
    return AX_ARCHIVE_V2_E_BINDING;
  return AX_ARCHIVE_V2_OK;
}
static int32_t encode_arguments(void* output, uint32_t capacity, uint32_t* written,
                                uint32_t needed) {
  if (!written)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  *written = 0;
  if (!output)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  return capacity < needed ? AX_ARCHIVE_V2_E_RANGE : AX_ARCHIVE_V2_OK;
}
static int32_t publish(void* output, const uint8_t* scratch, uint32_t bytes, uint32_t* written,
                       int32_t status) {
  if (status)
    return status;
  copy(output, scratch, bytes);
  *written = bytes;
  return AX_ARCHIVE_V2_OK;
}
static int32_t identity_encode_kind(uint32_t ordinal, const uint8_t entry[40],
                                    const struct ax_archive_v2_slot* slots, uint32_t count,
                                    uint32_t boundary, void* output, uint32_t capacity,
                                    uint32_t* written, uint32_t directory) {
  int32_t status = encode_arguments(output, capacity, written, 0);
  if (status)
    return status;
  if (!entry || !slots)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  if (!count || count > AX_ARCHIVE_V2_MAX_SLOTS)
    return AX_ARCHIVE_V2_E_RANGE;
  uint32_t bytes = 96u + count * 48u;
  if (capacity < bytes)
    return AX_ARCHIVE_V2_E_RANGE;
  uint32_t lfn_count;
  if (boundary == AX_ARCHIVE_V2_DIRECTORY_START) {
    lfn_count = count - 1u;
  } else if (boundary == AX_ARCHIVE_V2_OUTER_BOUNDARY && count >= 2u) {
    lfn_count = count - 2u;
  } else {
    return AX_ARCHIVE_V2_E_FORMAT;
  }
  if (lfn_count > AX_ARCHIVE_V2_MAX_LFN_SLOTS)
    return AX_ARCHIVE_V2_E_RANGE;
  const uint8_t* lfn[AX_ARCHIVE_V2_MAX_LFN_SLOTS];
  for (uint32_t i = 0; i < lfn_count; ++i)
    lfn[i] = slots[i + 1u].raw;
  struct ax_archive_v2_names names;
  status = classify_kind(slots[0].raw, lfn, lfn_count, &names, directory);
  if (status)
    return status;
  uint8_t scratch[AX_ARCHIVE_V2_MAX_IDENTITY];
  zero(scratch, sizeof scratch);
  copy(scratch, "AXI2", 4);
  put32(scratch + 4, bytes);
  put32(scratch + 8, ordinal);
  put32(scratch + 16, slots[0].index);
  put32(scratch + 20, count);
  put32(scratch + 24, 3);
  put32(scratch + 28, names.chain_status);
  copy(scratch + 32, entry, 40);
  put32(scratch + 72, names.long_bytes / 2u);
  put32(scratch + 76, 1);
  put32(scratch + 80, boundary);
  for (uint32_t i = 0; i < count; ++i) {
    uint8_t* p = scratch + 96u + 48u * i;
    put32(p, slots[i].index);
    put32(p + 4, slots[i].role);
    put32(p + 8, slots[i].token_low);
    put32(p + 12, slots[i].token_high);
    copy(p + 16, slots[i].raw, 32);
  }
  struct ax_archive_v2_identity checked;
  status = identity_decode_kind(scratch, bytes, &checked, directory);
  return publish(output, scratch, bytes, written, status);
}
int32_t ax_archive_v2_identity_encode(uint32_t ordinal, const uint8_t entry[40],
                                      const struct ax_archive_v2_slot* slots, uint32_t count,
                                      uint32_t boundary, void* output, uint32_t capacity,
                                      uint32_t* written) {
  return identity_encode_kind(ordinal, entry, slots, count, boundary, output, capacity, written, 0);
}
int32_t ax_archive_directory_identity_encode(uint32_t ordinal, const uint8_t entry[40],
                                             const struct ax_archive_v2_slot* slots, uint32_t count,
                                             uint32_t boundary, void* output, uint32_t capacity,
                                             uint32_t* written) {
  return identity_encode_kind(ordinal, entry, slots, count, boundary, output, capacity, written, 1);
}
int32_t ax_archive_v2_open_encode(const struct ax_archive_v2_identity* id,
                                  const struct ax_archive_v2_open* observed, void* output,
                                  uint32_t capacity, uint32_t* written) {
  int32_t status = encode_arguments(output, capacity, written, 0);
  if (status)
    return status;
  if (!identity_bounds(id) || !observed)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  if (observed->selected_kind != 1u && observed->selected_kind != 2u)
    return AX_ARCHIVE_V2_E_FORMAT;
  uint32_t selected_bytes = observed->selected_kind == 1u ? id->long_bytes : id->alias_bytes;
  uint32_t bytes = 80u + id->long_bytes + id->alias_bytes + selected_bytes;
  if (capacity < bytes)
    return AX_ARCHIVE_V2_E_RANGE;
  uint8_t scratch[AX_ARCHIVE_V2_MAX_OPEN];
  zero(scratch, sizeof scratch);
  copy(scratch, "AXO2", 4);
  put32(scratch + 4, bytes);
  copy(scratch + 8, id->sha256, 32);
  put32(scratch + 40, observed->long_attempted);
  put32(scratch + 44, (uint32_t)observed->long_result);
  put32(scratch + 48, observed->alias_attempted);
  put32(scratch + 52, (uint32_t)observed->alias_result);
  put32(scratch + 56, observed->selected_kind);
  put32(scratch + 60, id->long_bytes);
  put32(scratch + 64, id->alias_bytes);
  put32(scratch + 68, selected_bytes);
  put32(scratch + 72, 1);
  copy(scratch + 80, id->long_name, id->long_bytes);
  copy(scratch + 80u + id->long_bytes, id->alias_name, id->alias_bytes);
  copy(scratch + 80u + id->long_bytes + id->alias_bytes,
       observed->selected_kind == 1u ? id->long_name : id->alias_name, selected_bytes);
  struct ax_archive_v2_open checked;
  status = ax_archive_v2_open_decode(scratch, bytes, id, &checked);
  return publish(output, scratch, bytes, written, status);
}
int32_t ax_archive_v2_scope_encode(int32_t descriptor, void* output, uint32_t capacity,
                                   uint32_t* written) {
  int32_t status = encode_arguments(output, capacity, written, AX_ARCHIVE_V2_SCOPE_BYTES);
  if (status)
    return status;
  uint8_t scratch[AX_ARCHIVE_V2_SCOPE_BYTES];
  zero(scratch, sizeof scratch);
  copy(scratch, "AXD2", 4);
  put32(scratch + 4, sizeof scratch);
  put32(scratch + 12, 1);
  put32(scratch + 16, AX_BOOT_REVISION);
  put32(scratch + 20, 3);
  put32(scratch + 24, (uint32_t)descriptor);
  put32(scratch + 28, 1);
  put32(scratch + 32, 1);
  put32(scratch + 36, 1);
  copy(scratch + 64, "*.*", 3);
  struct ax_archive_v2_scope checked;
  status = ax_archive_v2_scope_decode(scratch, sizeof scratch, &checked);
  return publish(output, scratch, sizeof scratch, written, status);
}
int32_t ax_archive_v2_end_encode(const struct ax_archive_v2_scope* scope, uint32_t count,
                                 uint32_t last_slot, void* output, uint32_t capacity,
                                 uint32_t* written) {
  int32_t status = encode_arguments(output, capacity, written, AX_ARCHIVE_V2_END_BYTES);
  if (status)
    return status;
  if (!scope)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  uint8_t scratch[AX_ARCHIVE_V2_END_BYTES];
  zero(scratch, sizeof scratch);
  copy(scratch, "AXE2", 4);
  put32(scratch + 4, sizeof scratch);
  put32(scratch + 12, count);
  put32(scratch + 16, last_slot);
  put32(scratch + 20, AX_ARCHIVE_V2_DIRECTORY_END);
  put32(scratch + 28, 1);
  copy(scratch + 32, scope->sha256, 32);
  put32(scratch + 64, 1);
  status = ax_archive_v2_end_decode(scratch, sizeof scratch, scope, count, last_slot);
  return publish(output, scratch, sizeof scratch, written, status);
}
int32_t ax_archive_v2_seal_encode(const struct ax_archive_v2_identity* id, uint32_t content_bytes,
                                  uint32_t content_crc, uint32_t excluded, void* output,
                                  uint32_t capacity, uint32_t* written) {
  int32_t status = encode_arguments(output, capacity, written, AX_ARCHIVE_V2_SEAL_BYTES);
  if (status)
    return status;
  if (!identity_bounds(id))
    return AX_ARCHIVE_V2_E_ARGUMENT;
  uint8_t scratch[AX_ARCHIVE_V2_SEAL_BYTES];
  zero(scratch, sizeof scratch);
  copy(scratch, id->sha256, 32);
  put32(scratch + 32, content_bytes);
  put32(scratch + 36, content_crc);
  put32(scratch + 52, id->slot_count);
  put32(scratch + 56, 1);
  put32(scratch + 60, excluded ? 12u : 7u);
  status =
      ax_archive_v2_seal_decode(scratch, sizeof scratch, id, content_bytes, content_crc, excluded);
  return publish(output, scratch, sizeof scratch, written, status);
}
