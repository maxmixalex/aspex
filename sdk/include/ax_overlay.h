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
};
/* Synchronous AXRT-v1 resource loader. Identity is pinned by the application,
 * not copied from an untrusted file. No guest code runs during validation.
 * The caller owns every active module frame/callback and must end all use
 * before unload. The optional executable-memory service is mandatory. */
ax_status ax_overlay_load(const struct ax_api*, const char* absolute_path,
                          const struct ax_overlay_identity*, struct ax_overlay*);
ax_status ax_overlay_unload(const struct ax_api*, struct ax_overlay*);
#ifdef __cplusplus
}
#endif
#endif
