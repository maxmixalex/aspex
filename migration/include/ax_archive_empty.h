#ifndef ASPEX_ARCHIVE_EMPTY_H
#define ASPEX_ARCHIVE_EMPTY_H
#include "ax_archive_cache_read.h"
#include "ax_archive_directory.h"
#include "ax_sha256.h"

#define AX_ARCHIVE_EMPTY_VISITED_BYTES 8192u
#define AX_ARCHIVE_EMPTY_EOF 0xf0305008u
#include "ax_archive_empty_proof.h"

struct ax_archive_empty {
  struct ax_archive_directory_state root, scope;
  struct ax_archive_cache_owner cache;
  struct ax_archive_cache_geometry geometry;
  struct ax_archive_empty_proof first, result;
  struct ax_sha256 chain_hash, scope_hash;
  uint8_t* visited;
  const char* path;
  uint32_t path_bytes, initialized, busy, poisoned, scope_live, closed, complete, nonempty;
  uint32_t phase, first_cluster, parent_cluster, cursor, local, index, count, saw_eof;
  /* Valid only after step returns zero: kind0=no data, kind1=raw slot,
   * kind2=actual FAT pair, kind3=successfully read live raw (known nonempty).
   * A kind3 result allows only healthy close, never finish or another step.
   * pass0 is the initial full chain, pass1/2 the
   * corresponding raw scan's full chain. Never infer next from counts. */
  uint32_t event_kind, event_pass, event_cluster, event_next;
  int32_t first_status;
};
/* Existing real Main FS lease only; no take/give, permission flag or callback.
 * The caller derives path/first/parent from its exact parent identity proof.
 * A step performs one original CWD, raw-slot or FAT operation. slot_present
 * is output only, and is set solely after an actual successful slot read.
 * Caller-owned visited storage must remain resident and exclusive. */
int32_t ax_archive_empty_begin_locked(struct ax_archive_empty*, const char* path, uint32_t first,
                                      uint32_t parent,
                                      uint8_t visited[AX_ARCHIVE_EMPTY_VISITED_BYTES]);
int32_t ax_archive_empty_step_locked(struct ax_archive_empty*, struct ax_archive_v2_slot*,
                                     uint32_t* slot_present);
/* A healthy partial scan may be closed solely to finish a bounded read chunk;
 * it cannot publish an empty proof. Any unknown native owner prevents close.
 * No transport/managed callback may occur until this succeeds AND the caller
 * has certainly released its outer FS lease. A resumed chunk uses a fresh
 * owner/root baseline; this state cannot be resumed or reset after close. */
int32_t ax_archive_empty_close_locked(struct ax_archive_empty*);
int32_t ax_archive_empty_finish_locked(struct ax_archive_empty*, struct ax_archive_empty_proof*);
#endif
