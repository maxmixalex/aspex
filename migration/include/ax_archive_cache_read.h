#ifndef ASPEX_ARCHIVE_CACHE_READ_H
#define ASPEX_ARCHIVE_CACHE_READ_H
#include "ax_archive_directory_native.h"
#include "ax_archive_cache_read_native.h"

/* Internal original-filesystem cache reference. No descriptor is invented or
 * edited. The enclosing resident scope/FS/fence owner must remain held, and
 * must retain responsibility on ANY failure. A poisoned owner is never reset
 * or retried. A new zero owner may be used only after a certain prior release.
 */
struct ax_archive_cache_owner {
  uint32_t attempted, live, release_attempted, poisoned, token;
  const uint8_t* pointer;
  int32_t first_status;
};
struct ax_archive_cache_geometry {
  uint32_t revision, sector_bytes, cluster_sectors, total_sectors, data_sector, kind;
};
/* Actual fixed drive/FAT metadata and native-region alias check, never a
 * caller-supplied geometry or permission. No native reference is acquired. */
int32_t ax_archive_cache_geometry_locked(const struct ax_archive_directory_state*,
                                         struct ax_archive_cache_geometry*);
int32_t ax_archive_cache_storage_locked(const struct ax_archive_directory_state*, const void*,
                                        uint32_t);
/* One original drive-zero FAT-next read. The original routine owns its
 * nested cache reference; both full tables must be unowned/clean, with exact
 * metadata/buffer extent, and a valid next/EOF result before release is known. */
int32_t ax_archive_cache_next_locked(struct ax_archive_cache_owner*,
                                     const struct ax_archive_directory_state*, uint32_t cluster,
                                     uint32_t* next);

/* Read exactly one raw directory slot from a bounded cluster in drive zero.
 * Native geometry derives the sector; no arbitrary drive/sector/address API
 * exists. scope is a previously captured real CWD pool and is checked again
 * before and after every native boundary. The enclosing empty/tree verifier
 * separately proves that cluster belongs to scope's complete original FAT
 * chain; this primitive alone is not an inventory/empty/deletion proof.
 *
 * Output is unchanged unless the read, token/pointer/refcount proof, release,
 * and final scope proof ALL succeed. NULL acquire and unknown release retain
 * owner.live and poison it; no cleanup call or retry is then attempted.
 * Exact original-function profiles are Rev17818 and Rev19148.
 */
int32_t ax_archive_cache_slot_locked(struct ax_archive_cache_owner*,
                                     const struct ax_archive_directory_state* scope,
                                     uint32_t cluster, uint32_t cluster_slot,
                                     uint32_t logical_index, struct ax_archive_v2_slot* output);
#endif
