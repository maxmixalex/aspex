#ifndef ASPEX_STOCK_FILE_PROOF_H
#define ASPEX_STOCK_FILE_PROOF_H
#include "ax_archive_directory.h"
#include "ax_archive_v2.h"
#include "ax_sha256.h"
#include "ax_stock_fs_borrow.h"

#define AX_STOCK_FILE_CHUNK 1024u
enum ax_stock_file_phase {
  AX_STOCK_FILE_READY = 1,
  AX_STOCK_FILE_PRESENT = 2,
  AX_STOCK_FILE_ABSENT = 3,
  AX_STOCK_FILE_OPEN = 4,
  AX_STOCK_FILE_SEALED = 5,
  AX_STOCK_FILE_ENDED = 6
};
struct ax_stock_file_digest {
  uint32_t bytes;
  uint8_t sha256[32];
};
/* Process-local resident state, not a wire format or caller attestation.
 * Never modify, zero or discard it while poisoned or retaining a child.
 * All scratch belongs to the same resident transaction arena as its parent. */
struct ax_stock_file_reader {
  struct ax_stock_fs_borrow* child;
  struct ax_stock_journal* parent;
  uint32_t initialized, busy, poisoned, epoch, phase, name_units, bytes, position;
  int32_t first_status, directory_handle, file_handle;
  uint16_t name[256], native_name[261];
  uint32_t sfn_slot, first_cluster, slot_count, boundary_kind;
  uint32_t observed_files, observed_nonfiles;
  struct ax_archive_v2_slot slots[AX_ARCHIVE_V2_MAX_SLOTS];
  struct ax_archive_v2_slot lfn[AX_ARCHIVE_V2_MAX_LFN_SLOTS], outer;
  struct ax_archive_v2_names derived;
  uint8_t first[40], raw_a[32], raw_b[32], initial_handle[44], handle[44];
  uint8_t scratch[AX_STOCK_FILE_CHUNK];
  struct ax_sha256 hash;
  struct ax_stock_file_digest candidate;
  /* Internal native scoped-reader responsibility; never a caller attestation.
   * Unknown CWD or restore keeps both this state and child->scope_live. */
  struct ax_archive_directory_snapshot scope;
  uint8_t scope_pool[8][44], scope_directory_handle[44];
  uint32_t scope_active, scope_ready, scope_restore_attempted, scope_closed_mask,
      scope_bound_handles;
};
/* One fresh zeroed reader per fresh active borrow. No acquisition/release of
 * the parent's mutex, write, seek, sync, creation or removal is performed. */
int32_t ax_stock_file_reader_init(struct ax_stock_file_reader*, struct ax_stock_fs_borrow*);
/* Copy one exact UTF16 component and fully observe raw directory EOF. Reject
 * duplicate exact names, ASCII case/alias collisions and malformed LFN chains.
 * A structurally exact opaque U+FFFF LFN is preserved and may be read only by
 * its safe SFN; the original long-name API is never claimed for that case.
 * PRESENT retains its
 * directory for open binding; ABSENT closes the directory and is only an
 * exact-name observation, never mutation authority or a claim about native
 * Unicode case-folding behavior. */
int32_t ax_stock_file_scan_exact(struct ax_stock_file_reader*, const uint16_t*, uint32_t units);
/* Open only the owned PRESENT identity, once, with literal mode "r". No alias
 * fallback follows a failed open; every uncertain acquisition retains
 * ownership. */
int32_t ax_stock_file_open_bound(struct ax_stock_file_reader*);
/* Exact sequential chunks, cursor/identity checks and explicit native EOF.
 * Publish output only after both certain closes and a final lease check.
 * Output must not overlap reader, child or parent and is unchanged on failure.
 * This proves no complete chain, inventory, media durability or writer fence.
 */
int32_t ax_stock_file_read_digest(struct ax_stock_file_reader*, struct ax_stock_file_digest*);
/* Explicit cleanup, also after failure. Each certain handle can close once.
 * Uncertain ownership blocks cleanup. Poison and first errors remain retained.
 * Normal end does not end the borrow or give the parent's mutex. */
int32_t ax_stock_file_reader_end(struct ax_stock_file_reader*);
#endif
