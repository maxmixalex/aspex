#ifndef ASPEX_ARCHIVE_DIRECTORY_H
#define ASPEX_ARCHIVE_DIRECTORY_H
#include "ax_archive_v2.h"
#define AX_ARCHIVE_DIRECTORY_PATH_BYTES 512u
/* Caller owns the exact Main FS lease throughout this read-only observation.
 * Original CWD uses handle 1 and changes handle 0, without directory mutation.
 * Any failure retains the outer owner; this API grants no deletion authority. */
struct ax_archive_directory_snapshot {
  uint32_t phase, revision, thread, fs_owner, first_cluster, parent_cluster;
  uint8_t handle[44];
  struct ax_archive_v2_slot dots[2];
};
/* Absolute safe ASCII SFN path: A:/ or A:/COMPONENT[/COMPONENT...].
 * Root and parent clusters are zero. Child cluster is >=2. Output records
 * reached phases even on failure; only return zero plus phase4 is complete.
 * Parent/manifest/full FAT/content verification remains the caller's duty. */
int32_t ax_archive_directory_enter_locked(const char*, uint32_t expected_cluster,
                                          uint32_t expected_parent_cluster,
                                          struct ax_archive_directory_snapshot*);
/* Complete a child scope through an actually owned findfirst descriptor.
 * CWD handle 0 is not a readable directory file. The caller retains the
 * descriptor on failure and closes it exactly once after successful use. */
int32_t ax_archive_directory_capture_locked(int32_t descriptor,
                                            struct ax_archive_directory_snapshot*);
#endif
