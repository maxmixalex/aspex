#ifndef ASPEX_ARCHIVE_DIRECTORY_NATIVE_H
#define ASPEX_ARCHIVE_DIRECTORY_NATIVE_H
#include "ax_archive_fs_owner_native.h"
#include "ax_archive_v2.h"
struct ax_archive_directory_state {
  struct ax_archive_fs_state fs;
  uint32_t table, count;
  uint8_t handles[8][44];
};
int32_t ax_archive_directory_native_state(struct ax_archive_directory_state*);
/* Actual snapshot, accepted only with the exact original Main FS lease. */
int32_t ax_archive_directory_state_locked(struct ax_archive_directory_state*);
int32_t ax_archive_directory_native_cwd(const char*);
/* Fixed "*.*" enumeration; only a successful 2..7 descriptor can be owned.
 * Empty directories fail closed: original FindFirst filters dots and closes. */
int32_t ax_archive_directory_native_first(void*);
int32_t ax_archive_directory_native_close(int32_t);
int32_t ax_archive_directory_native_slot(int32_t, uint32_t, struct ax_archive_v2_slot*);
#endif
