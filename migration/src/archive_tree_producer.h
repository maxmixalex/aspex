/* Private implementation of the optional original-filesystem tree producer.
 * Core never calls these routines. CWD is changed only under the checked Main
 * filesystem lease and restored to A:/ before every transport callback. */
static uint32_t tree_word(const uint8_t* p) {
  return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}
static void tree_copy(void* output, const void* input, uint32_t count) {
  uint8_t* a = output;
  const uint8_t* b = input;
  for (uint32_t i = 0; i < count; ++i)
    a[i] = b[i];
}
static void tree_put(uint8_t* p, uint32_t word) {
  for (uint32_t i = 0; i < 4; ++i)
    p[i] = (uint8_t)(word >> (8u * i));
}
static int tree_cursor_same(const uint8_t* a, const uint8_t* b) {
  for (uint32_t i = 0; i < 44; ++i)
    if (!(i >= 8 && i <= 24) && !(i >= 36 && i < 40) && a[i] != b[i])
      return 0;
  return 1;
}
static void tree_take(void) {
  clear(&file_owner, sizeof file_owner);
  int status = ax_archive_fs_acquire(&file_owner);
  if (status || ax_archive_fs_uncertain(&file_owner))
    ax_archive_owner_uncertain(status ? status : AX_E_IO);
}
static void tree_state(uint32_t cluster, struct ax_archive_directory_state* state) {
  int status = ax_archive_directory_state_locked(state);
  if (status || state->count != 8 || state->table != AX_ARCHIVE_BINDING_TABLE ||
      state->handles[0][0] != 1 || state->handles[1][0] ||
      tree_word(state->handles[0] + 4) != cluster)
    ax_archive_owner_uncertain(status ? status : AX_E_IO);
  for (uint32_t i = 0; i <= AX_ARCHIVE_TREE_MAX_DEPTH; ++i) {
    const struct tree_producer_node* n = tree_nodes + i;
    if (!n->live)
      continue;
    if (n->scope.descriptor < 2 || n->scope.descriptor >= 8)
      ax_archive_owner_uncertain(AX_E_IO);
    const uint8_t* h = state->handles[n->scope.descriptor];
    if (!tree_cursor_same(h, n->initial_handle) || h[0] != 1 || h[2] != 0x11u ||
        tree_word(h + 4) != n->scope.first_cluster)
      ax_archive_owner_uncertain(AX_E_IO);
  }
  if (tree_file >= 2 && !tree_cursor_same(state->handles[tree_file], tree_file_handle))
    ax_archive_owner_uncertain(AX_E_IO);
}
static void tree_stable(const struct ax_archive_directory_state* before,
                        const struct ax_archive_directory_state* after, int descriptor,
                        uint32_t closed) {
  if (descriptor < 2 || descriptor >= 8 || before->table != after->table ||
      before->count != after->count)
    ax_archive_owner_uncertain(AX_E_IO);
  for (uint32_t i = 0; i < 8; ++i)
    if (i != (uint32_t)descriptor && !equal(before->handles[i], after->handles[i], 44))
      ax_archive_owner_uncertain(AX_E_IO);
  if (closed ? after->handles[descriptor][0] != 0
             : !tree_cursor_same(before->handles[descriptor], after->handles[descriptor]))
    ax_archive_owner_uncertain(AX_E_IO);
}
static void tree_root(void) {
  struct ax_archive_directory_snapshot root;
  int status = ax_archive_directory_capture_locked("A:/", 0, 0, &root);
  if (status || root.phase != 4)
    ax_archive_owner_uncertain(status ? status : AX_E_IO);
}
static void tree_give(void) {
  struct ax_archive_directory_state state;
  tree_state(0, &state);
  int status = ax_archive_fs_release(&file_owner);
  if (status || ax_archive_fs_uncertain(&file_owner))
    ax_archive_owner_uncertain(status ? status : AX_E_IO);
}
static int tree_read_slot(int descriptor, uint32_t index, struct ax_archive_v2_slot* slot) {
  tree_take();
  struct ax_archive_directory_state before, after;
  tree_state(0, &before);
  int status = read_slot_original(descriptor, index, slot);
  tree_state(0, &after);
  tree_stable(&before, &after, descriptor, 0);
  tree_give();
  return status;
}
static int tree_read_file(int descriptor, void* output, uint32_t count) {
  if (descriptor != tree_file)
    ax_archive_owner_uncertain(AX_E_IO);
  tree_take();
  struct ax_archive_directory_state before, after;
  tree_state(0, &before);
  int got = ((int (*)(int, void*, uint32_t))AX_STOCK(FILE_READ))(descriptor, output, count);
  tree_state(0, &after);
  tree_stable(&before, &after, descriptor, 0);
  tree_give();
  return got;
}
static int tree_close(int descriptor) {
  tree_take();
  struct ax_archive_directory_state before, after;
  tree_state(0, &before);
  if (descriptor < 2 || descriptor >= 8 || !before.handles[descriptor][0])
    ax_archive_owner_uncertain(AX_E_IO);
  int status = ((int (*)(int))AX_STOCK(FILE_CLOSE))(descriptor);
  if (status)
    ax_archive_owner_uncertain(status);
  if (descriptor == tree_file)
    tree_file = -1;
  for (uint32_t i = 0; i <= AX_ARCHIVE_TREE_MAX_DEPTH; ++i)
    if (tree_nodes[i].live && tree_nodes[i].scope.descriptor == descriptor)
      tree_nodes[i].live = 0;
  tree_state(0, &after);
  tree_stable(&before, &after, descriptor, 1);
  tree_give();
  return 0;
}
static void tree_before_file_open(int directory) {
  const struct tree_producer_node* n = tree_nodes + tree_depth;
  struct ax_archive_directory_state root;
  tree_state(0, &root);
  if (!n->live || directory != n->scope.descriptor || tree_file >= 0)
    ax_archive_owner_uncertain(AX_E_IO);
  struct ax_archive_directory_snapshot scope;
  int status = ax_archive_directory_capture_locked(n->path, n->scope.first_cluster,
                                                   n->scope.parent_cluster, &scope);
  if (status || scope.phase != 4)
    ax_archive_owner_uncertain(status ? status : AX_E_IO);
  tree_state(n->scope.first_cluster, &tree_before_open);
}
static void tree_after_file_open(int descriptor) {
  struct ax_archive_directory_state after;
  tree_state(tree_nodes[tree_depth].scope.first_cluster, &after);
  if (descriptor < 2 || descriptor >= 8 || tree_before_open.handles[descriptor][0] ||
      after.handles[descriptor][0] != 1 || after.handles[descriptor][2] != 1)
    ax_archive_owner_uncertain(AX_E_IO);
  for (uint32_t i = 0; i < 8; ++i)
    if (i != (uint32_t)descriptor && !equal(tree_before_open.handles[i], after.handles[i], 44))
      ax_archive_owner_uncertain(AX_E_IO);
  tree_file = descriptor;
  tree_copy(tree_file_handle, after.handles[descriptor], 44);
}
static int tree_encode_binding(const struct ax_archive_binding_snapshot* captured,
                               uint32_t open_bytes, uint32_t* written) {
  const struct tree_producer_node* n = tree_nodes + tree_depth;
  if (!n->scope.first_cluster)
    return ax_archive_binding_encode(identity_wire, identity_wire_bytes, frame.data, open_bytes,
                                     captured, binding_wire, sizeof binding_wire, written);
  struct ax_archive_binding_tree_locator locator;
  int status = ax_archive_binding_tree_locator_decode(identity_wire, identity_wire_bytes, &locator);
  if (status)
    return status;
  struct ax_archive_directory_state before, after;
  tree_state(n->scope.first_cluster, &before);
  struct ax_archive_v2_slot previous = {0};
  status = read_slot_original(n->scope.descriptor, locator.slot.index, &previous);
  tree_state(n->scope.first_cluster, &after);
  tree_stable(&before, &after, n->scope.descriptor, 0);
  if (status)
    return status;
  if (previous.index != locator.slot.index || previous.token_low != locator.slot.token_low ||
      previous.token_high != locator.slot.token_high || !equal(previous.raw, locator.slot.raw, 32))
    return AX_ARCHIVE_V2_E_BINDING;
  return ax_archive_binding_encode_tree(identity_wire, identity_wire_bytes, frame.data, open_bytes,
                                        captured, &n->scope, &locator, binding_wire,
                                        sizeof binding_wire, written);
}
static int tree_open_node(uint32_t depth) {
  struct tree_producer_node* n = tree_nodes + depth;
  tree_take();
  struct ax_archive_directory_snapshot scope;
  int status = ax_archive_directory_capture_locked(n->path, n->scope.first_cluster,
                                                   n->scope.parent_cluster, &scope);
  if (status || scope.phase != 4)
    ax_archive_owner_uncertain(status ? status : AX_E_IO);
  struct ax_archive_directory_state before, after;
  tree_state(n->scope.first_cluster, &before);
  int descriptor = ax_uninstall_findfirst(&n->entry, "*.*");
  tree_state(n->scope.first_cluster, &after);
  if (descriptor < 2 || descriptor >= 8 || before.handles[descriptor][0] ||
      after.handles[descriptor][0] != 1 || after.handles[descriptor][2] != 0x11u ||
      tree_word(after.handles[descriptor] + 4) != n->scope.first_cluster)
    ax_archive_owner_uncertain(AX_E_IO);
  for (uint32_t i = 0; i < 8; ++i)
    if (i != (uint32_t)descriptor && !equal(before.handles[i], after.handles[i], 44))
      ax_archive_owner_uncertain(AX_E_IO);
  n->scope.descriptor = descriptor;
  tree_copy(n->initial_handle, after.handles[descriptor], 44);
  n->live = 1;
  uint32_t bytes = 0;
  const struct ax_archive_tree_scope* parent = depth ? &tree_nodes[depth - 1].scope : 0;
  status = ax_archive_tree_scope_encode(parent, depth ? n->identity : 0, n->identity_bytes, &scope,
                                        descriptor, n->initial_handle, frame.data,
                                        sizeof frame.data, &bytes);
  if (!status)
    status = ax_archive_tree_scope_decode(frame.data, bytes, parent, depth ? n->identity : 0,
                                          n->identity_bytes, &n->scope);
  if (status)
    ax_archive_owner_uncertain(status);
  tree_root();
  tree_give();
  ax_archive_tree_digest_begin(&n->before, &n->scope);
  ax_archive_tree_digest_begin(&n->after, &n->scope);
  return emit(15, tree_ordinal, bytes, 0, bytes, 1);
}
static int tree_scan(uint32_t depth, uint32_t after) {
  struct tree_producer_node* n = tree_nodes + depth;
  for (uint32_t i = 0; i < AX_ARCHIVE_TREE_MAX_SLOTS; ++i) {
    struct ax_archive_v2_slot slot;
    int status = tree_read_slot(n->scope.descriptor, i, &slot);
    if (status)
      return status;
    tree_put(frame.data, i);
    tree_put(frame.data + 4, slot.token_low);
    tree_put(frame.data + 8, slot.token_high);
    tree_copy(frame.data + 12, slot.raw, 32);
    status = ax_archive_tree_digest_add(after ? &n->after : &n->before, &n->scope, frame.data, 44);
    if (!status)
      status = emit(after ? 18 : 17, n->scope.id, 44, i, 44, 0);
    if (status || !slot.raw[0])
      return status;
  }
  return AX_E_RANGE;
}
static int tree_next(struct tree_producer_node* n) {
  tree_take();
  struct ax_archive_directory_state before, after;
  tree_state(0, &before);
  int status = ((int (*)(int, void*))AX_STOCK(FILE_FIND_NEXT))(n->scope.descriptor, &n->entry);
  tree_state(0, &after);
  tree_stable(&before, &after, n->scope.descriptor, 0);
  tree_give();
  return status;
}

static int tree_child_path(struct tree_producer_node* child,
                           const struct tree_producer_node* parent) {
  uint32_t at = 0;
  while (at < sizeof child->path && parent->path[at]) {
    child->path[at] = parent->path[at];
    ++at;
  }
  if (!at || at >= sizeof child->path - 1 || !identity.alias_bytes || (identity.alias_bytes & 1u))
    return AX_E_RANGE;
  if (child->path[at - 1] != '/')
    child->path[at++] = '/';
  for (uint32_t i = 0; i < identity.alias_bytes; i += 2) {
    uint32_t c = identity.alias_name[i] | (uint32_t)identity.alias_name[i + 1] << 8;
    if (at >= sizeof child->path - 1 || c < 33 || c > 126 || c == '/' || c == '\\' || c == ':')
      return AX_E_TYPE;
    child->path[at++] = (char)c;
  }
  child->path[at] = 0;
  return 0;
}
#include "archive_tree_empty_producer.h"

static int tree_walk(uint32_t depth) {
  tree_depth = depth;
  struct tree_producer_node* n = tree_nodes + depth;
  if (depth && tree_empty_classify(n))
    return tree_empty_emit(n, depth);
  int status = tree_open_node(depth);
  if (!status)
    status = tree_scan(depth, 0);
  while (!status) {
    if (tree_ordinal >= AX_ARCHIVE_V2_MAX_FILES)
      return AX_E_RANGE;
    status = capture_identity(n->scope.descriptor, &n->entry, tree_ordinal);
    if (status)
      break;
    if (n->members && identity.sfn_slot <= n->last_slot)
      return AX_E_TYPE;
    ++n->members;
    n->last_slot = identity.sfn_slot;
    if (identity.attributes & 0x10u) {
      if (depth == AX_ARCHIVE_TREE_MAX_DEPTH)
        return AX_E_RANGE;
      struct tree_producer_node* child = tree_nodes + depth + 1;
      clear(child, sizeof *child);
      child->scope.first_cluster = (uint32_t)slots[0].raw[26] | (uint32_t)slots[0].raw[27] << 8 |
                                   (uint32_t)slots[0].raw[20] << 16 |
                                   (uint32_t)slots[0].raw[21] << 24;
      child->scope.parent_cluster = n->scope.first_cluster;
      child->identity_bytes = identity_wire_bytes;
      tree_copy(child->identity, identity_wire, identity_wire_bytes);
      status = tree_child_path(child, n);
      uint32_t directory_ordinal = tree_ordinal++;
      if (!status)
        status = tree_walk(depth + 1);
      tree_depth = depth;
      if (!status)
        status = capture_identity_data(n->scope.descriptor, &n->entry, directory_ordinal);
      if (!status && (identity_wire_bytes != child->identity_bytes ||
                      !equal(identity_wire, child->identity, identity_wire_bytes)))
        status = AX_E_IO;
    } else {
      status = capture_content(n->scope.descriptor, &tree_excluded);
      if (!status)
        ++tree_ordinal;
    }
    if (status)
      break;
    clear(&n->entry, sizeof n->entry);
    int next = tree_next(n);
    if ((uint32_t)next == AX_ARCHIVE_V2_DIRECTORY_END)
      break;
    if (next)
      status = next;
  }
  if (!status)
    status = tree_scan(depth, 1);
  if (!status)
    status = tree_close(n->scope.descriptor);
  uint32_t bytes = 0;
  if (!status)
    status = ax_archive_tree_end_encode(&n->scope, n->members, n->last_slot, &n->before, &n->after,
                                        frame.data, sizeof frame.data, &bytes);
  return status ? status : emit(depth ? 16 : 2, n->scope.id, bytes, 0, bytes, 0);
}
static int export_tree_files(void) {
  clear(tree_nodes, sizeof tree_nodes);
  tree_depth = tree_ordinal = tree_excluded = 0;
  tree_file = -1;
  tree_take();
  tree_root();
  struct ax_archive_directory_state initial;
  tree_state(0, &initial);
  tree_give();
  for (uint32_t i = 0; i < 400; ++i)
    // NOLINTNEXTLINE(clang-analyzer-core.FixedAddressDereference)
    frame.data[i] = ((const uint8_t*)AX_STOCK(FUNCTION_DEFAULTS))[i];
  int status = emit(6, 0, 400, 0, 400, 2);
  if (!status) {
    tree_copy(frame.data, transport->startup, 96);
    status = emit(7, 0, 96, 0, 96, 1);
  }
  tree_copy(tree_nodes[0].path, "A:/", 4);
  if (!status)
    status = tree_walk(0);
  if (status)
    ax_archive_owner_uncertain(status);
  tree_take();
  tree_root();
  struct ax_archive_directory_state final;
  tree_state(0, &final);
  if (tree_file >= 0 || tree_excluded != 1 || !tree_ordinal)
    ax_archive_owner_uncertain(AX_E_IO);
  for (uint32_t i = 2; i < 8; ++i)
    if (initial.handles[i][0] ? !tree_cursor_same(initial.handles[i], final.handles[i])
                              : final.handles[i][0] != 0)
      ax_archive_owner_uncertain(AX_E_IO);
  for (uint32_t i = 0; i <= AX_ARCHIVE_TREE_MAX_DEPTH; ++i)
    if (tree_nodes[i].live)
      ax_archive_owner_uncertain(AX_E_IO);
  tree_give();
  return 0;
}
