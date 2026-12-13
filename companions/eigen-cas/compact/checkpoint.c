/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "checkpoint.h"
#include "phase.h"
#include <string.h>
ax_status cas_checkpoint_destroy(const struct ax_api* api, struct cas_checkpoint* owner) {
  if (!api || !owner || !api->mem_free)
    return AX_E_ARGUMENT;
  char* data = owner->data;
  *owner = (struct cas_checkpoint){0};
  return !data || api->mem_free(api->context, data) == AX_OK ? AX_OK : AX_E_RESOURCE;
}
ax_status cas_checkpoint_resize(const struct ax_api* api, struct cas_checkpoint* owner, ax_u32 used,
                                ax_u32 capacity) {
  if (!api || !owner || !api->mem_alloc || !api->mem_free || capacity > CAS_MATH_CHECKPOINT_BYTES ||
      used >= CAS_MATH_CHECKPOINT_BYTES || (capacity && used >= capacity) || (!capacity && used) ||
      ((!owner->data) != (!owner->capacity)) || owner->capacity > CAS_MATH_CHECKPOINT_BYTES ||
      (used && (!owner->data || used >= owner->capacity || owner->data[used])))
    return AX_E_ARGUMENT;
  if (owner->capacity == capacity)
    return AX_OK;
  if (!capacity)
    return cas_checkpoint_destroy(api, owner);
  char* next = api->mem_alloc(api->context, capacity);
  if (!next)
    return capacity < owner->capacity ? AX_OK : AX_E_RESOURCE;
  if (used)
    /* Validated logical extent includes its terminator in both allocations. */
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    memcpy(next, owner->data, used + 1u);
  else
    next[0] = 0;
  if (cas_checkpoint_destroy(api, owner) != AX_OK) {
    /* Neither failed release is retried; both tokens remain Core-owned. */
    (void)api->mem_free(api->context, next);
    return AX_E_RESOURCE;
  }
  *owner = (struct cas_checkpoint){next, capacity};
  return AX_OK;
}
