#include "archive_tree.h"
#include "aspex.h"

static int same(const void* a, const void* b, uint32_t bytes) {
  const uint8_t *x = a, *y = b;
  for (uint32_t i = 0; i < bytes; ++i)
    if (x[i] != y[i])
      return 0;
  return 1;
}
static uint32_t word(const uint8_t* p) {
  return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}
static int member_ready(const struct ax_archive_tree_writer* s) {
  const struct ax_archive_tree_node* n = s->nodes + s->depth - 1u;
  return !n->is_empty && !s->pending_bytes && n->before.ended && !n->after_started;
}
static int begin_scope(struct ax_archive_tree_writer* s, const struct ax_uninstall_chunk* f) {
  if (s->depth > AX_ARCHIVE_TREE_MAX_DEPTH || (s->depth && s->nodes[s->depth - 1u].is_empty))
    return 0;
  if (s->depth > AX_ARCHIVE_TREE_MAX_DEPTH || f->index != s->files ||
      f->size != AX_ARCHIVE_TREE_SCOPE_BYTES || f->bytes != AX_ARCHIVE_TREE_SCOPE_BYTES ||
      f->offset || f->attributes != 1 || (s->depth && !s->pending_bytes))
    return 0;
  const struct ax_archive_tree_scope* parent = s->depth ? &s->nodes[s->depth - 1u].scope : 0;
  struct ax_archive_tree_scope scope;
  if (ax_archive_tree_scope_decode(f->data, f->bytes, parent, s->depth ? s->pending : 0,
                                   s->pending_bytes, &scope))
    return 0;
  for (uint32_t i = 0; i < s->depth; ++i)
    if (s->nodes[i].scope.descriptor == scope.descriptor ||
        (scope.first_cluster && s->nodes[i].scope.first_cluster == scope.first_cluster))
      return 0;
  struct ax_archive_tree_node* n = s->nodes + s->depth;
  *n = (struct ax_archive_tree_node){0};
  n->scope = scope;
  ax_archive_tree_digest_begin(&n->before, &n->scope);
  ax_archive_tree_digest_begin(&n->after, &n->scope);
  s->pending_bytes = 0;
  ++s->depth;
  return 1;
}

static int begin_empty(struct ax_archive_tree_writer* s, const struct ax_uninstall_chunk* f) {
  if (!s->depth || s->depth > AX_ARCHIVE_TREE_MAX_DEPTH || !s->pending_bytes ||
      s->nodes[s->depth - 1u].is_empty || f->index != s->files ||
      f->size != AX_ARCHIVE_TREE_EMPTY_BYTES || f->bytes != AX_ARCHIVE_TREE_EMPTY_BYTES ||
      f->offset || f->attributes != 1)
    return 0;
  struct ax_archive_tree_empty_scope scope;
  if (ax_archive_tree_empty_decode(f->data, f->bytes, &s->nodes[s->depth - 1u].scope, s->pending,
                                   s->pending_bytes, &scope))
    return 0;
  for (uint32_t i = 0; i < s->depth; ++i)
    if (s->nodes[i].is_empty || s->nodes[i].scope.first_cluster == scope.proof.first_cluster)
      return 0;
  struct ax_archive_tree_node* n = s->nodes + s->depth;
  *n = (struct ax_archive_tree_node){0};
  n->is_empty = 1;
  n->empty_scope = scope;
  for (uint32_t i = 0; i < sizeof s->empty_visited; ++i)
    s->empty_visited[i] = 0;
  ax_archive_tree_empty_chain_begin(&n->chain, &scope);
  ax_archive_tree_empty_digest_begin(&n->before, &scope);
  ax_archive_tree_empty_digest_begin(&n->after, &scope);
  s->pending_bytes = 0;
  ++s->depth;
  return 1;
}
static int add_raw(struct ax_archive_tree_node* n, const struct ax_uninstall_chunk* f,
                   uint32_t after) {
  struct ax_archive_tree_digest* d = after ? &n->after : &n->before;
  return n->is_empty ? ax_archive_tree_empty_digest_add(d, &n->empty_scope, f->data, f->bytes)
                     : ax_archive_tree_digest_add(d, &n->scope, f->data, f->bytes);
}
static int directory_identity(struct ax_archive_tree_writer* s,
                              const struct ax_uninstall_chunk* f) {
  if (!member_ready(s) || f->index != s->files || s->files >= AX_ARCHIVE_V2_MAX_FILES || f->size ||
      f->offset || f->attributes > 255 || !(f->attributes & 0x10u) || (f->attributes & 0xc8u) ||
      f->bytes > sizeof s->pending)
    return 0;
  struct ax_archive_v2_identity id;
  if (ax_archive_directory_identity_decode(f->data, f->bytes, &id) || id.ordinal != s->files ||
      id.attributes != f->attributes || id.size)
    return 0;
  struct ax_archive_tree_node* n = s->nodes + s->depth - 1u;
  if (n->members >= n->before.members || id.sfn_slot >= n->before.count - 1u ||
      (n->members && id.sfn_slot <= n->last_slot))
    return 0;
  for (uint32_t i = 0; i < f->bytes; ++i)
    s->pending[i] = f->data[i];
  s->pending_bytes = f->bytes;
  ++n->members;
  n->last_slot = id.sfn_slot;
  ++s->files;
  ++s->directories;
  return 1;
}
static int accept(struct ax_archive_tree_writer* s, const struct ax_msc_archive_begin* begin,
                  const struct ax_uninstall_chunk* f) {
  if (f->magic != 0x34434d41u || f->sequence != s->frames || f->status || f->name_bytes ||
      f->bytes > AX_MSC_ARCHIVE_PAYLOAD_BYTES || s->ended || s->frames == 0xffffffffu)
    return 0;
  for (uint32_t i = 0; i < 260; ++i)
    if (f->name[i])
      return 0;
  if (s->frames < 2) {
    if (f->index || f->offset)
      return 0;
    return !s->frames ? f->type == 6 && f->size == 400 && f->bytes == 400 && f->attributes == 2
                      : f->type == 7 && f->size == 96 && f->bytes == 96 && f->attributes == 1 &&
                            same(f->data, &begin->context, 96);
  }
  if (s->frames == 2)
    return !s->depth && !s->files && f->type == 15 && begin_scope(s, f);
  if (!s->depth || s->depth > AX_ARCHIVE_TREE_MAX_DEPTH + 1u ||
      (s->pending_bytes && f->type != 15 && f->type != 19))
    return 0;
  struct ax_archive_tree_node* n = s->nodes + s->depth - 1u;
  if (f->type == 14 || f->type == 15 || f->type == 16 || f->type == 17 || f->type == 18 ||
      f->type == 19 || f->type == 20 || f->type == 21 || f->type == 2) {
    if (s->file.file_phase || s->file.binding.stage)
      return 0;
    if (f->type == 14)
      return directory_identity(s, f);
    if (f->type == 15)
      return begin_scope(s, f);
    if (f->type == 19)
      return begin_empty(s, f);
    if (f->type == 21) {
      return n->is_empty && !n->before.count && !s->pending_bytes &&
             f->index == n->empty_scope.id && f->size == 8 && f->bytes == 8 && !f->attributes &&
             !ax_archive_tree_empty_chain_add(&n->chain, &n->empty_scope, f->data, f->bytes,
                                              f->offset, s->empty_visited);
    }
    if (f->type == 17 || f->type == 18) {
      if (n->is_empty && !n->chain.complete)
        return 0;
      uint32_t id = n->is_empty ? n->empty_scope.id : n->scope.id;
      if (s->pending_bytes || f->index != id || f->size != AX_ARCHIVE_TREE_RAW_BYTES ||
          f->bytes != AX_ARCHIVE_TREE_RAW_BYTES || f->attributes || f->offset != word(f->data))
        return 0;
      if (f->type == 17)
        return !n->after_started && !add_raw(n, f, 0);
      if (!n->before.ended || n->members != n->before.members || add_raw(n, f, 1))
        return 0;
      n->after_started = 1;
      return 1;
    }
    if (n->is_empty) {
      if (f->type != 20 || s->depth <= 1 || s->pending_bytes || f->index != n->empty_scope.id ||
          f->size != AX_ARCHIVE_TREE_END_BYTES || f->bytes != AX_ARCHIVE_TREE_END_BYTES ||
          f->offset || f->attributes || n->members || !n->chain.complete ||
          ax_archive_tree_empty_end_decode(f->data, f->bytes, &n->empty_scope, &n->before,
                                           &n->after))
        return 0;
      --s->depth;
      return 1;
    }
    if ((f->type != 2 && f->type != 16) || s->pending_bytes || f->index != n->scope.id ||
        f->size != AX_ARCHIVE_TREE_END_BYTES || f->bytes != AX_ARCHIVE_TREE_END_BYTES ||
        f->offset || f->attributes || ((f->type == 2) != (s->depth == 1)) ||
        ax_archive_tree_end_decode(f->data, f->bytes, &n->scope, n->members, n->last_slot,
                                   &n->before, &n->after))
      return 0;
    if (f->type == 2 &&
        (s->excluded != 1 || s->file.bound_files != s->files - s->directories - s->excluded))
      return 0;
    --s->depth;
    s->ended = f->type == 2;
    return 1;
  }
  if (!member_ready(s))
    return 0;
  s->file.frames = s->frames;
  s->file.files = s->files;
  s->file.excluded = s->excluded;
  s->file.last_sfn_slot = n->last_slot;
  s->file.scope.descriptor = n->scope.descriptor;
  if (f->type == 9) {
    if (n->members >= n->before.members || s->file.file_phase)
      return 0;
    s->file_locator = (struct ax_archive_binding_tree_locator){0};
    if (n->scope.first_cluster &&
        ax_archive_binding_tree_locator_decode(f->data, f->bytes, &s->file_locator))
      return 0;
  }
  if (!ax_archive_v2_accept_tree_file(&s->file, begin, f, &n->scope, &s->file_locator))
    return 0;
  if (f->type == 9) {
    if (s->file.identity.sfn_slot >= n->before.count - 1u ||
        (n->members && s->file.identity.sfn_slot <= n->last_slot))
      return 0;
    ++n->members;
    n->last_slot = s->file.identity.sfn_slot;
  }
  s->files = s->file.files;
  s->excluded = s->file.excluded;
  return 1;
}
int ax_archive_tree_accept(struct ax_archive_tree_writer* s,
                           const struct ax_msc_archive_begin* begin,
                           const struct ax_uninstall_chunk* frame) {
  if (!s || !begin || !frame || begin->format != 4 || begin->revision != AX_TARGET_REVISION ||
      !begin->name_bytes || begin->name_bytes > sizeof begin->backing_name ||
      (begin->name_bytes & 1u) || !accept(s, begin, frame))
    return 0;
  ++s->frames;
  return 1;
}
