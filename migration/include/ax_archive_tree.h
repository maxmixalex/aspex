#ifndef ASPEX_ARCHIVE_TREE_H
#define ASPEX_ARCHIVE_TREE_H
#include "ax_archive_directory.h"
#include "ax_archive_empty_proof.h"
#include "ax_sha256.h"
/* Format4 adds explicit parent-bound scopes. These pure records convey no
 * permission to write/delete or to accept an unauthenticated device. */
#define AX_ARCHIVE_TREE_SCOPE_BYTES 320u
#define AX_ARCHIVE_TREE_EMPTY_BYTES 384u
#define AX_ARCHIVE_TREE_END_BYTES 144u
#define AX_ARCHIVE_TREE_RAW_BYTES 44u
#define AX_ARCHIVE_TREE_MAX_DEPTH 4u
#define AX_ARCHIVE_TREE_MAX_SLOTS 65536u
#define AX_ARCHIVE_TREE_ROOT_PARENT 0xffffffffu
struct ax_archive_tree_scope {
  uint32_t id, parent, depth, first_cluster, parent_cluster;
  int32_t descriptor;
  uint8_t sha256[32];
  struct ax_archive_directory_snapshot snapshot;
  uint8_t handle[44];
};
struct ax_archive_tree_empty_scope {
  uint32_t id, parent, depth;
  uint8_t sha256[32];
  struct ax_archive_empty_proof proof;
};
struct ax_archive_tree_chain_digest {
  struct ax_sha256 hash;
  uint32_t count, next, complete;
};
struct ax_archive_tree_digest {
  struct ax_sha256 hash;
  uint32_t count, members, ended;
};
/* Root has null parent/identity; a child must bind both exact decoded records. */
int32_t ax_archive_tree_scope_decode(const void*, uint32_t,
                                     const struct ax_archive_tree_scope* parent,
                                     const void* identity, uint32_t identity_bytes,
                                     struct ax_archive_tree_scope*);
int32_t ax_archive_tree_scope_encode(const struct ax_archive_tree_scope* parent,
                                     const void* identity, uint32_t identity_bytes,
                                     const struct ax_archive_directory_snapshot*, int32_t,
                                     const uint8_t handle[44], void*, uint32_t, uint32_t*);
int32_t ax_archive_tree_raw_decode(const void*, uint32_t, uint32_t expected,
                                   struct ax_archive_v2_slot*);
void ax_archive_tree_digest_begin(struct ax_archive_tree_digest*,
                                  const struct ax_archive_tree_scope*);
int32_t ax_archive_tree_digest_add(struct ax_archive_tree_digest*,
                                   const struct ax_archive_tree_scope*, const void*, uint32_t);
int32_t ax_archive_tree_digest_end(const struct ax_archive_tree_digest*, uint8_t output[32]);
int32_t ax_archive_tree_end_decode(const void*, uint32_t, const struct ax_archive_tree_scope*,
                                   uint32_t members, uint32_t last_slot,
                                   const struct ax_archive_tree_digest*,
                                   const struct ax_archive_tree_digest*);
int32_t ax_archive_tree_end_encode(const struct ax_archive_tree_scope*, uint32_t members,
                                   uint32_t last_slot, const struct ax_archive_tree_digest*,
                                   const struct ax_archive_tree_digest*, void*, uint32_t,
                                   uint32_t*);

int32_t ax_archive_tree_empty_decode(const void*, uint32_t,
                                     const struct ax_archive_tree_scope* parent,
                                     const void* identity, uint32_t identity_bytes,
                                     struct ax_archive_tree_empty_scope*);
int32_t ax_archive_tree_empty_encode(const struct ax_archive_tree_scope* parent,
                                     const void* identity, uint32_t identity_bytes,
                                     const struct ax_archive_empty_proof*, void*, uint32_t,
                                     uint32_t*);
void ax_archive_tree_empty_digest_begin(struct ax_archive_tree_digest*,
                                        const struct ax_archive_tree_empty_scope*);
int32_t ax_archive_tree_empty_digest_add(struct ax_archive_tree_digest*,
                                         const struct ax_archive_tree_empty_scope*, const void*,
                                         uint32_t);
int32_t ax_archive_tree_empty_end_decode(const void*, uint32_t,
                                         const struct ax_archive_tree_empty_scope*,
                                         const struct ax_archive_tree_digest*,
                                         const struct ax_archive_tree_digest*);
int32_t ax_archive_tree_empty_end_encode(const struct ax_archive_tree_empty_scope*,
                                         const struct ax_archive_tree_digest*,
                                         const struct ax_archive_tree_digest*, void*, uint32_t,
                                         uint32_t*);

void ax_archive_tree_empty_chain_begin(struct ax_archive_tree_chain_digest*,
                                       const struct ax_archive_tree_empty_scope*);
int32_t ax_archive_tree_empty_chain_add(struct ax_archive_tree_chain_digest*,
                                        const struct ax_archive_tree_empty_scope*, const void*,
                                        uint32_t, uint32_t, uint8_t visited[8192]);
#endif
