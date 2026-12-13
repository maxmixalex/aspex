#include "ax_finalizer_admission.h"
#include "ax_sha256.h"
#include "aspex_boot.h"
#include <stdint.h>

static const uint8_t bindings[AX_FINALIZER_ADMISSION_SEGMENTS] = {0, 1, 2, 3, 4, 5, 7, 8, 9};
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
static int zero(const uint8_t* p, uint32_t n) {
  while (n--)
    if (*p++)
      return 0;
  return 1;
}
static int range(const void* p, size_t n) {
  return p && n && (uintptr_t)p <= UINTPTR_MAX - n;
}
static int overlap(const void* a, size_t an, const void* b, size_t bn) {
  if (!range(a, an) || !range(b, bn))
    return 1;
  return (uintptr_t)a < (uintptr_t)b + bn && (uintptr_t)b < (uintptr_t)a + an;
}
int ax_finalizer_admission_overlap(const struct ax_finalizer_admission* a, const void* p,
                                   size_t n) {
  return !range(a, sizeof *a) || overlap(a, sizeof *a, p, n) ||
         overlap(a->package, a->stored_package_bytes, p, n) || !a->image_bytes ||
         a->image_bytes > a->live_bytes || overlap(a->live_image, a->image_bytes, p, n);
}
static void hash(const uint8_t* p, uint32_t n, uint8_t out[32]) {
  struct ax_sha256 s;
  ax_sha256_begin(&s);
  ax_sha256_update(&s, p, n);
  ax_sha256_end(&s, out);
}
/* The wire header retains canonical offsets. Only the image payload in the
 * FINALIZER_IMAGE segment is absent from the physical resident package. */
static const uint8_t* stored(const struct ax_finalizer_admission* a, uint32_t offset,
                             uint32_t bytes) {
  uint32_t hole = word(a->package + 680u) + 64u;
  if (offset > a->package_bytes || bytes > a->package_bytes - offset)
    return 0;
  if (offset >= hole) {
    if (offset - hole < a->image_bytes)
      return 0;
    offset -= a->image_bytes;
  } else if (bytes > hole - offset)
    return 0;
  if (offset > a->stored_package_bytes || bytes > a->stored_package_bytes - offset)
    return 0;
  return a->package + offset;
}
static uint32_t crc_update(uint32_t crc, const uint8_t* p, uint32_t n) {
  while (n--) {
    crc ^= *p++;
    for (uint32_t bit = 0; bit < 8u; ++bit)
      crc = (crc >> 1) ^ (0xedb88320u & (0u - (crc & 1u)));
  }
  return crc;
}
static void append(struct ax_sha256* whole, const uint8_t* p, uint32_t bytes) {
  if (whole)
    ax_sha256_update(whole, p, bytes);
}
static int32_t image(const struct ax_finalizer_admission* a, const uint8_t* p, uint32_t n,
                     uint8_t digest[32], struct ax_sha256* whole) {
  if (n < 64u || word(p) != 0x54525841u || word(p + 4) != 1u || word(p + 8) != 64u ||
      word(p + 12) != AX_BOOT_REVISION || !word(p + 16) || word(p + 36) != n || !zero(p + 44, 20))
    return AX_REMOVAL_E_FORMAT;
  uint32_t bytes = word(p + 20), bss = word(p + 24), entry = word(p + 28);
  uint32_t count = word(p + 32);
  if (bytes != a->image_bytes || bytes < 4u || (bytes & 3u) || (bss & 3u) ||
      bytes > a->live_bytes || bss != a->live_bytes - bytes || entry != 0u || bytes > n - 64u ||
      count != (n - 64u - bytes) / 4u || (n - 64u - bytes) % 4u)
    return AX_REMOVAL_E_RANGE;
  /* No mutable initialized data is admitted by the component builder. BSS is
   * outside this stream; relocation targets may still refer into that BSS. */
  uintptr_t base = (uintptr_t)a->live_image;
  if ((base & 7u) || (count && base > UINT32_MAX - a->live_bytes))
    return AX_REMOVAL_E_RANGE;
  const uint8_t* relocations = p + 64u;
  for (uint32_t i = 0; i < count; ++i) {
    uint32_t site = word(relocations + 4u * i);
    if ((site & 3u) || site > bytes - 4u || (i && site <= word(relocations + 4u * (i - 1u))))
      return AX_REMOVAL_E_FORMAT;
  }
  struct ax_sha256 code;
  ax_sha256_begin(&code);
  ax_sha256_update(&code, p, 64u);
  append(whole, p, 64u);
  uint8_t block[64] = {0};
  uint32_t crc = crc_update(~0u, p, 40u);
  crc = crc_update(crc, block, 4u);
  crc = crc_update(crc, p + 44u, 20u);
  uint32_t relocation = 0, used = 0;
  for (uint32_t at = 0; at < bytes; at += 4u) {
    uint32_t value = word(a->live_image + at);
    if (relocation < count && word(relocations + 4u * relocation) == at) {
      if (value < base || ((value - (uint32_t)base) & ~1u) >= a->live_bytes)
        return AX_REMOVAL_E_RANGE;
      value -= (uint32_t)base;
      ++relocation;
    }
    for (uint32_t j = 0; j < 4u; ++j)
      block[used++] = (uint8_t)(value >> (8u * j));
    if (used == sizeof block || at == bytes - 4u) {
      ax_sha256_update(&code, block, used);
      append(whole, block, used);
      crc = crc_update(crc, block, used);
      used = 0;
    }
  }
  if (relocation != count)
    return AX_REMOVAL_E_FORMAT;
  ax_sha256_update(&code, relocations, count * 4u);
  append(whole, relocations, count * 4u);
  crc = crc_update(crc, relocations, count * 4u);
  if (~crc != word(p + 40))
    return AX_REMOVAL_E_CRC;
  ax_sha256_end(&code, digest);
  return 0;
}
static int32_t check(const struct ax_finalizer_admission* a, struct ax_removal_record* r,
                     uint8_t canonical_digest[32]) {
  if (!range(a, sizeof *a) || !range(a->package, a->stored_package_bytes) ||
      !range(a->live_image, a->live_bytes) || a->package_bytes < AX_FINALIZER_ADMISSION_HEADER ||
      a->package_bytes > AX_FINALIZER_ADMISSION_MAX_PACKAGE ||
      a->stored_package_bytes < AX_FINALIZER_ADMISSION_HEADER ||
      a->stored_package_bytes > a->package_bytes ||
      a->image_bytes != a->package_bytes - a->stored_package_bytes || a->image_bytes < 4u ||
      (a->image_bytes & 3u) || a->image_bytes > a->live_bytes ||
      a->live_bytes >
          AX_FINALIZER_ADMISSION_MAX_RESIDENT - ((a->stored_package_bytes + 7u) & ~7u) ||
      overlap(a->package, a->stored_package_bytes, a->live_image, a->live_bytes))
    return AX_REMOVAL_E_ARGUMENT;
  const uint8_t* p = a->package;
  if (!same(p, "AXFADM01", 8) || word(p + 8) != 1u ||
      word(p + 12) != AX_FINALIZER_ADMISSION_HEADER || word(p + 16) != a->package_bytes ||
      word(p + 20) != 1u || !word(p + 24) || word(p + 28) < word(p + 24) || zero(p + 32, 32) ||
      zero(p + 64, 32) || word(p + 96) > 1u || !zero(p + 108, 20) || !zero(p + 712, 312))
    return AX_REMOVAL_E_FORMAT;
  uint32_t code_offset = word(p + 680u), code_bytes = word(p + 684u);
  if (code_offset < AX_FINALIZER_ADMISSION_HEADER || code_offset > a->stored_package_bytes - 64u ||
      code_bytes < 64u || code_bytes > a->package_bytes - code_offset ||
      code_bytes - 64u < a->image_bytes ||
      code_bytes - a->image_bytes > a->stored_package_bytes - code_offset)
    return AX_REMOVAL_E_RANGE;
  struct ax_sha256 whole;
  if (canonical_digest) {
    ax_sha256_begin(&whole);
    ax_sha256_update(&whole, p, AX_FINALIZER_ADMISSION_HEADER);
  }
  int32_t status = ax_removal_decode(p + 128, 512, r);
  if (status)
    return status;
  if (r->phase != AX_REMOVAL_FINAL_PURGE_READY || r->typed || r->cursor || r->status)
    return AX_REMOVAL_E_RECOVERY;
  uint32_t end = AX_FINALIZER_ADMISSION_HEADER;
  for (uint32_t i = 0; i < AX_FINALIZER_ADMISSION_SEGMENTS; ++i) {
    uint32_t offset = word(p + 640u + 8u * i), bytes = word(p + 644u + 8u * i);
    if (offset != end || !bytes || bytes > a->package_bytes - end)
      return AX_REMOVAL_E_RANGE;
    uint8_t digest[32];
    if (bindings[i] == AX_REMOVAL_FINALIZER_IMAGE) {
      status = image(a, p + code_offset, bytes, digest, canonical_digest ? &whole : 0);
      if (status)
        return status;
    } else {
      const uint8_t* value = stored(a, offset, bytes);
      if (!value)
        return AX_REMOVAL_E_RANGE;
      hash(value, bytes, digest);
      append(canonical_digest ? &whole : 0, value, bytes);
    }
    if (!same(digest, r->hash[bindings[i]], 32))
      return AX_REMOVAL_E_CONFLICT;
    end += bytes;
    uint32_t padding = (0u - end) & 3u;
    const uint8_t* pad = stored(a, end, padding);
    if (padding > a->package_bytes - end || !pad || !zero(pad, padding))
      return AX_REMOVAL_E_FORMAT;
    append(canonical_digest ? &whole : 0, pad, padding);
    end += padding;
  }
  if (!word(p + 96)) {
    if (word(p + 100) || word(p + 104) || end != a->package_bytes)
      return AX_REMOVAL_E_FORMAT;
    if (canonical_digest)
      ax_sha256_end(&whole, canonical_digest);
    return 0;
  }
  if (word(p + 100) != end || word(p + 104) != 1024u || a->package_bytes - end != 1024u)
    return AX_REMOVAL_E_FORMAT;
  const uint8_t* proof = stored(a, end, 1024u);
  if (!proof)
    return AX_REMOVAL_E_RANGE;
  if (!same(proof, "AXFCTL01", 8) || word(proof + 8) != 1u || word(proof + 12) != 1024u ||
      !same(proof + 16, r->transaction, 16))
    return AX_REMOVAL_E_FORMAT;
  uint8_t digest[32];
  hash(proof + 64, 512, digest);
  if (!same(digest, proof + 32, 32))
    return AX_REMOVAL_E_CONFLICT;
  struct ax_removal_record sealed;
  status = ax_removal_decode(proof + 64, 512, &sealed);
  if (status || sealed.phase != AX_REMOVAL_TERMINAL_SEALED || sealed.status || sealed.typed ||
      sealed.generation <= r->generation || sealed.cursor != sealed.total ||
      sealed.total != r->total || sealed.capture_sequence != r->capture_sequence ||
      sealed.boot_sequence != r->boot_sequence || !same(sealed.transaction, r->transaction, 16) ||
      !same(sealed.hash, r->hash, 11u * 32u))
    return status ? status : AX_REMOVAL_E_CONFLICT;
  static const char name[] = "AXUR0.DAT";
  for (uint32_t i = 0; i < 2; ++i) {
    const uint8_t* c = proof + 576u + 224u * i;
    uint32_t slots = word(c + 24);
    for (uint32_t j = 0; j < 9; ++j)
      if (c[2u * j] != (j == 4 ? '0' + i : (uint32_t)(uint8_t)name[j]) || c[2u * j + 1u])
        return AX_REMOVAL_E_FORMAT;
    if (!zero(c + 18, 2) || word(c + 20) != 512u || !slots || slots > 2u || word(c + 28) != 1u ||
        !zero(c + 32u + slots * 48u, (2u - slots) * 48u) || !same(c + 136, digest, 32) ||
        !zero(c + 168, 56))
      return AX_REMOVAL_E_FORMAT;
  }
  if (canonical_digest) {
    ax_sha256_update(&whole, proof, 1024u);
    ax_sha256_end(&whole, canonical_digest);
  }
  return 0;
}
int32_t ax_finalizer_admission_check(const struct ax_finalizer_admission* a) {
  struct ax_removal_record r;
  return check(a, &r, 0);
}
int32_t ax_finalizer_admission_digest(const struct ax_finalizer_admission* a, uint8_t digest[32]) {
  if (ax_finalizer_admission_overlap(a, digest, 32u))
    return AX_REMOVAL_E_ARGUMENT;
  struct ax_removal_record r;
  uint8_t result[32];
  int32_t status = check(a, &r, result);
  if (status)
    return status;
  for (uint32_t i = 0; i < 32u; ++i)
    digest[i] = result[i];
  return 0;
}
int32_t ax_finalizer_admission_terminal(const struct ax_finalizer_admission* a,
                                        const uint8_t sealed[512]) {
  struct ax_removal_record expected, actual;
  int32_t status = check(a, &expected, 0);
  if (status)
    return status;
  if (!range(sealed, 512))
    return AX_REMOVAL_E_ARGUMENT;
  status = ax_removal_decode(sealed, 512, &actual);
  if (status)
    return status;
  if (actual.phase != AX_REMOVAL_TERMINAL_SEALED || actual.status || actual.typed ||
      actual.generation <= expected.generation || actual.cursor != actual.total ||
      actual.total != expected.total || actual.capture_sequence != expected.capture_sequence ||
      actual.boot_sequence != expected.boot_sequence ||
      !same(actual.transaction, expected.transaction, 16) ||
      !same(actual.hash, expected.hash, 11u * 32u))
    return AX_REMOVAL_E_CONFLICT;
  return 0;
}
int32_t ax_finalizer_admission_segment(const struct ax_finalizer_admission* a, uint32_t binding,
                                       const uint8_t** data, uint32_t* bytes) {
  if (binding == AX_REMOVAL_FINALIZER_IMAGE || !data || !bytes ||
      ax_finalizer_admission_overlap(a, data, sizeof *data) ||
      ax_finalizer_admission_overlap(a, bytes, sizeof *bytes) ||
      overlap(data, sizeof *data, bytes, sizeof *bytes))
    return AX_REMOVAL_E_ARGUMENT;
  int32_t status = ax_finalizer_admission_check(a);
  if (status)
    return status;
  for (uint32_t i = 0; i < AX_FINALIZER_ADMISSION_SEGMENTS; ++i)
    if (bindings[i] == binding) {
      uint32_t count = word(a->package + 644u + 8u * i);
      const uint8_t* value = stored(a, word(a->package + 640u + 8u * i), count);
      if (!value)
        return AX_REMOVAL_E_RANGE;
      *data = value;
      *bytes = count;
      return 0;
    }
  return AX_REMOVAL_E_ARGUMENT;
}

int32_t ax_finalizer_admission_control_proof(const struct ax_finalizer_admission* a,
                                             const uint8_t** proof) {
  if (!proof || ax_finalizer_admission_overlap(a, proof, sizeof *proof))
    return AX_REMOVAL_E_ARGUMENT;
  int32_t status = ax_finalizer_admission_check(a);
  if (status)
    return status;
  if (word(a->package + 96) != 1u)
    return AX_REMOVAL_E_RECOVERY;
  const uint8_t* value = stored(a, word(a->package + 100), 1024u);
  if (!value)
    return AX_REMOVAL_E_RANGE;
  *proof = value;
  return 0;
}
