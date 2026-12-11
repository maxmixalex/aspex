/* Included by the native archive producer so format4 uses the identical v3
 * file identity/open/binding/content/seal path. All CWD and directory handle
 * transitions occur under a checked Main lease; transport emits occur only
 * after that lease is released. No mutation or deletion ABI is linked. */
#include "ax_archive_directory.h"
#include "ax_archive_directory_native.h"
#include "ax_archive_tree.h"

static char tree_path[AX_ARCHIVE_DIRECTORY_PATH_BYTES];
static uint32_t tree_ordinal, tree_exclusions;
static uint32_t tree_live, tree_close_attempted;
static uint32_t tree_word(const uint8_t* p) {
  return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}
static uint32_t tree_cluster(const uint8_t* p) {
  return (uint32_t)p[26] | (uint32_t)p[27] << 8 | (uint32_t)p[20] << 16 | (uint32_t)p[21] << 24;
}
static int tree_pool(const struct ax_archive_directory_state* before,
                     const struct ax_archive_directory_state* after, int directory) {
  /* An idle NAND mutex retains the most recent owner's word. A real
   * intervening original read may change it without taking our FS lease. */
  if (before->fs.nand_count || after->fs.nand_count)
    return 0;
  struct ax_archive_fs_state prior = before->fs, current = after->fs;
  prior.nand_owner = current.nand_owner = 0;
  if (!equal(&prior, &current, sizeof prior) || before->table != after->table ||
      before->count != after->count ||
      tree_word(before->handles[0] + 4) != tree_word(after->handles[0] + 4))
    return 0;
  for (uint32_t i = 2; i < 8; ++i)
    if ((int)i != directory && !equal(before->handles[i], after->handles[i], 44))
      return 0;
  return 1;
}
static int tree_release(int status) {
  int released = ax_archive_fs_release(&file_owner);
  if (ax_archive_fs_uncertain(&file_owner))
    ax_archive_owner_uncertain(released);
  return status ? status : released;
}
static int tree_take(void) {
  clear(&file_owner, sizeof file_owner);
  int status = ax_archive_fs_acquire(&file_owner);
  if (ax_archive_fs_uncertain(&file_owner))
    ax_archive_owner_uncertain(status);
  return status;
}
static int tree_enter(uint32_t depth, uint32_t first, uint32_t parent, int* directory,
                      struct original_entry* entry, const uint8_t* parent_identity,
                      uint32_t parent_identity_bytes, uint32_t* scope_bytes) {
  int status = tree_take();
  if (status)
    return status;
  struct ax_archive_directory_snapshot snapshot;
  struct ax_archive_directory_state before, after;
  status = ax_archive_directory_enter_locked(tree_path, first, parent, &snapshot);
  if (!status)
    status = ax_archive_directory_state_locked(&before);
  if (!status && *directory < 0) {
    *directory = ax_uninstall_findfirst(entry, "*.*");
    if (*directory < 2 || *directory >= 8 || before.handles[*directory][0])
      ax_archive_owner_uncertain(AX_E_IO);
    tree_live |= 1u << depth;
    tree_close_attempted &= ~(1u << depth);
    status = ax_archive_directory_state_locked(&after);
    if (!status && !tree_pool(&before, &after, *directory))
      status = AX_E_IO;
  }
  if (!status && first)
    status = ax_archive_directory_capture_locked(*directory, &snapshot);
  if (!status)
    status = ax_archive_directory_state_locked(&after);
  if (!status && (after.handles[*directory][0] != 1 || after.handles[*directory][2] != 0x11 ||
                  tree_word(after.handles[*directory] + 4) != first))
    status = AX_E_IO;
  if (!status && scope_bytes) {
    status = ax_archive_tree_scope_encode(
        depth ? &tree_scopes[depth - 1] : 0, parent_identity, parent_identity_bytes, &snapshot,
        *directory, after.handles[*directory], frame.data, sizeof frame.data, scope_bytes);
    if (!status)
      status = ax_archive_tree_scope_decode(frame.data, *scope_bytes,
                                            depth ? &tree_scopes[depth - 1] : 0, parent_identity,
                                            parent_identity_bytes, &tree_scopes[depth]);
  }
  return tree_release(status);
}
static int tree_close(int directory, uint32_t depth) {
  int status = tree_take();
  if (status)
    return status;
  struct ax_archive_directory_state before, after;
  status = ax_archive_directory_state_locked(&before);
  if (!status) {
    tree_close_attempted |= 1u << depth;
    status = close_original(directory);
  }
  if (!status)
    status = ax_archive_directory_state_locked(&after);
  if (!status && (after.handles[directory][0] || !tree_pool(&before, &after, directory)))
    status = AX_E_IO;
  if (status)
    ax_archive_owner_uncertain(status);
  tree_live &= ~(1u << depth);
  return tree_release(0);
}
static int tree_raw(int directory, struct ax_archive_tree_scope* scope,
                    struct ax_archive_tree_digest* digest, uint32_t kind) {
  ax_archive_tree_digest_begin(digest, scope);
  for (uint32_t index = 0; index < AX_ARCHIVE_TREE_MAX_SLOTS; ++index) {
    struct ax_archive_v2_slot slot;
    int status = read_slot(directory, index, &slot);
    if (status)
      return status;
    uint32_t header[3] = {index, slot.token_low, slot.token_high};
    for (uint32_t i = 0; i < 12; ++i)
      frame.data[i] = ((const uint8_t*)header)[i];
    for (uint32_t i = 0; i < 32; ++i)
      frame.data[12 + i] = slot.raw[i];
    status = ax_archive_tree_digest_add(digest, scope, frame.data, AX_ARCHIVE_TREE_RAW_BYTES);
    if (!status)
      status =
          emit(kind, scope->id, AX_ARCHIVE_TREE_RAW_BYTES, index, AX_ARCHIVE_TREE_RAW_BYTES, 0);
    if (status || digest->ended)
      return status;
  }
  return AX_E_RANGE;
}
static int tree_append(uint32_t length, const struct ax_archive_v2_identity* item, uint32_t* end) {
  if (length > 3) {
    if (length >= sizeof tree_path - 1)
      return AX_E_RANGE;
    tree_path[length++] = '/';
  }
  for (uint32_t i = 0; i < item->alias_bytes; i += 2) {
    if (item->alias_name[i + 1] || item->alias_name[i] < 33 || item->alias_name[i] >= 127 ||
        length >= sizeof tree_path - 1)
      return AX_E_TYPE;
    tree_path[length++] = (char)item->alias_name[i];
  }
  tree_path[length] = 0;
  *end = length;
  return 0;
}
static int tree_dot(int directory, const struct original_entry* entry,
                    const struct ax_archive_tree_scope* scope) {
  if (!scope->first_cluster || !entry->next || entry->next > 2 || entry->attributes != 0x10 ||
      entry->size)
    return 0;
  uint32_t index = entry->next - 1;
  struct ax_archive_v2_slot slot;
  if (read_slot(directory, index, &slot) ||
      slot.token_low != scope->snapshot.dots[index].token_low ||
      slot.token_high != scope->snapshot.dots[index].token_high ||
      !equal(slot.raw, scope->snapshot.dots[index].raw, 32) ||
      entry->location[0] != slot.token_low || entry->location[1] != slot.token_high ||
      entry->alias[0] != '.' || (index && entry->alias[1] != '.') || entry->alias[index + 1])
    return 0;
  return 1;
}
static int tree_walk(uint32_t depth, uint32_t first, uint32_t parent, uint32_t length,
                     const uint8_t* parent_identity, uint32_t parent_identity_bytes) {
  if (depth > AX_ARCHIVE_TREE_MAX_DEPTH)
    return AX_E_RANGE;
  tree_depth = depth;
  int directory = -1;
  struct original_entry entry = {0};
  uint32_t bytes = 0, members = 0, last_slot = 0;
  int status = tree_enter(depth, first, parent, &directory, &entry, parent_identity,
                          parent_identity_bytes, &bytes);
  struct ax_archive_tree_scope* scope = &tree_scopes[depth];
  struct ax_archive_tree_digest before, after;
  if (!status)
    status = emit(14, scope->id, bytes, 0, bytes, 1);
  if (!status)
    status = tree_raw(directory, scope, &before, 15);
  while (!status) {
    if (first && entry.next && entry.next <= 2) {
      if (!tree_dot(directory, &entry, scope))
        status = AX_E_TYPE;
    } else {
      if (tree_ordinal >= AX_ARCHIVE_V2_MAX_FILES || members >= before.members) {
        status = AX_E_RANGE;
        break;
      }
      status = capture_identity(directory, &entry, tree_ordinal);
      if (!status && members && identity.sfn_slot <= last_slot)
        status = AX_E_TYPE;
      if (!status && identity.sfn_slot >= before.count - 1u)
        status = AX_E_TYPE;
      if (status)
        break;
      last_slot = identity.sfn_slot;
      members++;
      tree_ordinal++;
      if (identity.attributes & 0x10u) {
        uint32_t child_length = 0;
        uint8_t child_identity[AX_ARCHIVE_V2_MAX_IDENTITY];
        uint32_t child_bytes = identity_wire_bytes, child = tree_cluster(slots[0].raw);
        for (uint32_t i = 0; i < child_bytes; ++i)
          child_identity[i] = identity_wire[i];
        status = tree_append(length, &identity, &child_length);
        if (!status)
          status = tree_walk(depth + 1, child, first, child_length, child_identity, child_bytes);
        tree_path[length] = 0;
        tree_depth = depth;
        if (!status)
          status = tree_enter(depth, first, parent, &directory, &entry, 0, 0, 0);
      } else {
        status = capture_content(directory, &tree_exclusions);
        if (close_uncertain)
          ax_archive_owner_uncertain(status ? status : AX_E_IO);
      }
    }
    if (status)
      break;
    clear(&entry, sizeof entry);
    int next = ((int (*)(int, void*))AX_STOCK(FILE_FIND_NEXT))(directory, &entry);
    if ((uint32_t)next == AX_ARCHIVE_V2_DIRECTORY_END)
      break;
    if (next)
      status = next;
  }
  if (!status && members != before.members)
    status = AX_E_TYPE;
  if (!status)
    status = tree_raw(directory, scope, &after, 16);
  if (directory >= 2 && directory < 8 && (tree_live & (1u << depth))) {
    int closed = tree_close(directory, depth);
    if (!status)
      status = closed;
  }
  if (!status)
    status = ax_archive_tree_end_encode(scope, members, last_slot, &before, &after, frame.data,
                                        sizeof frame.data, &bytes);
  return status ? status : emit(17, scope->id, bytes, 0, bytes, 0);
}
static int export_tree(void) {
  tree_path[0] = 'A';
  tree_path[1] = ':';
  tree_path[2] = '/';
  tree_path[3] = 0;
  tree_ordinal = tree_exclusions = tree_depth = tree_live = tree_close_attempted = 0;
  for (uint32_t i = 0; i < 400; ++i)
    frame.data[i] = ((const uint8_t*)AX_STOCK(FUNCTION_DEFAULTS))[i];
  int status = emit(6, 0, 400, 0, 400, 2);
  if (!status) {
    const uint8_t* startup = (const uint8_t*)transport->startup;
    for (uint32_t i = 0; i < 96; ++i)
      frame.data[i] = startup[i];
    status = emit(7, 0, 96, 0, 96, 1);
  }
  if (!status)
    status = tree_walk(0, 0, 0, 3, 0, 0);
  tree_path[3] = 0;
  int restore = tree_take();
  if (!restore) {
    struct ax_archive_directory_snapshot snapshot;
    restore = ax_archive_directory_enter_locked(tree_path, 0, 0, &snapshot);
    restore = tree_release(restore);
  }
  if (restore || tree_live)
    ax_archive_owner_uncertain(restore ? restore : AX_E_IO);
  if (!status && tree_exclusions != 1)
    status = AX_E_TYPE;
  return status ? status : emit(2, tree_ordinal, 0, 0, 0, 0);
}
