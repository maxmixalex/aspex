#include "ax_fence.h"

static int component(const uint8_t* alias, uint16_t* name) {
  uint32_t count = 0, part = 0, extension = 0;
  while (count < 13 && alias[count]) {
    uint8_t value = alias[count];
    if (value == '.') {
      if (extension || !part)
        return 0;
      extension = 1;
      part = 0;
    } else {
      if (value < 0x21 || value > 0x7e || ++part > (extension ? 3u : 8u))
        return 0;
      for (const char* invalid = "\"*/:<>?\\|+,;=[]"; *invalid; ++invalid)
        if (value == (uint8_t)*invalid)
          return 0;
    }
    name[count++] = value;
  }
  if (!part || count > 12)
    return 0;
  name[count] = 0;
  /* An exact flat SFN has no hidden bytes following the first terminator. */
  for (; count < 16; ++count)
    if (alias[count])
      return 0;
  return 1;
}

void ax_fence_check_file(struct ax_fence_file_probe* state, const struct ax_fence_file_ops* ops,
                         const struct ax_fence_directory_entry* entry) {
  if (state->status || state->owns_handle)
    return;
  if (state->attempted >= AX_FENCE_MAX_ENTRIES) {
    state->status = AX_FENCE_E_STATE;
    ops->record(state, entry);
    return;
  }
  ++state->attempted;
  state->open_status = state->close_status = AX_FENCE_E_UNAVAILABLE;
  state->handle = -1;
  state->status = AX_FENCE_E_STATE;
  uint16_t name[13];
  if (!(entry->attributes & ~0x27u) && component(entry->alias, name)) {
#ifdef ASPEX_FENCE_OPEN_EXISTING_UPDATE
    state->handle = state->open_status = ops->open(name, "r+");
    /* The original update-open can fail after allocating an internal handle.
     * No returned descriptor exists to close. Preserve an uncertain owner. */
    if (state->open_status < 0)
      state->owns_handle = 1;
#else
    state->handle = state->open_status = ops->open(name, "r");
#endif
    state->status = state->open_status;
    if (state->open_status >= 0) {
      state->owns_handle = 1;
      ++state->opened;
      ops->record(state, entry);
      state->status = ops->capture ? ops->capture(state->handle, entry) : 0;
      state->close_status = ops->close(state->handle);
      if (!state->status)
        state->status = state->close_status;
      if (!state->close_status) {
        state->owns_handle = 0;
        ++state->closed;
      }
    }
  }
  ops->record(state, entry);
}
