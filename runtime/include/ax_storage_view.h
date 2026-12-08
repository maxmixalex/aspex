#ifndef ASPEX_INTERNAL_STORAGE_VIEW_H
#define ASPEX_INTERNAL_STORAGE_VIEW_H
#include "aspex.h"

/* Private Core/Shell presentation boundary. The caller owns this table and
 * context for one synchronous storage session. The Core never stores it in a
 * scope, USB callback or task. Every draw returns before USB stop/cleanup and
 * before the Shell module can be unloaded. It is not a public SDK service. */
#define AX_STORAGE_VIEW_USB 0u
#define AX_STORAGE_VIEW_CONFIRM 1u
#define AX_STORAGE_VIEW_FINISH 2u
#define AX_STORAGE_VIEW_CREATE 3u
#define AX_STORAGE_VIEW_FULL 1u
#define AX_STORAGE_VIEW_CONNECTED 2u
#define AX_STORAGE_VIEW_DISCONNECTED 4u
#define AX_STORAGE_VIEW_DIRTY 8u
#define AX_STORAGE_VIEW_ERROR 16u
#define AX_STORAGE_VIEW_READ 32u
#define AX_STORAGE_VIEW_WRITTEN 64u
struct ax_storage_view {
  ax_u32 size, phase, flags, read_kib, written_kib;
};
struct ax_storage_presenter {
  ax_u32 size;
  void* context;
  void (*draw)(void*, const struct ax_storage_view*);
};
#endif
