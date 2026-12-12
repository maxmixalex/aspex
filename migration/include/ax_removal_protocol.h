#ifndef ASPEX_REMOVAL_PROTOCOL_H
#define ASPEX_REMOVAL_PROTOCOL_H
#include <stdint.h>

/* Pure v2 record/transition validation. No function grants device permission,
 * proves an external backup/user consent, performs apply, or accesses original
 * OS APIs. A future trusted caller must verify capture, backup, authorization,
 * terminal ACK and retained inventory BEFORE supplying their bound digests.
 * This core checks only structure/monotonicity; the journal adds durability. */
#define AX_REMOVAL_RECORD_BYTES 512u
#define AX_REMOVAL_HASHES 13u
#define AX_REMOVAL_MAX_ACTIONS 65536u
#define AX_REMOVAL_MAX_PURGES 64u

enum ax_removal_status {
  AX_REMOVAL_OK = 0,
  AX_REMOVAL_E_ARGUMENT = -1,
  AX_REMOVAL_E_FORMAT = -2,
  AX_REMOVAL_E_CRC = -3,
  AX_REMOVAL_E_RANGE = -4,
  AX_REMOVAL_E_TRANSITION = -5,
  AX_REMOVAL_E_STALE = -6,
  AX_REMOVAL_E_IO = -7,
  AX_REMOVAL_E_RECOVERY = -8,
  AX_REMOVAL_E_CONFLICT = -9,
  AX_REMOVAL_E_BUSY = -10,
  AX_REMOVAL_E_ABSENT = -11
};
enum ax_removal_phase {
  AX_REMOVAL_PREPARING = 1,
  AX_REMOVAL_CAPTURED = 2,
  AX_REMOVAL_BACKUP_VERIFIED = 3,
  AX_REMOVAL_AUTHORIZED = 4,
  AX_REMOVAL_APPLYING = 5,
  AX_REMOVAL_DATA_VERIFIED = 6,
  AX_REMOVAL_FINAL_PURGE_READY = 7,
  AX_REMOVAL_FINAL_PURGING = 8,
  AX_REMOVAL_TERMINAL_SEALED = 9,
  AX_REMOVAL_CANCELLED = 10
};
enum ax_removal_hash {
  AX_REMOVAL_PLAN = 0,
  AX_REMOVAL_NATIVE_CAPTURE = 1,
  AX_REMOVAL_SEMANTIC_HEADER = 2,
  AX_REMOVAL_BACKUP_RECEIPT = 3,
  AX_REMOVAL_ACTIVE_IDENTITY = 4,
  AX_REMOVAL_FINALIZER_IMAGE = 5,
  AX_REMOVAL_ORIGINAL_IMAGE = 6,
  AX_REMOVAL_EXPECTED_CAPSULE = 7,
  AX_REMOVAL_STARTUP_WITNESS = 8,
  AX_REMOVAL_INITIAL_AUTHORIZATION = 9,
  AX_REMOVAL_TERMINAL_INVENTORY = 10,
  AX_REMOVAL_PREVIOUS_RECORD = 11,
  AX_REMOVAL_PENDING_ACTION = 12
};
struct ax_removal_record {
  uint32_t generation, phase, operation, flags;
  uint8_t transaction[16];
  uint32_t capture_sequence, boot_sequence, cursor, total;
  uint8_t hash[AX_REMOVAL_HASHES][32];
  int32_t status;
  uint32_t typed;
};
/* Trusted caller's verification evidence, not host permission or attestation.
 * ACTION binds the descriptor whose complete postcondition was independently
 * checked. CAPSULE is the SHA of independently read actual capsule bytes. */
enum ax_removal_evidence_kind {
  AX_REMOVAL_EVIDENCE_NONE = 0,
  AX_REMOVAL_EVIDENCE_ACTION = 1,
  AX_REMOVAL_EVIDENCE_CAPSULE = 2
};
struct ax_removal_evidence {
  uint32_t kind;
  uint8_t digest[32];
};
int32_t ax_removal_validate(const struct ax_removal_record*);
int32_t ax_removal_decode(const void*, uint32_t, struct ax_removal_record*);
int32_t ax_removal_encode(const struct ax_removal_record*, uint8_t[512]);
void ax_removal_digest(const uint8_t[512], uint8_t[32]);
/* Structure-only validation is for inspecting an existing chain. It is never
 * enough to publish a completion or advance beyond capsule preparation. */
int32_t ax_removal_chain(const struct ax_removal_record*, const struct ax_removal_record*);
int32_t ax_removal_transition(const struct ax_removal_record*, const struct ax_removal_record*,
                              const struct ax_removal_evidence*);
#endif
