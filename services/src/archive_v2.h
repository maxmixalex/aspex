#ifndef ASPEX_SERVICE_ARCHIVE_V2_H
#define ASPEX_SERVICE_ARCHIVE_V2_H
#include "ax_archive_v2.h"
#include "ax_archive_binding.h"
#include "ax_msc_archive.h"
#include "ax_uninstall.h"

/* One invocation owns this constant-size validator. No source name table,
 * original descriptor or callback is retained after the archive scope ends. */
struct ax_archive_v2_writer {
  struct ax_archive_v2_identity identity;
  struct ax_archive_v2_scope scope;
  struct ax_archive_binding_join binding;
  uint32_t frames, files, excluded, ended, file_phase;
  uint32_t file_offset, content_crc, last_sfn_slot;
  uint32_t bound_files, tree_nested;
};
int ax_archive_v2_accept(struct ax_archive_v2_writer*, const struct ax_msc_archive_begin*,
                         const struct ax_uninstall_chunk*);
int ax_archive_v2_accept_tree_file(struct ax_archive_v2_writer*, const struct ax_msc_archive_begin*,
                                   const struct ax_uninstall_chunk*,
                                   const struct ax_archive_tree_scope*,
                                   const struct ax_archive_binding_tree_locator*);
#endif
