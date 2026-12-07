/* SPDX-License-Identifier: MIT */
#ifndef ASPEX_SDK_TRANSIENT_SERVICE_H
#define ASPEX_SDK_TRANSIENT_SERVICE_H
#include "aspex.h"

/* AX_SERVICE_TRANSIENT_FILES, version 1. Synchronous invocation-owned files
 * on the shared FAT volume, never original-OS names or application callbacks.
 * open creates an exclusive empty file in /System/Temp and returns an ordinary
 * file token for read/write/seek/size. file_close closes and deletes it. A
 * failed close leaves a closed-pending token for explicit close retry; other
 * file operations reject that token. Volume transfer/resize is blocked while
 * any such token is owned. At scope end cleanup is attempted once per record.
 * A permanent I/O/deletion failure returns an error and can leave a named
 * orphan on damaged media; it is never silently deleted after host exposure.
 * A successful close discards transient content; no persistence is promised. */
struct ax_transient_api {
  ax_u32 size;
  ax_i32 (*open)(void* context);
};
#ifdef __arm__
#if defined(__cplusplus)
static_assert(sizeof(struct ax_transient_api) == 8, "transient service v1");
#else
_Static_assert(sizeof(struct ax_transient_api) == 8, "transient service v1");
#endif
#endif
#endif
