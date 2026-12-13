#ifndef ASPEX_ARCHIVE_FS_OWNER_NATIVE_H
#define ASPEX_ARCHIVE_FS_OWNER_NATIVE_H
#include "ax_archive_fs_owner.h"

/* Resident RAM snapshot and the two exact original no-argument FS wrappers.
 * The original wrappers normally return zero; their error branches trap. */
int32_t ax_archive_fs_native_state(struct ax_archive_fs_state*);
int32_t ax_archive_fs_native_take(void);
int32_t ax_archive_fs_native_give(void);
#endif
