#ifndef ASPEX_RUNTIME_SHELL_H
#define ASPEX_RUNTIME_SHELL_H
#include "aspex.h"
#include "ax_migration_status.h"

#define AX_MAINTENANCE_APP_ID 0x4158554eu
#define AX_DIAGNOSTIC_APP_ID 0x41584447u
/* Positive internal handoff; never a public application service status. */
#define AX_SHELL_RESTART 2
struct ax_text_service;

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
  /* Stage an archive-only startup tool through Bootstrap. No tool code runs
   * in this session. On success Shell closes and returns to the original OS
   * so its normal OFF path can save state before the next startup. */
  ax_status (*arm_diagnostic)(void*, const char* absolute_path);
  /* Optional bounded, unverified name/icon preview. Selection never calls
   * the public full validator; missing/failed previews use a generic icon. */
  ax_status (*preview)(void*, const char* absolute_path, struct ax_package_info*);
  /* Optional internal presentation bridge; check size before each tail field.
   * The owner keeps table/context alive for this invocation and obtains G0
   * through the trusted broker. Missing text keeps the ASCII English fallback. */
  const struct ax_text_service* text;
  void* text_context;
  /* A verified original raw ID, not a Language-command/UI-order index. */
  ax_status (*stock_language)(void* context, ax_u32* raw_id);
};

ax_status ax_shell_run(const struct ax_api*, const struct ax_shell_ops*);
#endif
