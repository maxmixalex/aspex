#include "ax_capsule_channel.h"
#include "ax_sha256.h"
#include "private.h"

static int same(const void* left, const void* right, uint32_t bytes) {
  const uint8_t *a = left, *b = right;
  uint32_t bits = 0;
  for (uint32_t i = 0; i < bytes; ++i)
    bits |= a[i] ^ b[i];
  return !bits;
}
static int any(const void* input, uint32_t bytes) {
  const uint8_t* p = input;
  uint32_t bits = 0;
  for (uint32_t i = 0; i < bytes; ++i)
    bits |= p[i];
  return bits != 0;
}
static void sha(const void* input, uint32_t bytes, uint8_t digest[32]) {
  struct ax_sha256 hash;
  ax_sha256_begin(&hash);
  ax_sha256_update(&hash, input, bytes);
  ax_sha256_end(&hash, digest);
}
static int32_t failed(struct ax_capsule_channel* c, int32_t status) {
  if (!c->poisoned)
    c->first_status = status;
  c->poisoned = 1;
  c->busy = 0;
  return status;
}
static int32_t enter(struct ax_capsule_channel* c) {
  if (!c || c->initialized != 1)
    return AX_REMOVAL_E_ARGUMENT;
  if (c->busy)
    return AX_REMOVAL_E_BUSY;
  if (c->poisoned)
    return AX_REMOVAL_E_RECOVERY;
  if (!c->host_owned || c->closed || c->accepted)
    return AX_REMOVAL_E_BUSY;
  c->busy = 1;
  return 0;
}
int32_t ax_capsule_channel_init(struct ax_capsule_channel* c, const uint8_t journal[512],
                                const uint8_t nonce[16]) {
  if (!c || !journal || !nonce || !any(nonce, 16))
    return AX_REMOVAL_E_ARGUMENT;
  if (any(c, sizeof *c))
    return AX_REMOVAL_E_RECOVERY;
  struct ax_removal_record record;
  int32_t status = ax_removal_decode(journal, 512, &record);
  if (status || record.phase != AX_REMOVAL_DATA_VERIFIED || record.typed || record.cursor ||
      !record.total || record.total > AX_CAPSULE_MAX_ACTIONS || record.status)
    return AX_REMOVAL_E_TRANSITION;
  c->capsule_bytes = AX_REMOVAL_PURGE_CAPSULE_HEADER + record.total * AX_REMOVAL_PURGE_BYTES;
  c->payload_sector_count = (c->capsule_bytes + 511u) / 512u;
  axl_copy(c->journal, journal, 512);
  axl_copy(c->hello, "AXFHEL01", 8);
  axl_w32(c->hello + 8, 1);
  axl_w32(c->hello + 12, 512);
  axl_w32(c->hello + 16, c->capsule_bytes);
  axl_w32(c->hello + 20, c->payload_sector_count);
  axl_w32(c->hello + 24, record.generation);
  axl_w32(c->hello + 28, record.boot_sequence);
  axl_copy(c->hello + 32, nonce, 16);
  sha(journal, 512, c->hello + 48);
  axl_copy(c->hello + 112, record.transaction, 16);
  static const uint8_t indexes[] = {AX_REMOVAL_PLAN,
                                    AX_REMOVAL_NATIVE_CAPTURE,
                                    AX_REMOVAL_BACKUP_RECEIPT,
                                    AX_REMOVAL_FINALIZER_IMAGE,
                                    AX_REMOVAL_ORIGINAL_IMAGE,
                                    AX_REMOVAL_TERMINAL_INVENTORY,
                                    AX_REMOVAL_STARTUP_WITNESS,
                                    AX_REMOVAL_INITIAL_AUTHORIZATION,
                                    AX_REMOVAL_ACTIVE_IDENTITY,
                                    AX_REMOVAL_SEMANTIC_HEADER};
  for (uint32_t i = 0; i < sizeof indexes; ++i)
    axl_copy(c->hello + 128 + 32 * i, record.hash[indexes[i]], 32);
  axl_w32(c->hello + 508, ~axl_crc(~0u, c->hello, 508));
  c->initialized = 1;
  return 0;
}
int32_t ax_capsule_channel_begin(struct ax_capsule_channel* c) {
  if (!c || c->initialized != 1)
    return AX_REMOVAL_E_ARGUMENT;
  if (c->busy || c->host_owned || c->closed || c->accepted)
    return AX_REMOVAL_E_BUSY;
  if (c->poisoned)
    return AX_REMOVAL_E_RECOVERY;
  c->host_owned = 1;
  return 0;
}
int32_t ax_capsule_channel_read(struct ax_capsule_channel* c, uint32_t lba, void* output,
                                uint32_t bytes) {
  int32_t status = enter(c);
  if (status)
    return status;
  if (!output || !bytes || bytes % 512 || bytes > AX_CAPSULE_BYTES || lba >= AX_CAPSULE_SECTORS ||
      bytes / 512 > AX_CAPSULE_SECTORS - lba)
    return failed(c, AX_REMOVAL_E_RANGE);
  uint8_t* out = output;
  for (uint32_t i = 0; i < bytes / 512; ++i) {
    uint32_t sector = lba + i;
    const uint8_t* source = sector == 0   ? c->hello
                            : sector == 1 ? c->journal
                            : sector == 2 ? c->ack
                                          : c->capsule + (sector - 3) * 512;
    axl_copy(out + i * 512, source, 512);
  }
  c->busy = 0;
  return 0;
}
static int32_t check_ack(const struct ax_capsule_channel* c, const uint8_t in[512]) {
  if (!same(in, "AXFACK01", 8) || !same(in + 8, c->hello + 8, 72) || !any(in + 80, 32) ||
      !same(in + 112, c->hello + 112, 396) || axl_u32(in + 508) != ~axl_crc(~0u, in, 508))
    return AX_REMOVAL_E_CONFLICT;
  return 0;
}
static int32_t check_capsule(struct ax_capsule_channel* c) {
  uint8_t digest[32];
  if (check_ack(c, c->ack))
    return AX_REMOVAL_E_CONFLICT;
  sha(c->journal, 512, digest);
  if (!same(digest, c->hello + 48, 32))
    return AX_REMOVAL_E_STALE;
  struct ax_removal_record ready;
  if (ax_removal_decode(c->journal, 512, &ready) || ready.generation == UINT32_MAX ||
      !ready.total || ready.total > AX_CAPSULE_MAX_ACTIONS ||
      c->capsule_bytes != AX_REMOVAL_PURGE_CAPSULE_HEADER + ready.total * AX_REMOVAL_PURGE_BYTES ||
      c->payload_sector_count != (c->capsule_bytes + 511u) / 512u ||
      axl_u32(c->hello + 16) != c->capsule_bytes ||
      axl_u32(c->hello + 20) != c->payload_sector_count)
    return AX_REMOVAL_E_FORMAT;
  if (any(c->capsule + c->capsule_bytes, AX_CAPSULE_BYTES - c->capsule_bytes))
    return AX_REMOVAL_E_FORMAT;
  sha(c->capsule, c->capsule_bytes, digest);
  if (!same(digest, c->ack + 80, 32))
    return AX_REMOVAL_E_CONFLICT;
  ++ready.generation;
  ready.phase = AX_REMOVAL_FINAL_PURGE_READY;
  sha(c->journal, 512, ready.hash[AX_REMOVAL_PREVIOUS_RECORD]);
  axl_copy(ready.hash[AX_REMOVAL_EXPECTED_CAPSULE], digest, 32);
  /* Prospective pure validation only: no J1 encoding, publish or file write. */
  return ax_removal_purge_capsule_check(c->capsule, c->capsule_bytes, &ready);
}
int32_t ax_capsule_channel_write(struct ax_capsule_channel* c, uint32_t lba, const void* input,
                                 uint32_t expected, uint32_t actual) {
  int32_t status = enter(c);
  if (status)
    return status;
  if (!input || !expected || expected % 512 || expected > AX_CAPSULE_BYTES || actual != expected)
    return failed(c, AX_REMOVAL_E_IO);
  if (!c->payload_sector_count || c->payload_sector_count > AX_CAPSULE_BYTES / 512u ||
      c->payload_sectors > c->payload_sector_count || c->ejected ||
      lba != (c->ack_received ? 3 + c->payload_sectors : 2) ||
      (c->ack_received && (c->payload_sectors > c->payload_sector_count ||
                           expected / 512 > c->payload_sector_count - c->payload_sectors)))
    return failed(c, AX_REMOVAL_E_RANGE);
  const uint8_t* in = input;
  if (!c->ack_received) {
    if (expected != 512 || check_ack(c, in))
      return failed(c, AX_REMOVAL_E_CONFLICT);
    axl_copy(c->ack, in, 512);
    c->ack_received = 1;
  } else {
    axl_copy(c->capsule + c->payload_sectors * 512, in, expected);
    c->payload_sectors += expected / 512;
    if (c->payload_sectors == c->payload_sector_count && (status = check_capsule(c)) != 0)
      return failed(c, status);
  }
  c->synchronized = 0;
  c->busy = 0;
  return 0;
}
int32_t ax_capsule_channel_sync(struct ax_capsule_channel* c) {
  int32_t status = enter(c);
  if (status)
    return status;
  if (c->payload_sectors == c->payload_sector_count) {
    status = check_capsule(c);
    if (status)
      return failed(c, status);
    c->synchronized = 1;
  }
  c->busy = 0;
  return 0;
}
int32_t ax_capsule_channel_eject(struct ax_capsule_channel* c) {
  int32_t status = enter(c);
  if (status)
    return status;
  if (!c->synchronized || c->payload_sectors != c->payload_sector_count || c->ejected)
    return failed(c, AX_REMOVAL_E_RECOVERY);
  c->ejected = 1;
  c->busy = 0;
  return 0;
}
int32_t ax_capsule_channel_detached(struct ax_capsule_channel* c) {
  if (!c || c->initialized != 1)
    return AX_REMOVAL_E_ARGUMENT;
  if (c->busy || !c->host_owned || c->closed)
    return AX_REMOVAL_E_BUSY;
  c->host_owned = 0;
  c->closed = 1;
  return 0;
}
int32_t ax_capsule_channel_accept(struct ax_capsule_channel* c, ax_capsule_confirm confirm,
                                  void* user, struct ax_capsule_view* output) {
  if (!c || !confirm || !output || c->initialized != 1)
    return AX_REMOVAL_E_ARGUMENT;
  if (c->busy || c->host_owned || !c->closed || c->accepted)
    return AX_REMOVAL_E_BUSY;
  if (c->poisoned || !c->ejected || !c->synchronized ||
      c->payload_sectors != c->payload_sector_count)
    return AX_REMOVAL_E_RECOVERY;
  c->busy = 1;
  int32_t status = check_capsule(c);
  struct ax_capsule_view view = {.journal = c->journal,
                                 .ack = c->ack,
                                 .capsule = c->capsule,
                                 .capsule_bytes = c->capsule_bytes};
  if (!status)
    status = confirm(user, &view);
  if (!status)
    status = check_capsule(c);
  if (status)
    return failed(c, status);
  c->accepted = 1;
  c->busy = 0;
  *output = view;
  return 0;
}
