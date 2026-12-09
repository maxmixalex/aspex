#ifndef ASPEX_NATIVE_PLATFORM_H
#define ASPEX_NATIVE_PLATFORM_H
#include "ax_loader.h"
struct ax_boot_api;
struct ax_boot_cold_context;
#define AX_PLATFORM_MAINTENANCE_CAPS                                                               \
  (AX_CAP_INTEGER | AX_CAP_TIME_KEY | AX_CAP_DIRECT_GRAPHICS | AX_CAP_MEMORY |                     \
   AX_CAP_MANAGED_GRAPHICS | AX_CAP_REALLOC | AX_CAP_SYSTEM_SERVICES)
/* Load one ordinary FAT AXF. The returned image is owned by the caller and
 * released with axl_unload(&ax_stock_io,...). No application code runs here. */
int32_t ax_platform_load(void*, const char*, const struct ax_api*, struct axl_image*);
/* Internal Shell thumbnail only: bounded, unverified AXF header/metadata.
 * Does not replace the public storage.describe full validation contract. The
 * FAT source and metadata allocation are closed/freed before this returns. */
ax_status ax_platform_preview(void*, const char*, struct ax_package_info*);
/* Internal startup diagnostics. The synchronous arm copies a validated FAT
 * AXDG through the permanent Bootstrap callback; no application runs here.
 * Cold loading reads only the fixed protected bank, checks its full SHA-256
 * and AXF identity, then closes the source before returning an owned image. */
ax_status ax_platform_arm_diagnostic(void*, const char*, const struct ax_boot_api*);
int32_t ax_platform_load_diagnostic(const struct ax_boot_cold_context*, const struct ax_api*,
                                    struct axl_image*);
#endif
