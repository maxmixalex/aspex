#ifndef ASPEX_ENVIRONMENT_MIGRATION_H
#define ASPEX_ENVIRONMENT_MIGRATION_H
#include "aspex.h"
struct ax_service_scope;
#define AX_ENVIRONMENT_PATH_BYTES 4096u
/* next is repeatable from index zero and must keep the inventory stable until
 * migration/verification returns. The borrowed UTF-8 target path remains valid
 * until the next next call. The adapter assigns unique stable source IDs and
 * explicit collision/archive paths; no original source is mutated here. */
struct ax_environment_item {
  ax_u32 source_id, bytes;
  const char* path;
};
struct ax_environment_source {
  void* context;
  ax_i32 (*next)(void*, ax_u32 index, struct ax_environment_item*);
  ax_status (*read)(void*, ax_u32 source_id, ax_u32 offset, void*, ax_u32 bytes, ax_u32* count);
  ax_status (*finish)(void*, ax_u32 source_id); /* Optional; always called for a yielded item. */
};
struct ax_environment_report {
  ax_u32 copied, matched, failed_index, bytes, receipt_crc;
};
#define AX_ENVIRONMENT_RECEIPT "/System/Migration/manifest.bin"
/* Idempotent copies use bounded buffers, verified staging, exclusive target
 * publication, and owned per-source claims. A conflicting existing target is
 * never replaced. Errors retain all original objects and permit a retry after
 * more FAT space is available. This function never removes stock objects. */
ax_status ax_environment_migrate(struct ax_service_scope*, const struct ax_environment_source*,
                                 struct ax_environment_report*);
/* Re-enumerates the actual source inventory, byte-compares every source with
 * its FAT target, and validates the complete manifest before the caller may
 * retire any original Catalog/workspace objects. CRCs are accidental-damage
 * checks; source/target identity is established by exact byte comparison. */
ax_status ax_environment_verify(struct ax_service_scope*, const struct ax_environment_source*,
                                struct ax_environment_report*);
/* Read-only validation after some originals have already been retired.
 * Validates the entire receipt and every current FAT target's length/CRC.
 * Caller must compare report.receipt_crc with its durably recorded READY
 * receipt identity; this is not a replacement for first-time exact verification. */
ax_status ax_environment_verify_receipt(struct ax_service_scope*, struct ax_environment_report*);
/* Independent immutable receipts for later verified backup transactions.
 * Each receipt owns "<receipt>.pending"; the default retains manifest.pending.
 * Paths must be canonical UTF-8 long names, without traversal or 8.3 aliases.
 * Receipt names ending in .pending, Claims/Staging namespaces, and collisions
 * between targets and receipt metadata are rejected. Source IDs are globally
 * stable and disjoint because Claims/Staging are shared across transactions. */
ax_status ax_environment_migrate_to(struct ax_service_scope*, const struct ax_environment_source*,
                                    const char* receipt, struct ax_environment_report*);
ax_status ax_environment_verify_at(struct ax_service_scope*, const struct ax_environment_source*,
                                   const char* receipt, struct ax_environment_report*);
/* If non-NULL, required_path must occur exactly once, with exact UTF-8 bytes.
 * A missing or duplicated required path fails with AX_E_IO. */
ax_status ax_environment_verify_receipt_at(struct ax_service_scope*, const char* receipt,
                                           const char* required_path,
                                           struct ax_environment_report*);
#endif
