/* SPDX-License-Identifier: MIT */
#ifndef ASPEX_SDK_EXECUTABLE_MEMORY_SERVICE_H
#define ASPEX_SDK_EXECUTABLE_MEMORY_SERVICE_H
#include "aspex.h"

#define AX_EXECUTABLE_MEMORY_VERSION 1u
/* Publish a nonempty span wholly inside a live allocation belonging to this
 * invocation. Call only after validating, copying and relocating all code.
 * This synchronizes data/instruction caches; it does not change MMU mappings,
 * make memory immutable, validate instructions, or keep callbacks alive.
 * The foreground caller owns every active frame and callback until all module
 * use has stopped. It must not modify/free published code while it is in use.
 * Missing service means executable overlays are unavailable; never substitute
 * a no-op cache operation. There is no arbitrary-address publication API. */
struct ax_executable_memory_api {
  ax_u32 size, version;
  ax_status (*publish)(void* context, void* memory, ax_u32 bytes);
};
#ifdef __arm__
#if defined(__cplusplus)
static_assert(sizeof(struct ax_executable_memory_api) == 12, "executable memory v1");
#else
_Static_assert(sizeof(struct ax_executable_memory_api) == 12, "executable memory v1");
#endif
#endif
#endif
