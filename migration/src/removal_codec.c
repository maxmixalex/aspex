#include "ax_removal_protocol.h"
#include "ax_sha256.h"
#include "private.h"

static int same(const void* a, const void* b, uint32_t bytes) {
  const uint8_t *x = a, *y = b;
  for (uint32_t i = 0; i < bytes; ++i)
    if (x[i] != y[i])
      return 0;
  return 1;
}
static int nonzero(const uint8_t* p, uint32_t bytes) {
  uint32_t value = 0;
  while (bytes--)
    value |= *p++;
  return value != 0;
}
static uint32_t bindings(uint32_t phase) {
  uint32_t mask = (1u << AX_REMOVAL_ACTIVE_IDENTITY) | (1u << AX_REMOVAL_FINALIZER_IMAGE) |
                  (1u << AX_REMOVAL_ORIGINAL_IMAGE) | (1u << AX_REMOVAL_STARTUP_WITNESS);
  if (phase >= AX_REMOVAL_CAPTURED)
    mask |= (1u << AX_REMOVAL_PLAN) | (1u << AX_REMOVAL_NATIVE_CAPTURE) |
            (1u << AX_REMOVAL_SEMANTIC_HEADER);
  if (phase >= AX_REMOVAL_BACKUP_VERIFIED)
    mask |= 1u << AX_REMOVAL_BACKUP_RECEIPT;
  if (phase >= AX_REMOVAL_AUTHORIZED)
    mask |= 1u << AX_REMOVAL_INITIAL_AUTHORIZATION;
  if (phase >= AX_REMOVAL_DATA_VERIFIED)
    mask |= 1u << AX_REMOVAL_TERMINAL_INVENTORY;
  if (phase >= AX_REMOVAL_FINAL_PURGE_READY)
    mask |= 1u << AX_REMOVAL_EXPECTED_CAPSULE;
  return mask;
}
int32_t ax_removal_validate(const struct ax_removal_record* r) {
  if (!r)
    return AX_REMOVAL_E_ARGUMENT;
  if (!r->generation || r->phase < AX_REMOVAL_PREPARING || r->phase > AX_REMOVAL_CANCELLED ||
      r->operation != 1 || r->flags || !nonzero(r->transaction, 16) || !r->boot_sequence ||
      (r->generation == 1 && r->phase != AX_REMOVAL_PREPARING) ||
      nonzero(r->hash[AX_REMOVAL_PREVIOUS_RECORD], 32) != (r->generation != 1))
    return AX_REMOVAL_E_FORMAT;
  uint32_t level = r->phase;
  if (level == AX_REMOVAL_CANCELLED)
    level = nonzero(r->hash[AX_REMOVAL_BACKUP_RECEIPT], 32) ? AX_REMOVAL_BACKUP_VERIFIED
            : nonzero(r->hash[AX_REMOVAL_PLAN], 32)         ? AX_REMOVAL_CAPTURED
                                                            : AX_REMOVAL_PREPARING;
  uint32_t mask = bindings(level);
  for (uint32_t i = 0; i < AX_REMOVAL_HASHES; ++i) {
    if (i == AX_REMOVAL_PREVIOUS_RECORD || i == AX_REMOVAL_PENDING_ACTION)
      continue;
    if (nonzero(r->hash[i], 32) != (int)((mask >> i) & 1u))
      return AX_REMOVAL_E_FORMAT;
  }
  if (level == AX_REMOVAL_PREPARING) {
    if (r->capture_sequence || r->cursor || r->total || r->typed)
      return AX_REMOVAL_E_RANGE;
  } else if (!r->capture_sequence || !r->total || r->total > AX_REMOVAL_MAX_ACTIONS ||
             r->typed >= r->total || r->total - r->typed > AX_REMOVAL_MAX_PURGES ||
             r->cursor > r->total) {
    return AX_REMOVAL_E_RANGE;
  }
  int pending = nonzero(r->hash[AX_REMOVAL_PENDING_ACTION], 32);
  if (r->phase == AX_REMOVAL_APPLYING) {
    if (!r->typed || r->cursor > r->typed || (pending && r->cursor == r->typed) ||
        (!pending && !r->cursor))
      return AX_REMOVAL_E_RANGE;
  } else if (r->phase == AX_REMOVAL_FINAL_PURGING) {
    if (r->cursor < r->typed || (pending && r->cursor == r->total) ||
        (!pending && r->cursor == r->typed))
      return AX_REMOVAL_E_RANGE;
  } else if (pending) {
    return AX_REMOVAL_E_FORMAT;
  } else if (r->phase == AX_REMOVAL_DATA_VERIFIED || r->phase == AX_REMOVAL_FINAL_PURGE_READY) {
    if (r->cursor != r->typed)
      return AX_REMOVAL_E_RANGE;
  } else if (r->phase == AX_REMOVAL_TERMINAL_SEALED) {
    if (r->cursor != r->total)
      return AX_REMOVAL_E_RANGE;
  } else if (r->cursor) {
    return AX_REMOVAL_E_RANGE;
  }
  return AX_REMOVAL_OK;
}
int32_t ax_removal_decode(const void* bytes, uint32_t count, struct ax_removal_record* out) {
  if (!bytes || !out)
    return AX_REMOVAL_E_ARGUMENT;
  if (count != AX_REMOVAL_RECORD_BYTES)
    return AX_REMOVAL_E_FORMAT;
  const uint8_t* p = bytes;
  if (!same(p, "AXURJNL2", 8) || axl_u32(p + 8) != 2 || axl_u32(p + 12) != 512 ||
      nonzero(p + 488, 20))
    return AX_REMOVAL_E_FORMAT;
  if (axl_u32(p + 508) != ~axl_crc(~0u, p, 508))
    return AX_REMOVAL_E_CRC;
  struct ax_removal_record r = {0};
  r.generation = axl_u32(p + 16);
  r.phase = axl_u32(p + 20);
  r.operation = axl_u32(p + 24);
  r.flags = axl_u32(p + 28);
  axl_copy(r.transaction, p + 32, 16);
  r.capture_sequence = axl_u32(p + 48);
  r.boot_sequence = axl_u32(p + 52);
  r.cursor = axl_u32(p + 56);
  r.total = axl_u32(p + 60);
  axl_copy(r.hash, p + 64, sizeof r.hash);
  uint32_t status = axl_u32(p + 480);
  r.status = status <= INT32_MAX ? (int32_t)status : -1 - (int32_t)(UINT32_MAX - status);
  r.typed = axl_u32(p + 484);
  int32_t result = ax_removal_validate(&r);
  if (!result)
    *out = r;
  return result;
}
int32_t ax_removal_encode(const struct ax_removal_record* input, uint8_t out[512]) {
  if (!input || !out)
    return AX_REMOVAL_E_ARGUMENT;
  struct ax_removal_record r = *input;
  int32_t result = ax_removal_validate(&r);
  if (result)
    return result;
  axl_zero(out, 512);
  axl_copy(out, "AXURJNL2", 8);
  axl_w32(out + 8, 2);
  axl_w32(out + 12, 512);
  axl_w32(out + 16, r.generation);
  axl_w32(out + 20, r.phase);
  axl_w32(out + 24, r.operation);
  axl_w32(out + 28, r.flags);
  axl_copy(out + 32, r.transaction, 16);
  axl_w32(out + 48, r.capture_sequence);
  axl_w32(out + 52, r.boot_sequence);
  axl_w32(out + 56, r.cursor);
  axl_w32(out + 60, r.total);
  axl_copy(out + 64, r.hash, sizeof r.hash);
  axl_w32(out + 480, (uint32_t)r.status);
  axl_w32(out + 484, r.typed);
  axl_w32(out + 508, ~axl_crc(~0u, out, 508));
  return AX_REMOVAL_OK;
}
void ax_removal_digest(const uint8_t bytes[512], uint8_t digest[32]) {
  struct ax_sha256 hash;
  ax_sha256_begin(&hash);
  ax_sha256_update(&hash, bytes, 512);
  ax_sha256_end(&hash, digest);
}
static int32_t transition(const struct ax_removal_record* a, const struct ax_removal_record* b,
                          uint32_t* evidence) {
  int32_t result = ax_removal_validate(a);
  if (!result)
    result = ax_removal_validate(b);
  if (result)
    return result;
  if (a->generation == UINT32_MAX || b->generation != a->generation + 1u ||
      !same(a->transaction, b->transaction, 16) || a->boot_sequence != b->boot_sequence)
    return AX_REMOVAL_E_TRANSITION;
  uint8_t wire[512], digest[32];
  result = ax_removal_encode(a, wire);
  if (result)
    return result;
  ax_removal_digest(wire, digest);
  if (!same(digest, b->hash[AX_REMOVAL_PREVIOUS_RECORD], 32))
    return AX_REMOVAL_E_TRANSITION;
  for (uint32_t i = 0; i < AX_REMOVAL_HASHES; ++i) {
    if (i == AX_REMOVAL_PREVIOUS_RECORD || i == AX_REMOVAL_PENDING_ACTION)
      continue;
    if ((a->phase == b->phase || b->phase == AX_REMOVAL_CANCELLED || nonzero(a->hash[i], 32)) &&
        !same(a->hash[i], b->hash[i], 32))
      return AX_REMOVAL_E_TRANSITION;
  }
  int capture = a->phase == AX_REMOVAL_PREPARING && b->phase == AX_REMOVAL_CAPTURED;
  if (!capture &&
      (a->capture_sequence != b->capture_sequence || a->total != b->total || a->typed != b->typed))
    return AX_REMOVAL_E_TRANSITION;
  int pending_a = nonzero(a->hash[AX_REMOVAL_PENDING_ACTION], 32);
  int pending_b = nonzero(b->hash[AX_REMOVAL_PENDING_ACTION], 32);
  *evidence = AX_REMOVAL_EVIDENCE_NONE;
  if (a->phase == b->phase) {
    if (a->cursor == b->cursor &&
        same(a->hash[AX_REMOVAL_PENDING_ACTION], b->hash[AX_REMOVAL_PENDING_ACTION], 32))
      return AX_REMOVAL_OK; /* Chained checkpoint/status update, no new grant. */
    if (a->phase != AX_REMOVAL_APPLYING && a->phase != AX_REMOVAL_FINAL_PURGING)
      return AX_REMOVAL_E_TRANSITION;
    if (!pending_a && pending_b && a->cursor == b->cursor)
      return AX_REMOVAL_OK;
    if (pending_a && !pending_b && b->cursor == a->cursor + 1u) {
      *evidence = AX_REMOVAL_EVIDENCE_ACTION;
      return AX_REMOVAL_OK;
    }
    return AX_REMOVAL_E_TRANSITION;
  }
  if (a->cursor != b->cursor)
    return AX_REMOVAL_E_TRANSITION;
  if (b->phase == AX_REMOVAL_CANCELLED)
    return a->phase <= AX_REMOVAL_BACKUP_VERIFIED ? AX_REMOVAL_OK : AX_REMOVAL_E_TRANSITION;
  switch (a->phase) {
  case AX_REMOVAL_PREPARING:
    return b->phase == AX_REMOVAL_CAPTURED ? AX_REMOVAL_OK : AX_REMOVAL_E_TRANSITION;
  case AX_REMOVAL_CAPTURED:
    return b->phase == AX_REMOVAL_BACKUP_VERIFIED ? AX_REMOVAL_OK : AX_REMOVAL_E_TRANSITION;
  case AX_REMOVAL_BACKUP_VERIFIED:
    return b->phase == AX_REMOVAL_AUTHORIZED ? AX_REMOVAL_OK : AX_REMOVAL_E_TRANSITION;
  case AX_REMOVAL_AUTHORIZED:
    return (a->typed && b->phase == AX_REMOVAL_APPLYING && pending_b) ||
                   (!a->typed && b->phase == AX_REMOVAL_DATA_VERIFIED)
               ? AX_REMOVAL_OK
               : AX_REMOVAL_E_TRANSITION;
  case AX_REMOVAL_APPLYING:
    return !pending_a && a->cursor == a->typed && b->phase == AX_REMOVAL_DATA_VERIFIED
               ? AX_REMOVAL_OK
               : AX_REMOVAL_E_TRANSITION;
  case AX_REMOVAL_DATA_VERIFIED:
    return b->phase == AX_REMOVAL_FINAL_PURGE_READY ? AX_REMOVAL_OK : AX_REMOVAL_E_TRANSITION;
  case AX_REMOVAL_FINAL_PURGE_READY:
    if (b->phase != AX_REMOVAL_FINAL_PURGING || !pending_b)
      return AX_REMOVAL_E_TRANSITION;
    *evidence = AX_REMOVAL_EVIDENCE_CAPSULE;
    return AX_REMOVAL_OK;
  case AX_REMOVAL_FINAL_PURGING:
    return !pending_a && a->cursor == a->total && b->phase == AX_REMOVAL_TERMINAL_SEALED
               ? AX_REMOVAL_OK
               : AX_REMOVAL_E_TRANSITION;
  default:
    return AX_REMOVAL_E_TRANSITION;
  }
}
int32_t ax_removal_chain(const struct ax_removal_record* a, const struct ax_removal_record* b) {
  uint32_t evidence;
  return transition(a, b, &evidence);
}
int32_t ax_removal_transition(const struct ax_removal_record* a, const struct ax_removal_record* b,
                              const struct ax_removal_evidence* proof) {
  uint32_t evidence;
  int32_t result = transition(a, b, &evidence);
  if (result)
    return result;
  if (!evidence)
    return !proof || (!proof->kind && !nonzero(proof->digest, 32)) ? AX_REMOVAL_OK
                                                                   : AX_REMOVAL_E_TRANSITION;
  uint32_t index = evidence == AX_REMOVAL_EVIDENCE_ACTION ? AX_REMOVAL_PENDING_ACTION
                                                          : AX_REMOVAL_EXPECTED_CAPSULE;
  return proof && proof->kind == evidence && same(proof->digest, a->hash[index], 32)
             ? AX_REMOVAL_OK
             : AX_REMOVAL_E_TRANSITION;
}
