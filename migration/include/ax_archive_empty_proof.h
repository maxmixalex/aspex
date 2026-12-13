#ifndef ASPEX_ARCHIVE_EMPTY_PROOF_H
#define ASPEX_ARCHIVE_EMPTY_PROOF_H
#include "ax_archive_v2.h"

/* No descriptor is represented by this proof. Chain digest is SHA256 of
 * "AXDCHAIN1" || LE32(revision, first_cluster) || LE32(cluster, actual_next)
 * for every allocated cluster through the exact original EOF result. */
struct ax_archive_empty_proof {
  uint32_t revision, first_cluster, parent_cluster, eof_index, passes, chain_count;
  uint32_t thread, fs_owner, completed;
  uint8_t handle[44];
  struct ax_archive_v2_slot dots[2];
  uint8_t scope_sha256[32], second_scope_sha256[32], chain_sha256[32];
};
#endif
