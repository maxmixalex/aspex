#include "finalizer_admission_fixture.h"
#include "ax_finalizer_entry.h"
#include "ax_sha256.h"
#include "aspex_boot.h"
#ifndef ASPEX_ADMISSION_ARM_TEST
#include <assert.h>
#include <stdio.h>
#endif

static void fill(void* output, int value, size_t bytes) {
  uint8_t* target = output;
  for (size_t i = 0; i < bytes; ++i)
    target[i] = (uint8_t)value;
}

static int compare(const void* x, const void* y, uint32_t n) {
  const uint8_t *a = x, *b = y;
  for (uint32_t i = 0; i < n; ++i)
    if (a[i] != b[i])
      return 1;
  return 0;
}
static void put(uint8_t* p, uint32_t v) {
  for (uint32_t i = 0; i < 4; ++i)
    p[i] = (uint8_t)(v >> (8u * i));
}
static uint32_t get(const uint8_t* p) {
  return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}
static void hash(const uint8_t* p, uint32_t n, uint8_t result[32]) {
  struct ax_sha256 sha;
  ax_sha256_begin(&sha);
  ax_sha256_update(&sha, p, n);
  ax_sha256_end(&sha, result);
}
static uint32_t crc(const uint8_t* p, uint32_t n) {
  uint32_t value = ~0u;
  for (uint32_t i = 0; i < n; ++i) {
    value ^= i >= 40u && i < 44u ? 0u : p[i];
    for (uint32_t b = 0; b < 8u; ++b)
      value = (value >> 1) ^ (0xedb88320u & (0u - (value & 1u)));
  }
  return ~value;
}
#define CHECK(c)                                                                                   \
  do {                                                                                             \
    if (!(c))                                                                                      \
      return __LINE__;                                                                             \
  } while (0)
static struct ax_finalizer_admission_fixture witness;
static int rejected_without_output(void) {
  uint8_t result[32];
  fill(result, 0x91, sizeof result);
  CHECK(ax_finalizer_admission_check(&witness.admission));
  CHECK(ax_finalizer_admission_digest(&witness.admission, result));
  for (uint32_t i = 0; i < sizeof result; ++i)
    CHECK(result[i] == 0x91);
  const uint8_t* segment = result;
  uint32_t bytes = 0x5678;
  CHECK(ax_finalizer_admission_segment(&witness.admission, AX_REMOVAL_PLAN, &segment, &bytes));
  CHECK(segment == result && bytes == 0x5678);
  CHECK(ax_finalizer_admission_control_proof(&witness.admission, &segment));
  CHECK(segment == result);
  return 0;
}
/* Dimension-only budget fixture: the verifier never reads mutable BSS.
 * Keep all canonical hashes/CRC valid so rejection must be the size boundary. */
static int zero_relocation_bss(uint32_t bss) {
  struct ax_finalizer_admission* a = &witness.admission;
  uint32_t code = get(witness.canonical + 680), bytes = get(witness.canonical + 684);
  uint32_t capsule = get(witness.canonical + 688), capsule_bytes = get(witness.canonical + 692);
  struct ax_removal_record ready;
  CHECK(get(witness.canonical + code + 32) == 0);
  put(witness.canonical + code + 24, bss);
  put(witness.canonical + code + 40, crc(witness.canonical + code, bytes));
  CHECK(!ax_removal_decode(witness.canonical + 128, 512, &ready));
  hash(witness.canonical + code, bytes, ready.hash[AX_REMOVAL_FINALIZER_IMAGE]);
  for (uint32_t i = 0; i < 32; ++i)
    witness.canonical[capsule + 160u + i] = ready.hash[AX_REMOVAL_FINALIZER_IMAGE][i];
  hash(witness.canonical + capsule, capsule_bytes, ready.hash[AX_REMOVAL_EXPECTED_CAPSULE]);
  CHECK(!ax_removal_encode(&ready, witness.canonical + 128));
  uint32_t hole = code + 64u;
  for (uint32_t i = 0; i < a->stored_package_bytes; ++i)
    witness.package[i] = witness.canonical[i < hole ? i : i + a->image_bytes];
  a->live_bytes = a->image_bytes + bss;
  return 0;
}
/* Both the host sanitizer test and a real ARM build execute this same case.
 * Fixture pointers are static and 32-bit, including Thumb-tagged/BSS targets. */
int ax_finalizer_witness_test(void) {
  uint8_t code[88] = {0}, capsule[576] = {0}, digest[32], expected[32];
  struct ax_removal_record record = {0};
  record.generation = 12;
  record.phase = AX_REMOVAL_TERMINAL_SEALED;
  record.operation = record.capture_sequence = record.boot_sequence = record.cursor = record.total =
      1;
  fill(record.transaction, 0x41, sizeof record.transaction);
  for (uint32_t i = 0; i < 12; ++i)
    fill(record.hash[i], i + 1, 32);
  put(code, 0x54525841u);
  put(code + 4, 1);
  put(code + 8, 64);
  put(code + 12, AX_BOOT_REVISION);
  put(code + 16, 0x30100);
  put(code + 20, 16);
  put(code + 24, 64);
  put(code + 32, 2);
  put(code + 36, sizeof code);
  put(code + 64, 0xeafffffeu);
  put(code + 68, 13u);         /* immutable Thumb pointer */
  put(code + 72, 76u);         /* immutable pointer into mutable BSS */
  put(code + 76, 0x12345678u); /* non-relocation payload */
  put(code + 80, 4);
  put(code + 84, 8);
  put(code + 40, crc(code, sizeof code));
  CHECK(!ax_finalizer_admission_fixture_image(&witness, &record, capsule, sizeof capsule, code,
                                              sizeof code));
  struct ax_finalizer_admission* a = &witness.admission;
  uint32_t offset = get(witness.package + 680), hole = offset + 64;
  CHECK(a->stored_package_bytes + a->image_bytes == a->package_bytes);
  CHECK(!compare(witness.package + offset, code, 64));
  CHECK(!compare(witness.package + hole, code + 80, 8));
  hash(witness.canonical, a->package_bytes, expected);
  CHECK(!ax_finalizer_admission_digest(a, digest));
  CHECK(!compare(digest, expected, 32));
  const uint8_t* segment = 0;
  uint32_t bytes = 0;
  CHECK(!ax_finalizer_admission_segment(a, AX_REMOVAL_PLAN, &segment, &bytes));
  CHECK(segment == witness.package + 1024 && bytes == 16);
  CHECK(!ax_finalizer_admission_segment(a, AX_REMOVAL_EXPECTED_CAPSULE, &segment, &bytes));
  CHECK(segment == witness.package + get(witness.package + 688) - a->image_bytes);
  CHECK(bytes == sizeof capsule && !compare(segment, capsule, sizeof capsule));
  const uint8_t* previous = segment;
  CHECK(ax_finalizer_admission_segment(a, AX_REMOVAL_FINALIZER_IMAGE, &segment, &bytes) ==
        AX_REMOVAL_E_ARGUMENT);
  CHECK(segment == previous && bytes == sizeof capsule);
  CHECK(ax_finalizer_admission_overlap(a, witness.package + a->stored_package_bytes - 1u, 1));
  CHECK(!ax_finalizer_admission_overlap(a, witness.package + a->stored_package_bytes, 1));
  CHECK(ax_finalizer_admission_digest(a, witness.package + 1024) == AX_REMOVAL_E_ARGUMENT);
  CHECK(ax_finalizer_admission_digest(a, witness.live) == AX_REMOVAL_E_ARGUMENT);
  union {
    struct ax_finalizer_admission admission;
    uint8_t bytes[sizeof(struct ax_finalizer_admission) + 32u];
  } descriptor_alias = {.admission = *a};
  CHECK(ax_finalizer_admission_digest(&descriptor_alias.admission, descriptor_alias.bytes) ==
        AX_REMOVAL_E_ARGUMENT);
  CHECK(!ax_finalizer_admission_digest(a, witness.live + a->image_bytes));
  CHECK(!compare(witness.live + a->image_bytes, expected, 32));
  CHECK(!ax_finalizer_admission_check(a)); /* BSS mutations do not change code. */
  for (uint32_t at = 0; at < a->image_bytes; ++at) {
    witness.live[at] ^= 1;
    CHECK(!rejected_without_output());
    witness.live[at] ^= 1;
  }
  const uint32_t bad_sites[] = {0, 4, 6, 16, 0xfffffffc};
  for (uint32_t i = 0; i < sizeof bad_sites / sizeof bad_sites[0]; ++i) {
    put(witness.package + hole + 4, bad_sites[i]);
    CHECK(!rejected_without_output());
  }
  put(witness.package + hole + 4, 8);
  uint32_t relocated = get(witness.live + 4);
  put(witness.live + 4, (uint32_t)(uintptr_t)witness.live - 1u);
  CHECK(!rejected_without_output());
  put(witness.live + 4, (uint32_t)(uintptr_t)witness.live + a->live_bytes);
  CHECK(!rejected_without_output());
  put(witness.live + 4, relocated);
  const uint32_t changed_headers[] = {
      offset + 4,  offset + 12, offset + 20, offset + 24, offset + 28, offset + 32, offset + 36,
      offset + 40, 16,          680,         684,         688,         692};
  for (uint32_t i = 0; i < sizeof changed_headers / sizeof changed_headers[0]; ++i) {
    witness.package[changed_headers[i]] ^= 4;
    CHECK(!rejected_without_output());
    witness.package[changed_headers[i]] ^= 4;
  }
  uint32_t saved = a->stored_package_bytes;
  a->stored_package_bytes -= 4;
  CHECK(!rejected_without_output());
  a->stored_package_bytes = saved + 4;
  CHECK(!rejected_without_output());
  a->stored_package_bytes = saved;
  /* A genuine pointer plus an invalid extent exercises overflow rejection
   * without manufacturing an implementation-defined pointer value. */
  CHECK(ax_finalizer_admission_overlap(a, witness.live, SIZE_MAX));
  uint32_t live_bytes = a->live_bytes;
  a->live_bytes = UINT32_MAX;
  CHECK(!rejected_without_output());
  a->live_bytes = live_bytes;
  CHECK(!ax_finalizer_admission_digest(a, digest));
  CHECK(!compare(digest, expected, 32));

  CHECK(!ax_finalizer_admission_fixture(&witness, &record, capsule, sizeof capsule));
  CHECK(get(witness.package + get(witness.package + 680) + 32) == 0);
  /* A byte-identical image with no relocations still needs an aligned base. */
  put(witness.live + 4, get(witness.live));
  a->live_image = witness.live + 4;
  CHECK(!rejected_without_output());
  a->live_image = witness.live;
  CHECK(!ax_finalizer_admission_check(a));

  uint8_t padded_capsule[580] = {0};
  CHECK(!ax_finalizer_admission_fixture(&witness, &record, padded_capsule, sizeof padded_capsule));
  CHECK((a->stored_package_bytes & 7u) == 4u);
  uint32_t rounded = (a->stored_package_bytes + 7u) & ~7u;
  uint32_t bss = AX_FINALIZER_ADMISSION_MAX_RESIDENT - rounded - a->image_bytes;
  CHECK(!zero_relocation_bss(bss));
  CHECK(a->live_bytes + rounded == AX_FINALIZER_ADMISSION_MAX_RESIDENT);
  CHECK(!ax_finalizer_admission_check(a));
  CHECK(!ax_finalizer_admission_digest(a, digest));
  hash(witness.canonical, a->package_bytes, expected);
  CHECK(!compare(digest, expected, 32));
  CHECK(!zero_relocation_bss(bss + 4u));
  CHECK(a->live_bytes + a->stored_package_bytes == AX_FINALIZER_ADMISSION_MAX_RESIDENT);
  CHECK(!rejected_without_output());
  return 0;
}
#undef CHECK

#ifndef ASPEX_ADMISSION_ARM_TEST
int main(void) {
  struct ax_finalizer_admission_fixture f;
  struct ax_removal_record r = {0};
  uint8_t capsule[576] = {0}, sealed[512];
  r.generation = 12;
  r.phase = AX_REMOVAL_TERMINAL_SEALED;
  r.operation = 1;
  r.capture_sequence = r.boot_sequence = r.cursor = r.total = 1;
  fill(r.transaction, 0x41, sizeof r.transaction);
  for (uint32_t i = 0; i < 12; ++i)
    fill(r.hash[i], i + 1, 32);
  assert(!ax_finalizer_admission_fixture(&f, &r, capsule, sizeof capsule));
  assert(!ax_removal_encode(&r, sealed));
  assert(!ax_finalizer_admission_terminal(&f.admission, sealed));
  assert(ax_finalizer_admission_overlap(&f.admission, f.package + 1200, 1));
  assert(ax_finalizer_admission_overlap(&f.admission, f.live + 3, 1));
  assert(!ax_finalizer_admission_overlap(&f.admission, f.live + 4, 1));
  f.live[0] ^= 1;
  assert(ax_finalizer_admission_terminal(&f.admission, sealed));
  f.live[0] ^= 1;
  f.live[4] = 99; /* Mutable BSS never changes executable identity. */
  assert(!ax_finalizer_admission_terminal(&f.admission, sealed));
  f.package[1024] ^= 1;
  assert(ax_finalizer_admission_terminal(&f.admission, sealed));
  f.package[1024] ^= 1;
  r.hash[AX_REMOVAL_BACKUP_RECEIPT][0] ^= 1;
  assert(!ax_removal_encode(&r, sealed));
  assert(ax_finalizer_admission_terminal(&f.admission, sealed));
  assert(!ax_finalizer_witness_test());
  puts("Finalizer admission binds actual immutable evidence and relocated code");
  return 0;
}

#endif
