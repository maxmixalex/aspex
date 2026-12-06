#ifndef ASPEX_RUNTIME_SHELL_H
#define ASPEX_RUNTIME_SHELL_H
#include "aspex.h"

#define AX_MAINTENANCE_APP_ID 0x4158554eu
/* Positive internal handoff; never a public application service status. */
#define AX_SHELL_MAINTENANCE 1

/* The Shell is part of the resident Runtime, not an AXF application. The
 * caller keeps api/context and all Shell allocations alive for this call.
 * launch creates a separate application resource scope, executes one FAT
 * file synchronously, disposes that scope, and restores the Shell scope.
 * No directory/file handle is held while launch or USB transfer runs. */
struct ax_shell_ops {
  ax_u32 size;
  void* context;
  ax_status (*launch)(void*, const char* absolute_path, ax_i32* app_result);
  /* Optional idempotent preparation/migration. Failure keeps file/disk tools
   * available, but blocks AXF execution until a successful retry. */
  ax_status (*migrate)(void*);
  /* Loads an independent maintenance image; execution starts only after
   * the Shell scope and its FAT mount have been fully closed. */
  ax_status (*prepare_maintenance)(void*, const char* absolute_path);
};

ax_status ax_shell_run(const struct ax_api*, const struct ax_shell_ops*);
#endif
