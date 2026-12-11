#ifndef ASPEX_SERVICE_ARCHIVE_TREE_H
#define ASPEX_SERVICE_ARCHIVE_TREE_H
#include "archive_v2.h"
#include "ax_archive_tree.h"
struct ax_archive_tree_node {
  union {
    struct ax_archive_tree_scope scope;
    struct ax_archive_tree_empty_scope empty_scope;
  };
  uint32_t is_empty;
  struct ax_archive_tree_digest before, after;
  struct ax_archive_tree_chain_digest chain;
  uint32_t members, last_slot, after_started;
};
struct ax_archive_tree_writer {
  struct ax_archive_v2_writer file;
  struct ax_archive_binding_tree_locator file_locator;
  struct ax_archive_tree_node nodes[AX_ARCHIVE_TREE_MAX_DEPTH + 1u];
  uint8_t pending[AX_ARCHIVE_V2_MAX_IDENTITY];
  uint8_t empty_visited[8192];
  uint32_t pending_bytes, depth, frames, files, directories, excluded, ended;
};
int ax_archive_tree_accept(struct ax_archive_tree_writer*, const struct ax_msc_archive_begin*,
                           const struct ax_uninstall_chunk*);
#endif
