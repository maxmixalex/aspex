#ifndef ASPEX_SERVICE_ARCHIVE_TREE_H
#define ASPEX_SERVICE_ARCHIVE_TREE_H
#include "archive_v2.h"
#include "ax_archive_tree.h"
struct ax_archive_tree_writer_scope {
  struct ax_archive_tree_scope scope;
  struct ax_archive_tree_digest before, after;
  uint32_t members, last_slot, after_started;
};
/* Constant-size resident grammar. The independent host additionally joins
 * every identity to its complete raw census and rejects global aliases. */
struct ax_archive_tree_writer {
  struct ax_archive_v2_writer file;
  struct ax_archive_tree_writer_scope scopes[AX_ARCHIVE_TREE_MAX_DEPTH + 1];
  uint8_t pending[AX_ARCHIVE_V2_MAX_IDENTITY];
  uint32_t pending_bytes, depth, root_seen, root_closed, directories;
};
int ax_archive_tree_accept(struct ax_archive_tree_writer*, const struct ax_msc_archive_begin*,
                           const struct ax_uninstall_chunk*);
#endif
