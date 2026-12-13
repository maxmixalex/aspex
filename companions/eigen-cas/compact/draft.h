/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef EIGEN_COMPACT_DRAFT_H
#define EIGEN_COMPACT_DRAFT_H
#include "phase.h"
/* Stage and independently read back the inactive draft before publishing the
 * matching session generation. No AST/pointers/undo arena is written. */
int cas_draft_stage(const struct cas_view*, uint32_t generation);
/* Only the exact committed session generation is eligible. Returns 1 for a
 * complete validated draft, 0 for absence, -1 for invalid/I/O. On failure the
 * caller must reinitialize editor/result fields; definitions are untouched. */
int cas_draft_load(struct cas_view*, uint32_t generation);
#endif
