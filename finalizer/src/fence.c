#include "ax_fence.h"

static int valid_ops(const struct ax_fence_ops* ops) {
  return ops && ops->size == sizeof(*ops) && ops->cwd && ops->surface && ops->display &&
         ops->keyboard && ops->reason && ops->key_wait && ops->paint;
}

int32_t ax_fence_prepare(struct ax_fence_state* state, const struct ax_fence_ops* ops,
                         int32_t fs_status, uint32_t incoming_sp, uint32_t incoming_lr) {
  if (!state || !valid_ops(ops))
    return AX_FENCE_E_ARGUMENT;
  /* Volatile byte stores keep this tiny firmware target independent of libc
   * and compiler-generated memset calls. No object is published mid-reset. */
  volatile unsigned char* bytes = (volatile unsigned char*)state;
  for (uint32_t i = 0; i < sizeof(*state); ++i)
    bytes[i] = 0;
  state->magic = AX_FENCE_MAGIC;
  state->fs_status = fs_status;
  state->cwd_status = AX_FENCE_E_UNAVAILABLE;
  state->surface_status = AX_FENCE_E_UNAVAILABLE;
  state->display_status = AX_FENCE_E_UNAVAILABLE;
  state->keyboard_status = AX_FENCE_E_UNAVAILABLE;
  state->reason_status = AX_FENCE_E_UNAVAILABLE;
  state->last_key = AX_FENCE_KEY_NONE;
  state->incoming_sp = incoming_sp;
  state->incoming_lr = incoming_lr;
  if (fs_status == AX_FENCE_OK) {
    state->flags |= AX_FENCE_FS_READY;
    state->cwd_status = ops->cwd(ops->context);
    if (state->cwd_status == AX_FENCE_OK)
      state->flags |= AX_FENCE_CWD_READY;
  }
  state->surface_status = ops->surface(ops->context);
  if (state->surface_status == AX_FENCE_OK) {
    state->flags |= AX_FENCE_SURFACE_READY;
    state->display_status = ops->display(ops->context);
    if (state->display_status == AX_FENCE_OK)
      state->flags |= AX_FENCE_DISPLAY_REQUESTED;
  }
  state->keyboard_status = ops->keyboard(ops->context, &state->keyboard_flags);
  state->keyboard_flags &= AX_FENCE_QUEUE_READY | AX_FENCE_TIMER_READY | AX_FENCE_SCANNER_REQUESTED;
  state->reason_status = ops->reason(ops->context, &state->reason);
  state->phase = AX_FENCE_READY;
  if (state->flags & AX_FENCE_SURFACE_READY)
    ops->paint(ops->context, state);
  return AX_FENCE_OK;
}

int32_t ax_fence_poll(struct ax_fence_state* state, const struct ax_fence_ops* ops) {
  if (!state || !valid_ops(ops))
    return AX_FENCE_E_ARGUMENT;
  if (state->magic != AX_FENCE_MAGIC || state->phase != AX_FENCE_READY)
    return AX_FENCE_E_STATE;
  if (!(state->keyboard_flags & AX_FENCE_QUEUE_READY))
    return AX_FENCE_E_UNAVAILABLE;
  uint32_t key = ops->key_wait(ops->context, AX_FENCE_WAIT);
  if (key != AX_FENCE_KEY_NONE) {
    state->last_key = key;
    if (state->key_count != UINT32_MAX)
      ++state->key_count;
    if (state->flags & AX_FENCE_SURFACE_READY)
      ops->paint(ops->context, state);
  }
  return AX_FENCE_OK;
}
