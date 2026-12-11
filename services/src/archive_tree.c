#include "archive_tree.h"
#include "private.h"

static int same(const void* a, const void* b, uint32_t bytes) {
  const uint8_t *x = a, *y = b;
  for (uint32_t i = 0; i < bytes; ++i)
    if (x[i] != y[i])
      return 0;
  return 1;
}
static int metadata(const struct ax_uninstall_chunk* f, uint32_t index, uint32_t bytes,
                    uint32_t offset, uint32_t attr) {
  return f->index == index && f->size == bytes && f->bytes == bytes && f->offset == offset &&
         f->attributes == attr;
}
static int accept(struct ax_archive_tree_writer* s, const struct ax_msc_archive_begin* b,
                  const struct ax_uninstall_chunk* f) {
  struct ax_archive_v2_writer* v = &s->file;
  if (v->frames < 2) {
    if (!v->frames)
      return f->type == 6 && metadata(f, 0, 400, 0, 2);
    return f->type == 7 && metadata(f, 0, 96, 0, 1) && same(f->data, &b->context, 96);
  }
  if (s->pending_bytes && f->type != 14)
    return 0;
  if (f->type == 14) {
    if (v->file_phase || s->root_closed || s->depth > AX_ARCHIVE_TREE_MAX_DEPTH ||
        (s->root_seen && (!s->depth || !s->pending_bytes)))
      return 0;
    struct ax_archive_tree_writer_scope* current = &s->scopes[s->depth];
    *current = (struct ax_archive_tree_writer_scope){0};
    struct ax_archive_tree_scope* parent = s->depth ? &s->scopes[s->depth - 1].scope : 0;
    if (ax_archive_tree_scope_decode(f->data, f->bytes, parent, s->pending_bytes ? s->pending : 0,
                                     s->pending_bytes, &current->scope) ||
        !metadata(f, current->scope.id, AX_ARCHIVE_TREE_SCOPE_BYTES, 0, 1))
      return 0;
    for (uint32_t i = 0; i < s->depth; ++i)
      if (s->scopes[i].scope.descriptor == current->scope.descriptor ||
          s->scopes[i].scope.first_cluster == current->scope.first_cluster)
        return 0;
    ax_archive_tree_digest_begin(&current->before, &current->scope);
    ax_archive_tree_digest_begin(&current->after, &current->scope);
    s->pending_bytes = 0;
    s->root_seen = 1;
    s->depth++;
    return 1;
  }
  if (f->type == 2) {
    if (s->depth || !s->root_closed || v->file_phase || v->excluded != 1 ||
        v->bound_files + v->excluded + s->directories != v->files ||
        !metadata(f, v->files, 0, 0, 0))
      return 0;
    v->ended = 1;
    return 1;
  }
  if (!s->depth || s->root_closed)
    return 0;
  struct ax_archive_tree_writer_scope* current = &s->scopes[s->depth - 1];
  if (f->type == 15 || f->type == 16) {
    if (v->file_phase || !metadata(f, current->scope.id, AX_ARCHIVE_TREE_RAW_BYTES,
                                   f->type == 15 ? current->before.count : current->after.count, 0))
      return 0;
    if (f->type == 15) {
      if (current->after_started)
        return 0;
      return !ax_archive_tree_digest_add(&current->before, &current->scope, f->data, f->bytes);
    }
    if (!current->before.ended || current->members != current->before.members)
      return 0;
    current->after_started = 1;
    return !ax_archive_tree_digest_add(&current->after, &current->scope, f->data, f->bytes);
  }
  if (f->type == 17) {
    if (v->file_phase || !metadata(f, current->scope.id, AX_ARCHIVE_TREE_END_BYTES, 0, 0) ||
        ax_archive_tree_end_decode(f->data, f->bytes, &current->scope, current->members,
                                   current->last_slot, &current->before, &current->after))
      return 0;
    s->depth--;
    s->root_closed = !s->depth;
    return 1;
  }
  if (!current->before.ended || current->after_started ||
      (f->type == 9 && (current->members >= current->before.members || v->file_phase)))
    return 0;
  if (f->type == 9 && (f->attributes & 0x10u)) {
    struct ax_archive_v2_identity identity;
    if (f->offset || f->size || f->index != v->files || v->files >= AX_ARCHIVE_V2_MAX_FILES ||
        f->bytes > sizeof s->pending ||
        ax_archive_directory_identity_decode(f->data, f->bytes, &identity) ||
        identity.ordinal != v->files || identity.attributes != f->attributes ||
        (current->members && identity.sfn_slot <= current->last_slot) ||
        identity.sfn_slot >= current->before.count - 1u)
      return 0;
    for (uint32_t i = 0; i < f->bytes; ++i)
      s->pending[i] = f->data[i];
    s->pending_bytes = f->bytes;
    current->members++;
    current->last_slot = identity.sfn_slot;
    s->directories++;
    v->files++;
    return 1;
  }
  if (f->type == 9) {
    struct ax_archive_v2_identity identity;
    if (ax_archive_v2_identity_decode(f->data, f->bytes, &identity) ||
        (current->members && identity.sfn_slot <= current->last_slot) ||
        identity.sfn_slot >= current->before.count - 1u)
      return 0;
    v->last_sfn_slot = current->members ? current->last_slot : 0;
    /* The old global v2 ordering check cannot represent a new child scope.
     * Its member ordering is independently enforced just above. */
    v->tree_nested = s->depth > 1;
  }
  if (f->type == 13 && s->depth > 1) {
    struct ax_archive_binding_snapshot snapshot;
    if (v->file_phase != 5 || f->index != v->files || f->offset || f->size != v->identity.size ||
        f->attributes != v->identity.attributes ||
        ax_archive_tree_binding_decode_joined(f->data, f->bytes, &v->identity, &v->binding,
                                              &current->scope, &snapshot))
      return 0;
    v->binding = (struct ax_archive_binding_join){0};
    v->bound_files++;
    v->file_phase = 2;
    return 1;
  }
  v->scope.descriptor = current->scope.descriptor;
  uint32_t prior = v->frames;
  if (!ax_archive_v2_accept_tree_file(v, b, f))
    return 0;
  v->frames = prior;
  if (f->type == 9) {
    current->members++;
    current->last_slot = v->identity.sfn_slot;
  }
  return 1;
}
int ax_archive_tree_accept(struct ax_archive_tree_writer* s, const struct ax_msc_archive_begin* b,
                           const struct ax_uninstall_chunk* f) {
  if (!s || !b || !f || b->format != 4 || b->revision != AX_TARGET_REVISION || !b->name_bytes ||
      b->name_bytes > sizeof b->backing_name || (b->name_bytes & 1u) || f->magic != 0x34434d41u ||
      f->status || f->name_bytes || f->sequence != s->file.frames ||
      f->bytes > AX_MSC_ARCHIVE_PAYLOAD_BYTES || s->file.ended || s->file.frames == 0xffffffffu)
    return 0;
  for (uint32_t i = 0; i < 260; ++i)
    if (f->name[i])
      return 0;
  if (!accept(s, b, f))
    return 0;
  s->file.frames++;
  return 1;
}
