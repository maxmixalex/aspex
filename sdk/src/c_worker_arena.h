/* SPDX-License-Identifier: MIT. Caller serializes access with one native lock. */
#ifndef AX_C_WORKER_ARENA_H
#define AX_C_WORKER_ARENA_H
#include "aspex.h"
#include <stddef.h>
struct ax_c_arena {
  ax_u8* base;
  ax_u32 bytes, blocks, requested, charged, peak, failures, last_failed;
};
ax_status ax_c_arena_init(struct ax_c_arena*, void*, ax_u32);
void* ax_c_arena_allocate(struct ax_c_arena*, ax_u32);
ax_status ax_c_arena_release(struct ax_c_arena*, void*);
void* ax_c_arena_resize(struct ax_c_arena*, void*, ax_u32);
int ax_c_arena_contains(const struct ax_c_arena*, const void*);
#endif
