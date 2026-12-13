/* SPDX-License-Identifier: MIT */
#ifndef ASPEX_SDK_OVERLAY_H
#define ASPEX_SDK_OVERLAY_H
#include "aspex.h"
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
struct ax_overlay_identity {
  ax_u32 version, file_bytes, crc32;
};
struct ax_overlay {
  void* allocation;
  unsigned char* base;
  uintptr_t entry;
  ax_u32 allocation_bytes, image_bytes, bss_bytes;
  ax_u32 active; /* Private synchronous invocation guard. Initialize to zero. */
};
/* Synchronous AXRT-v1 resource loader. Identity is pinned by the application,
 * not copied from an untrusted file. No guest code runs during validation.
 * The caller owns every active module frame/callback and must end all use
 * before unload. The optional executable-memory service is mandatory. */
ax_status ax_overlay_load(const struct ax_api*, const char* absolute_path,
                          const struct ax_overlay_identity*, struct ax_overlay*);
/* Same loader and status codes. Optional, nonaliasing caller-owned output is
 * true only when image allocation returned NULL, the opened file then closed
 * successfully, and no image owner remains. No entry was called or published.
 * All other failures leave this false; the caller decides whether to retry. */
ax_status ax_overlay_load_detailed(const struct ax_api*, const char* absolute_path,
                                   const struct ax_overlay_identity*, struct ax_overlay*,
                                   ax_u32* allocation_failed);
ax_status ax_overlay_unload(const struct ax_api*, struct ax_overlay*);
/* The caller adapter belongs to the supervisor and casts entry to its exact
 * application-defined phase ABI. It must return normally after every phase
 * frame/callback/worker has retired. Unload and reentry of this same owner
 * return BUSY during the call. This is a regular-thread lifetime guard, not
 * synchronization, a sandbox, or protection from retained raw entry pointers. */
typedef ax_status (*ax_overlay_caller)(void* context, uintptr_t entry);
ax_status ax_overlay_invoke(struct ax_overlay*, ax_overlay_caller, void* context);
#ifdef __cplusplus
}
#endif
#endif
