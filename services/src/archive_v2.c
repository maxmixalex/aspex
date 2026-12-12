#include "archive_v2.h"
#include "private.h"
#include "ax_archive_tree.h"

static int equal(const void* left, const void* right, uint32_t bytes) {
  const uint8_t *a = left, *b = right;
  for (uint32_t i = 0; i < bytes; ++i)
    if (a[i] != b[i])
      return 0;
  return 1;
}
static int folded(const uint8_t* first, uint32_t first_bytes, const void* second,
                  uint32_t second_bytes) {
  if (first_bytes != second_bytes)
    return 0;
  const uint8_t* other = second;
  for (uint32_t i = 0; i < first_bytes; i += 2) {
    uint32_t a = first[i] | ((uint32_t)first[i + 1] << 8);
    uint32_t b = other[i] | ((uint32_t)other[i + 1] << 8);
    if (a >= 'a' && a <= 'z')
      a -= 'a' - 'A';
    if (b >= 'a' && b <= 'z')
      b -= 'a' - 'A';
    if (a != b)
      return 0;
  }
  return 1;
}
static int active_candidate(const struct ax_archive_v2_identity* identity,
                            const struct ax_msc_archive_begin* begin) {
  return folded(identity->alias_name, identity->alias_bytes, begin->backing_name,
                begin->name_bytes) ||
         folded(identity->long_name, identity->long_bytes, begin->backing_name, begin->name_bytes);
}
static int accept(struct ax_archive_v2_writer* state, const struct ax_msc_archive_begin* begin,
                  const struct ax_uninstall_chunk* frame, uint32_t tree_depth,
                  const struct ax_archive_tree_scope* tree_scope,
                  const struct ax_archive_binding_tree_locator* tree_locator) {
  uint32_t expected_magic = begin->format == 4   ? 0x34434d41u
                            : begin->format == 3 ? 0x33434d41u
                                                 : 0x32434d41u;
  if (frame->magic != expected_magic || frame->sequence != state->frames || frame->status ||
      frame->name_bytes || frame->bytes > AX_MSC_ARCHIVE_PAYLOAD_BYTES || state->ended ||
      state->frames == 0xffffffffu)
    return 0;
  for (uint32_t i = 0; i < 260; ++i)
    if (frame->name[i])
      return 0;
  if (state->frames < 3) {
    if (frame->index || frame->offset)
      return 0;
    if (!state->frames)
      return frame->type == 6 && frame->size == 400 && frame->bytes == 400 &&
             frame->attributes == 2;
    if (state->frames == 1)
      return frame->type == 7 && frame->size == 96 && frame->bytes == 96 &&
             frame->attributes == 1 && equal(frame->data, &begin->context, 96);
    return frame->type == 12 && frame->size == AX_ARCHIVE_V2_SCOPE_BYTES &&
           frame->bytes == AX_ARCHIVE_V2_SCOPE_BYTES && frame->attributes == 1 &&
           !ax_archive_v2_scope_decode(frame->data, frame->bytes, &state->scope);
  }
  if (frame->index != state->files)
    return 0;
  if (state->file_phase == 5 && frame->type != 13)
    return 0;
  if (frame->type == 2) {
    if (state->file_phase || state->excluded != 1 || frame->size != AX_ARCHIVE_V2_END_BYTES ||
        frame->bytes != AX_ARCHIVE_V2_END_BYTES || frame->offset || frame->attributes ||
        (begin->format >= 3 &&
         (state->binding.stage || state->bound_files != state->files - state->excluded)) ||
        ax_archive_v2_end_decode(frame->data, frame->bytes, &state->scope, state->files,
                                 state->last_sfn_slot))
      return 0;
    state->ended = 1;
    return 1;
  }
  if (state->files >= AX_ARCHIVE_V2_MAX_FILES || frame->size > AX_ARCHIVE_V2_MAX_FILE_BYTES ||
      frame->attributes > 255 || (frame->attributes & 0x18u))
    return 0;
  if (frame->type == 9) {
    if (state->file_phase || frame->offset ||
        (begin->format >= 3
             ? ax_archive_binding_join_identity(frame->data, frame->bytes, &state->identity,
                                                &state->binding)
             : ax_archive_v2_identity_decode(frame->data, frame->bytes, &state->identity)) ||
        state->identity.ordinal != state->files || state->identity.size != frame->size ||
        state->identity.attributes != frame->attributes ||
        (begin->format != 4 && state->files && state->identity.sfn_slot <= state->last_sfn_slot))
      return 0;
    state->file_phase = 1;
    state->file_offset = 0;
    state->content_crc = 0xffffffffu;
    return 1;
  }
  if (!state->file_phase || frame->size != state->identity.size ||
      frame->attributes != state->identity.attributes)
    return 0;
  if (frame->type == 10) {
    struct ax_archive_v2_open observation;
    if (state->file_phase != 1 || frame->offset ||
        (!tree_depth && active_candidate(&state->identity, begin)) ||
        (begin->format >= 3 ? ax_archive_binding_join_open(frame->data, frame->bytes,
                                                           &state->identity, &state->binding)
                            : ax_archive_v2_open_decode(frame->data, frame->bytes, &state->identity,
                                                        &observation)))
      return 0;
    state->file_phase = begin->format >= 3 ? 5 : 2;
    return 1;
  }
  if (frame->type == 13) {
    struct ax_archive_binding_snapshot snapshot;
    if (begin->format < 3 || state->file_phase != 5 || frame->offset ||
        (tree_scope && tree_scope->first_cluster
             ? ax_archive_binding_decode_joined_tree(frame->data, frame->bytes, &state->identity,
                                                     &state->binding, tree_scope, tree_locator,
                                                     &snapshot)
             : ax_archive_binding_decode_joined(frame->data, frame->bytes, &state->identity,
                                                &state->binding, state->scope.descriptor,
                                                &snapshot)))
      return 0;
    state->binding = (struct ax_archive_binding_join){0};
    state->bound_files++;
    state->file_phase = 2;
    return 1;
  }
  if (frame->type == 8) {
    if (tree_depth || state->file_phase != 1 || state->excluded || frame->offset || frame->bytes ||
        state->identity.alias_bytes != begin->name_bytes ||
        !equal(state->identity.alias_name, begin->backing_name, begin->name_bytes) ||
        state->identity.size != begin->backing_bytes ||
        !(state->identity.chain_status == AX_ARCHIVE_V2_SFN_ONLY ||
          (state->identity.long_bytes == begin->name_bytes &&
           equal(state->identity.long_name, begin->backing_name, begin->name_bytes))))
      return 0;
    state->file_phase = 4;
    state->binding = (struct ax_archive_binding_join){0};
    return 1;
  }
  if (frame->type == 1) {
    if ((state->file_phase != 2 && state->file_phase != 3) || frame->offset != state->file_offset ||
        state->file_offset > frame->size || frame->bytes > frame->size - state->file_offset ||
        (!frame->bytes && (frame->size || state->file_phase == 3)))
      return 0;
    state->content_crc = axl_crc(state->content_crc, frame->data, frame->bytes);
    state->file_offset += frame->bytes;
    state->file_phase = 3;
    return 1;
  }
  if (frame->type != 11 || (state->file_phase != 3 && state->file_phase != 4) ||
      frame->offset != state->file_offset ||
      ax_archive_v2_seal_decode(frame->data, frame->bytes, &state->identity, state->file_offset,
                                ~state->content_crc, state->file_phase == 4))
    return 0;
  state->excluded += state->file_phase == 4;
  state->files++;
  state->last_sfn_slot = state->identity.sfn_slot;
  state->file_phase = 0;
  return 1;
}
int ax_archive_v2_accept(struct ax_archive_v2_writer* state,
                         const struct ax_msc_archive_begin* begin,
                         const struct ax_uninstall_chunk* frame) {
  if (!state || !begin || !frame || (begin->format != 2 && begin->format != 3) ||
      begin->revision != AX_TARGET_REVISION || !begin->name_bytes ||
      begin->name_bytes > sizeof(begin->backing_name) || (begin->name_bytes & 1u) ||
      !accept(state, begin, frame, 0, 0, 0))
    return 0;
  state->frames++;
  return 1;
}

/* Internal format4 file validator: the tree writer owns scope/EOF sequencing.
 * The historical public v2/v3 entry above still rejects every other format. */
int ax_archive_v2_accept_tree_file(struct ax_archive_v2_writer* state,
                                   const struct ax_msc_archive_begin* begin,
                                   const struct ax_uninstall_chunk* frame,
                                   const struct ax_archive_tree_scope* scope,
                                   const struct ax_archive_binding_tree_locator* locator) {
  if (!state || !begin || !frame || !scope || begin->format != 4 ||
      begin->revision != AX_TARGET_REVISION || scope->depth > 4 || state->frames < 3 ||
      !begin->name_bytes || begin->name_bytes > sizeof begin->backing_name ||
      (begin->name_bytes & 1u) ||
      (frame->type != 1 && frame->type != 8 && frame->type != 9 && frame->type != 10 &&
       frame->type != 11 && frame->type != 13) ||
      !accept(state, begin, frame, scope->depth, scope, locator))
    return 0;
  ++state->frames;
  return 1;
}
