#ifndef ASPEX_MSC_TREE_H
#define ASPEX_MSC_TREE_H

#include "ax_exchange.h"

#define AX_MSC_TREE_HEADER_BYTES 192u
#define AX_MSC_TREE_MAX_DEPTH 128u
#define AX_MSC_TREE_MAX_RECORDS 262144u
#define AX_MSC_TREE_MAX_SIBLINGS 1024u
#define AX_MSC_TREE_MAX_PATH_UNITS 4096u
#define AX_MSC_TREE_MAX_STEPS 16777216u

struct ax_msc_tree_context {
  ax_u32 sequence, sectors;
  ax_u8 nonce[16], native_sha256[32];
};
struct ax_msc_tree_slot {
  ax_u32 role, bank, bytes;
};
struct ax_msc_tree_request {
  struct ax_msc_tree_context context;
  ax_u32 slot_count;
  struct ax_msc_tree_slot slots[6];
  ax_u8 expected[AX_MSC_TREE_HEADER_BYTES];
  /* Optional trusted read-only observation of the final recomputation. It may
   * receive a prefix before a later error. Never treat output as authorization.
   * Each call is at most 512 bytes; ordinary builds need no observer. */
  void* observer_context;
  ax_status (*observe)(void*, const void*, ax_u32);
};
struct ax_msc_tree_report {
  ax_u32 complete;
  ax_u32 records, directories, files, controls, file_bytes, total_bytes;
  ax_u32 cardinality_steps, directory_steps, file_read_bytes, sector_reads;
  ax_u32 workspace_bytes, lfn_bytes;
  ax_u8 header[AX_MSC_TREE_HEADER_BYTES], semantic_sha256[32];
};

/* Internal storage contract, not public SDK or apply authorization. The caller
 * must supply context and slots from independently protected state, and ensure
 * original-OS/USB quiescence. The function exclusively leases a clean volume,
 * computes two matching canonical trees without writing any source byte, and
 * compares both to the complete expected header. All handles/allocations/lease
 * are released on failure. No ordinary path can be used by an observer. */
ax_status ax_msc_tree_verify(struct ax_exchange*, const struct ax_msc_tree_request*,
                             struct ax_msc_tree_report*);

#endif
