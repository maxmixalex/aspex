#include "finalizer_admission_fixture.h"
#include "ax_sha256.h"
#include "aspex_boot.h"
#include <string.h>

static void fill(void* output, int value, size_t bytes) {
  uint8_t* target = output;
  for (size_t i = 0; i < bytes; ++i)
    target[i] = (uint8_t)value;
}
static void copy(void* output, const void* input, size_t bytes) {
  uint8_t* target = output;
  const uint8_t* source = input;
  for (size_t i = 0; i < bytes; ++i)
    target[i] = source[i];
}

static void put(uint8_t* p, uint32_t n) {
  for (uint32_t i = 0; i < 4; ++i)
    p[i] = (uint8_t)(n >> (8u * i));
}
static void sha(const uint8_t* p, uint32_t n, uint8_t out[32]) {
  struct ax_sha256 hash;
  ax_sha256_begin(&hash);
  ax_sha256_update(&hash, p, n);
  ax_sha256_end(&hash, out);
}
int ax_finalizer_admission_fixture(struct ax_finalizer_admission_fixture* f,
                                   struct ax_removal_record* sealed, uint8_t* capsule,
                                   uint32_t capsule_bytes) {
  static const uint8_t indices[9] = {0, 1, 2, 3, 4, 5, 7, 8, 9};
  static const uint8_t capsule_indices[7] = {0, 1, 3, 4, 5, 6, 10};
  uint8_t code[68] = {0};
  put(code, 0x54525841u);
  put(code + 4, 1);
  put(code + 8, 64);
  put(code + 12, AX_BOOT_REVISION);
  put(code + 16, 0x30100);
  put(code + 20, 4);
  put(code + 24, 64);
  put(code + 36, sizeof code);
  put(code + 64, 0xeafffffeu);
  uint32_t crc = ~0u;
  for (uint32_t i = 0; i < sizeof code; ++i) {
    crc ^= code[i];
    for (uint32_t j = 0; j < 8; ++j)
      crc = (crc >> 1) ^ (0xedb88320u & (0u - (crc & 1u)));
  }
  put(code + 40, ~crc);
  if (!f || !sealed || !capsule || capsule_bytes < 256u || capsule_bytes > 4096u ||
      sealed->phase != AX_REMOVAL_TERMINAL_SEALED || sealed->generation < 4u)
    return -1;
  fill(f, 0, sizeof *f);
  copy(f->live, code + 64, 4);
  uint8_t evidence[9][16];
  for (uint32_t i = 0; i < 9; ++i) {
    fill(evidence[i], 'A' + i, 16);
    if (indices[i] == AX_REMOVAL_EXPECTED_CAPSULE)
      continue;
    sha(indices[i] == AX_REMOVAL_FINALIZER_IMAGE ? code : evidence[i],
        indices[i] == AX_REMOVAL_FINALIZER_IMAGE ? sizeof code : 16, sealed->hash[indices[i]]);
  }
  for (uint32_t i = 0; i < 7; ++i)
    copy(capsule + 32u + 32u * i, sealed->hash[capsule_indices[i]], 32);
  sha(capsule, capsule_bytes, sealed->hash[AX_REMOVAL_EXPECTED_CAPSULE]);
  struct ax_removal_record ready = *sealed;
  --ready.generation;
  ready.phase = AX_REMOVAL_FINAL_PURGE_READY;
  ready.cursor = ready.typed = 0;
  ready.status = 0;
  fill(ready.hash[AX_REMOVAL_PENDING_ACTION], 0, 32);
  copy(f->package, "AXFADM01", 8);
  put(f->package + 8, 1);
  put(f->package + 12, 1024);
  put(f->package + 20, 1);
  put(f->package + 24, 6376480);
  put(f->package + 28, 6500000);
  fill(f->package + 32, 0x63, 64);
  if (ax_removal_encode(&ready, f->package + 128))
    return -2;
  uint32_t end = 1024;
  for (uint32_t i = 0; i < 9; ++i) {
    const uint8_t* value = indices[i] == AX_REMOVAL_FINALIZER_IMAGE    ? code
                           : indices[i] == AX_REMOVAL_EXPECTED_CAPSULE ? capsule
                                                                       : evidence[i];
    uint32_t bytes = indices[i] == AX_REMOVAL_FINALIZER_IMAGE    ? sizeof code
                     : indices[i] == AX_REMOVAL_EXPECTED_CAPSULE ? capsule_bytes
                                                                 : 16;
    put(f->package + 640u + 8u * i, end);
    put(f->package + 644u + 8u * i, bytes);
    copy(f->package + end, value, bytes);
    end = (end + bytes + 3u) & ~3u;
  }
  put(f->package + 16, end);
  f->admission = (struct ax_finalizer_admission){f->package, end, f->live, sizeof f->live, 4};
  return ax_finalizer_admission_check(&f->admission);
}
