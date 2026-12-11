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
         overlap(a->package, a->package_bytes, p, n) || !a->image_bytes ||
         a->image_bytes > a->live_bytes || overlap(a->live_image, a->image_bytes, p, n);
}
static void hash(const uint8_t* p, uint32_t n, uint8_t out[32]) {
  struct ax_sha256 s;
  ax_sha256_begin(&s);
  ax_sha256_update(&s, p, n);
  ax_sha256_end(&s, out);
}
static int32_t image(const struct ax_finalizer_admission* a, const uint8_t* p, uint32_t n) {
  if (n < 64u || word(p) != 0x54525841u || word(p + 4) != 1u || word(p + 8) != 64u ||
      word(p + 12) != AX_BOOT_REVISION || !word(p + 16) || word(p + 36) != n || !zero(p + 44, 20))
    return AX_REMOVAL_E_FORMAT;
  uint32_t bytes = word(p + 20), bss = word(p + 24), entry = word(p + 28);
  uint32_t count = word(p + 32);
  if (bytes != a->image_bytes || bytes < 4u || (bytes & 3u) || (bss & 3u) ||
      bytes > a->live_bytes || bss != a->live_bytes - bytes || entry != 0u || bytes > n - 64u ||
      count != (n - 64u - bytes) / 4u || (n - 64u - bytes) % 4u)
    return AX_REMOVAL_E_RANGE;
  uint32_t crc = ~0u;
  for (uint32_t i = 0; i < n; ++i) {
    crc ^= i >= 40u && i < 44u ? 0u : p[i];
    for (uint32_t bit = 0; bit < 8u; ++bit)
      crc = (crc >> 1) ^ (0xedb88320u & (0u - (crc & 1u)));
  }
  if (~crc != word(p + 40))
    return AX_REMOVAL_E_CRC;
  uint32_t relocation = 0, previous = 0;
  for (uint32_t at = 0; at < bytes; at += 4u) {
    uint32_t expected = word(p + 64u + at);
    if (relocation < count) {
      uint32_t site = word(p + 64u + bytes + 4u * relocation);
      if ((site & 3u) || site > bytes - 4u || (relocation && site <= previous))
        return AX_REMOVAL_E_FORMAT;
      if (site == at) {
        if ((expected & ~1u) >= a->live_bytes ||
            (uint32_t)(uintptr_t)a->live_image > UINT32_MAX - a->live_bytes)
          return AX_REMOVAL_E_RANGE;
        expected += (uint32_t)(uintptr_t)a->live_image;
        previous = site;
        ++relocation;
      }
    }
    if (word(a->live_image + at) != expected)
      return AX_REMOVAL_E_CONFLICT;
  }
  return relocation == count ? 0 : AX_REMOVAL_E_FORMAT;
}
static int32_t check(const struct ax_finalizer_admission* a, struct ax_removal_record* r) {
  if (!range(a, sizeof *a) || !range(a->package, a->package_bytes) ||
      !range(a->live_image, a->live_bytes) || a->package_bytes < AX_FINALIZER_ADMISSION_HEADER ||
      a->package_bytes > AX_FINALIZER_ADMISSION_MAX_PACKAGE ||
      a->live_bytes > AX_FINALIZER_ADMISSION_MAX_RESIDENT - a->package_bytes ||
      overlap(a->package, a->package_bytes, a->live_image, a->live_bytes))
    return AX_REMOVAL_E_ARGUMENT;
  const uint8_t* p = a->package;
  if (!same(p, "AXFADM01", 8) || word(p + 8) != 1u ||
      word(p + 12) != AX_FINALIZER_ADMISSION_HEADER || word(p + 16) != a->package_bytes ||
      word(p + 20) != 1u || !word(p + 24) || word(p + 28) < word(p + 24) || zero(p + 32, 32) ||
      zero(p + 64, 32) || word(p + 96) > 1u || !zero(p + 108, 20) || !zero(p + 712, 312))
    return AX_REMOVAL_E_FORMAT;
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
    hash(p + offset, bytes, digest);
    if (!same(digest, r->hash[bindings[i]], 32))
      return AX_REMOVAL_E_CONFLICT;
    if (bindings[i] == AX_REMOVAL_FINALIZER_IMAGE && (status = image(a, p + offset, bytes)))
      return status;
    end += bytes;
    uint32_t padding = (0u - end) & 3u;
    if (padding > a->package_bytes - end || !zero(p + end, padding))
      return AX_REMOVAL_E_FORMAT;
    end += padding;
  }
  if (!word(p + 96))
    return !word(p + 100) && !word(p + 104) && end == a->package_bytes ? 0 : AX_REMOVAL_E_FORMAT;
  if (word(p + 100) != end || word(p + 104) != 1024u || a->package_bytes - end != 1024u)
    return AX_REMOVAL_E_FORMAT;
  const uint8_t* proof = p + end;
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
  return 0;
}
int32_t ax_finalizer_admission_check(const struct ax_finalizer_admission* a) {
  struct ax_removal_record r;
  return check(a, &r);
}
int32_t ax_finalizer_admission_terminal(const struct ax_finalizer_admission* a,
                                        const uint8_t sealed[512]) {
  struct ax_removal_record expected, actual;
  int32_t status = check(a, &expected);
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
  if (!data || !bytes || ax_finalizer_admission_overlap(a, data, sizeof *data) ||
      ax_finalizer_admission_overlap(a, bytes, sizeof *bytes) ||
      overlap(data, sizeof *data, bytes, sizeof *bytes))
    return AX_REMOVAL_E_ARGUMENT;
  int32_t status = ax_finalizer_admission_check(a);
  if (status)
    return status;
  for (uint32_t i = 0; i < AX_FINALIZER_ADMISSION_SEGMENTS; ++i)
    if (bindings[i] == binding) {
      *data = a->package + word(a->package + 640u + 8u * i);
      *bytes = word(a->package + 644u + 8u * i);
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
  *proof = a->package + word(a->package + 100);
  return 0;
}
