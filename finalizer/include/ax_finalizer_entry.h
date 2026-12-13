#ifndef ASPEX_FINALIZER_ENTRY_H
#define ASPEX_FINALIZER_ENTRY_H
#include "ax_finalizer_admission.h"

/* Fixed little-endian ARM report, read by the passive observer only after the
 * native park symbol. It is NOT accepted as an unauthenticated host receipt.
 * The independent gate binds actual RSP replies, park PC, relocated code and
 * source NAND, and reopens the external backup before stock restoration.
 */
struct ax_finalizer_terminal_report {
  uint8_t magic[8];
  uint32_t version, bytes, stage;
  int32_t status;
  uint8_t admission_sha256[32], code_sha256[32], plan_sha256[32], capsule_sha256[32];
  uint8_t inventory_sha256[32];
  uint32_t removed_controls, absent_controls, freed_control_clusters, member_count;
  uint32_t fs_owned, producer_owned, worker_owned, poisoned, unknown_owners;
  uint32_t reserved[9];
  uint8_t sealed_record[512];
  uint8_t control_manifest_sha256[32];
  uint8_t unused[224];
};
_Static_assert(sizeof(struct ax_finalizer_terminal_report) == 1024u, "terminal wire layout");
extern struct ax_finalizer_terminal_report ax_finalizer_terminal_report;
int32_t ax_finalizer_entry(const struct ax_finalizer_admission*);
/* Never returns to the original manager, including failure. The immutable
 * loader owns the allocation until an external cold reset/recovery. */
void ax_finalizer_terminal_park(const struct ax_finalizer_terminal_report*);
#endif
