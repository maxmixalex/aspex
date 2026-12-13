#include "ax_fence.h"

int32_t ax_fence_read_file(struct ax_fence_content* state, const struct ax_fence_content_ops* ops,
                           int32_t handle, uint32_t size, uint8_t buffer[AX_FENCE_CONTENT_BYTES]) {
  state->size = size;
  state->offset = state->requested = state->eof = 0;
  state->result = 0;
  state->status = AX_FENCE_E_STATE;
  if (handle < 0 || size > AX_FENCE_MAX_FILE_BYTES)
    return state->status;
  state->status = 0;
  for (;;) {
    uint32_t left = size - state->offset;
    state->requested = left ? (left < AX_FENCE_CONTENT_BYTES ? left : AX_FENCE_CONTENT_BYTES) : 1;
    state->result = ops->read(handle, buffer, state->requested);
    if (state->result < 0)
      state->status = state->result;
    else if (left ? (!state->result || (uint32_t)state->result > state->requested) : state->result)
      state->status = AX_FENCE_E_STATE;
    else if (!left)
      state->eof = 1;
    ops->record(state, buffer);
    if (state->status || state->eof)
      return state->status;
    state->offset += (uint32_t)state->result;
  }
}
