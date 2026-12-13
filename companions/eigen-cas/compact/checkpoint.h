/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef EIGEN_COMPACT_CHECKPOINT_H
#define EIGEN_COMPACT_CHECKPOINT_H
#include "aspex.h"
struct cas_checkpoint {
  char* data;
  ax_u32 capacity;
};
/* Called only between overlays. Preserve the exact used bytes and terminator.
 * Shrinking may keep the existing owner on allocation failure. A failed release
 * retires this owner to Core scope cleanup; no subsequent phase may run. */
ax_status cas_checkpoint_resize(const struct ax_api*, struct cas_checkpoint*, ax_u32 used,
                                ax_u32 capacity);
/* Consume once, including failed release. Core owns any retained allocation. */
ax_status cas_checkpoint_destroy(const struct ax_api*, struct cas_checkpoint*);
#endif
