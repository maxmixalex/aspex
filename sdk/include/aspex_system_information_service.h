/* SPDX-License-Identifier: MIT */
#ifndef ASPEX_SDK_SYSTEM_INFORMATION_SERVICE_H
#define ASPEX_SDK_SYSTEM_INFORMATION_SERVICE_H
#include "aspex.h"

#define AX_UI_LANGUAGE_ENGLISH 1u
#define AX_UI_LANGUAGE_CHINESE 2u

/* AX_SERVICE_SYSTEM_INFORMATION, version 1. Read-only scoped observations.
 * status describes the FAT container and current host ownership. original_space
 * describes the original filesystem allocation space, not physical NAND/RAM.
 * Unknown/error fields retain the existing storage APIs' documented meaning.
 * No transfer, resize, installation, battery, CPU frequency or RTC API. */
struct ax_system_information_api {
  ax_u32 size;
  ax_status (*status)(void* context, struct ax_storage_status*);
  ax_status (*original_space)(void* context, struct ax_storage_space*);
  /* Optional v1 tail. The effective Shell UI language is copied when this
   * invocation starts and cannot be changed by applications. These values are
   * AX_UI_LANGUAGE_*, never original-OS raw language IDs. Unknown preferences
   * return UNAVAILABLE; every error leaves the output untouched. The original
   * text service's current_language still reports the original OS language. */
  ax_status (*ui_language)(void* context, ax_u32* language);
};
/* Older v1 tables end here. Storage-only consumers must accept this prefix. */
#define AX_SYSTEM_INFORMATION_STORAGE_BYTES                                                        \
  __builtin_offsetof(struct ax_system_information_api, ui_language)
#ifdef __arm__
#if defined(__cplusplus)
static_assert(AX_SYSTEM_INFORMATION_STORAGE_BYTES == 12 &&
                  sizeof(struct ax_system_information_api) == 16,
              "system information v1 prefix and UI tail");
#else
_Static_assert(AX_SYSTEM_INFORMATION_STORAGE_BYTES == 12 &&
                   sizeof(struct ax_system_information_api) == 16,
               "system information v1 prefix and UI tail");
#endif
#endif
#endif
