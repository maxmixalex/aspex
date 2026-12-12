#ifndef ASPEX_RUNTIME_SHELL_H
#define ASPEX_RUNTIME_SHELL_H
#include "aspex.h"
#include "ax_migration_status.h"
#include "ax_storage_view.h"

#define AX_MAINTENANCE_APP_ID 0x4158554eu
#define AX_DIAGNOSTIC_APP_ID 0x41584447u
/* Positive internal handoff; never a public application service status. */
#define AX_SHELL_RESTART 2
#define AX_SHELL_LAUNCH 3
struct ax_text_service;
struct ax_service_scope;
struct axl_io;
struct ax_native_legacy_backend;
struct ax_migration_host;
typedef ax_status (*ax_shell_migration_entry)(struct ax_service_scope*, const struct axl_io*,
                                              const struct ax_native_legacy_backend*);

#define AX_SHELL_USAGE_ACTIVE 1u
#define AX_SHELL_USAGE_BACKUPS 2u
#define AX_SHELL_USAGE_OTHER 4u
#define AX_SHELL_USAGE_RESERVE 8u
/* Original allocator occupancy, not bytes used inside FAT. When all three
 * occupied categories are known, active + backups + other equals outer used.
 * Reserve is a protected portion of outer free, and is never added to used.
 * Unknown categories have no implied value; callers inspect the known mask. */
struct ax_shell_storage_usage {
  ax_u32 size, known;
  ax_u32 active_bytes, backup_bytes, other_bytes, reserve_bytes;
};
#define AX_SHELL_PLAN_ALLOCATED 1u
#define AX_SHELL_PLAN_ADDITIONAL 2u
#define AX_SHELL_PLAN_FREE_AFTER 4u
#define AX_SHELL_PLAN_RESERVE 8u
struct ax_shell_storage_plan {
  ax_u32 size, known, requested_sectors;
  ax_u32 allocated_bytes, additional_bytes, original_free_after, reserve_bytes;
};
#define AX_SHELL_TELEMETRY_BATTERY 1u
#define AX_SHELL_TELEMETRY_CPU 2u /* Legacy load field; current Shell does not display it. */
#define AX_SHELL_TELEMETRY_CLOCK 4u
#define AX_SHELL_TELEMETRY_BATTERY_MV 8u
#define AX_SHELL_TELEMETRY_CPU_HZ 16u /* Configured nominal frequency, not utilization. */
struct ax_shell_telemetry {
  ax_u32 size, known;
  ax_u32 battery_percent, cpu_percent, clock_seconds;
  ax_u32 battery_millivolts, cpu_hz;
};

/* The Shell is an internal Runtime component, not a public AXF application.
 * It may be supplied by a separately loaded UI module. The caller keeps the
 * code, api/context and all Shell allocations alive for this call only.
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
  /* Optional resident dispatch boundary. The callback must synchronously copy
   * both strings/blob into caller-owned storage before returning AX_OK. Shell
   * then releases every allocation and returns AX_SHELL_LAUNCH; no Shell frame
   * or callback remains live while the application executes. Failure retains
   * the current file-manager session. The snapshot contains no pointers. */
  ax_status (*defer_launch)(void*, const char* absolute_path, const void* snapshot, ax_u32 bytes);
  /* Immutable snapshot from a successful defer_launch, borrowed until return.
   * A resume skips startup migration and restores path, focus, marks, clipboard
   * and preferences. Empty resume starts a new session. */
  const void* resume;
  ax_u32 resume_bytes;
  ax_status launch_status;
  ax_i32 launch_result;
  /* Optional read-only presentation providers. Requested only by an explicit
   * storage page or selected telemetry header. No provider implies unknown. */
  ax_status (*storage_usage)(void*, struct ax_shell_storage_usage*);
  ax_status (*telemetry)(void*, struct ax_shell_telemetry*);
  /* Read-only preflight of the actual original-volume allocation topology.
   * AX_OK publishes known fields and echoes requested_sectors; unavailable
   * means no estimate. Other errors stop the create/grow confirmation. */
  ax_status (*storage_plan)(void*, ax_u32 requested_sectors, int grow,
                            struct ax_shell_storage_plan*);
  /* Optional internal bridge: copy the effective Shell language (1 English,
   * 2 Simplified Chinese) into the Runtime session. No Shell pointer escapes.
   * Applications only receive a frozen read-only snapshot on their next run. */
  ax_status (*set_ui_language)(void*, ax_u32 language);
  /* Synchronous optional presentation bridge. Zero sectors starts USB; a
   * nonzero value creates a volume through the normal admission checks.
   * The renderer stays in the Shell module and never survives this call. */
  ax_status (*storage_session)(void*, ax_u32 sectors, const struct ax_storage_presenter*);
  /* Private paired-module tail. The immutable host table is borrowed only
   * during the loaded Shell call. Core admits only an entry inside that live
   * image, serializes the synchronous migration, and retains all scopes/FAT
   * and original-OS ownership. No phase pointer survives Shell retirement. */
  const struct ax_migration_host* migration_host;
  ax_status (*migrate_phase)(void*, ax_shell_migration_entry);
};

ax_status ax_shell_run(const struct ax_api*, const struct ax_shell_ops*);
#endif
