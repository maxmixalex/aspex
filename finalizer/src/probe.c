#include "ax_fence.h"

static void clear(void* output, uint32_t bytes) {
  volatile uint8_t* data = output;
  while (bytes--)
    *data++ = 0;
}

void ax_fence_inventory(struct ax_fence_inventory* state, const struct ax_fence_inventory_ops* ops,
                        struct ax_fence_directory_entry* entry) {
  clear(state, sizeof(*state));
  state->close_status = AX_FENCE_E_UNAVAILABLE;
  state->handle = -1;
  clear(entry, sizeof(*entry));
  state->first_status = ops->first(entry, "*.*");
  if (state->first_status < 0) {
    /* An unsuccessful first() is not independently proved empty-directory EOF. */
    state->status = state->first_status;
  } else {
    state->handle = state->first_status;
    state->owns_handle = 1;
    uint32_t previous = 0;
    for (;;) {
      if (state->seen == AX_FENCE_MAX_ENTRIES || entry->next <= previous) {
        state->status = AX_FENCE_E_STATE;
        break;
      }
      previous = entry->next;
      ++state->seen;
      ops->record(state, entry);
      clear(entry, sizeof(*entry));
      state->next_status = ops->next(state->handle, entry);
      if ((uint32_t)state->next_status == AX_FENCE_DIRECTORY_END) {
        state->directory_end_observed = 1;
        break;
      }
      if (state->next_status) {
        state->status = state->next_status;
        break;
      }
    }
    state->close_status = ops->close(state->handle);
    if (!state->close_status)
      state->owns_handle = 0;
    else if (!state->status)
      state->status = state->close_status;
  }
  ops->record(state, 0);
}
