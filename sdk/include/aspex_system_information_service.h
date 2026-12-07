/* SPDX-License-Identifier: MIT */
#ifndef ASPEX_SDK_SYSTEM_INFORMATION_SERVICE_H
#define ASPEX_SDK_SYSTEM_INFORMATION_SERVICE_H
#include "aspex.h"

/* AX_SERVICE_SYSTEM_INFORMATION, version 1. Read-only scoped observations.
 * status describes the FAT container and current host ownership. original_space
 * describes the original filesystem allocation space, not physical NAND/RAM.
 * Unknown/error fields retain the existing storage APIs' documented meaning.
 * No transfer, resize, installation, battery, CPU frequency or RTC API. */
struct ax_system_information_api {
  ax_u32 size;
  ax_status (*status)(void* context, struct ax_storage_status*);
  ax_status (*original_space)(void* context, struct ax_storage_space*);
};
#ifdef __arm__
#if defined(__cplusplus)
static_assert(sizeof(struct ax_system_information_api) == 12, "system information v1");
#else
_Static_assert(sizeof(struct ax_system_information_api) == 12, "system information v1");
#endif
#endif
#endif
