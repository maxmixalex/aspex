#ifndef ASPEX_STOCK_FILE_SCOPE_INTERNAL_H
#define ASPEX_STOCK_FILE_SCOPE_INTERNAL_H
#include "ax_stock_file_proof.h"
/* Only the native tree verifier supplies a path derived from its immutable,
 * structurally checked SFN tree. This function itself captures the actual
 * original CWD/pool/dots under the existing borrow; no success bool or callback
 * substitutes for that observation. A failed attempt retains scope ownership.
 */
int32_t ax_stock_file_reader_init_scoped(struct ax_stock_file_reader*, struct ax_stock_fs_borrow*,
                                         const char* absolute_sfn_path, uint32_t first_cluster,
                                         uint32_t parent_cluster);
/* Full sequential raw census, with double reads and an owned real FindFirst
 * descriptor. next stops after the first actual EOF; end restores root. */
int32_t ax_stock_directory_reader_begin(struct ax_stock_file_reader*);
int32_t ax_stock_directory_reader_next(struct ax_stock_file_reader*, struct ax_archive_v2_slot*);
#endif
