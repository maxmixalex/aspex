#ifndef ASPEX_DIAGNOSTIC_CONTEXT_H
#define ASPEX_DIAGNOSTIC_CONTEXT_H
#include "aspex.h"

struct ax_boot_cold_context;
struct ax_msc_archive_begin;
struct ax_uninstall_chunk;
struct ax_service_scope;

/* Private synchronous Runtime/helper contract, deliberately outside the SDK.
 * The helper borrows every pointer for this invocation only. It receives no
 * arbitrary FAT write path, original-file mutation callback or apply grant. */
#define AX_DIAGNOSTIC_CONTEXT_MAGIC 0x31474441u /* ADG1 */
struct ax_diagnostic_context {
  ax_u32 magic, bytes, format, reserved;
  const struct ax_boot_cold_context* startup;
  void* context;
  ax_status (*begin)(void*, const struct ax_msc_archive_begin**);
  ax_status (*emit)(void*, const struct ax_uninstall_chunk*);
  ax_status (*finish)(void*, ax_status);
  ax_status (*transfer)(void*);
};

/* Initialization allocates only a scoped writer. The first explicit begin
 * opens the existing FAT volume and creates an exclusive archive directory.
 * begin first acquires the original USB worker's quiet lease. end closes
 * partial output and the volume, then restores USB before freeing the writer. BUSY
 * retains the complete context; yield and retry before ending the resource
 * scope or unloading Runtime. No callback survives the completed teardown. */
ax_status ax_platform_archive_context(struct ax_service_scope*, const struct ax_boot_cold_context*,
                                      struct ax_diagnostic_context*);
ax_status ax_platform_archive_end(struct ax_diagnostic_context*);
#endif
