#include "internal.h"
#include "ax_module_resource.h"
#include "ax_transfer.h"
#include "maintenance_module.h"

static struct {
  const struct ax_boot_module_source* parent;
  struct ax_module_resource resource;
  struct ax_module_image image;
  const struct ax_maintenance_exports* exports;
  struct ax_service_scope* owner;
  struct ax_diagnostic_context* archive;
  ax_u32 busy;
} maintenance;

static ax_status module_status(int32_t status) {
  if (status == AXL_OK)
    return AX_OK;
  if (status == AXL_E_RESOURCE)
    return AX_E_RESOURCE;
  if (status == AXL_E_IO)
    return AX_E_IO;
  if (status == AXL_E_BUSY)
    return AX_E_BUSY;
  return AX_E_ABI;
}
static int image_span(uintptr_t pointer, ax_u32 bytes) {
  uintptr_t base = (uintptr_t)maintenance.image.base;
  return base && pointer >= base && pointer - base <= maintenance.image.image_bytes &&
         bytes <= maintenance.image.image_bytes - (pointer - base);
}
static int image_function(uintptr_t pointer) {
  return ((pointer & 1u) || !(pointer & 3u)) && image_span(pointer & ~(uintptr_t)1u, 4);
}
ax_status ax_maintenance_source_bind(const struct ax_boot_api* boot) {
  if (maintenance.parent || maintenance.image.allocation)
    return AX_E_BUSY;
  if (!boot || boot->abi_version < 0x10005u ||
      boot->bytes < offsetof(struct ax_boot_api, home_input) ||
      !(boot->capabilities & AX_BOOT_CAP_SHELL_MODULE) || !boot->shell_module ||
      boot->shell_module->version != ASPEX_MAINTENANCE_VERSION)
    return AX_E_ABI;
  /* The source borrows Bootstrap's protected bank, not the unloadable Shell.
   * Its entire enclosing invocation stays live until source_end succeeds. */
  maintenance.parent = boot->shell_module;
  return AX_OK;
}
static ax_status acquire(void* context) {
  struct ax_service_scope* scope = ax_resource_scope(context);
  if (!scope)
    return AX_E_ARGUMENT;
  if (maintenance.busy || maintenance.image.allocation)
    return AX_E_BUSY;
  if (!maintenance.parent)
    return AX_E_UNAVAILABLE;
  maintenance.busy = 1;
  ax_status status =
      module_status(ax_module_resource_open(maintenance.parent, &maintenance.resource));
  if (!status)
    status = module_status(
        ax_module_load(&ax_stock_io, &maintenance.resource.source, &maintenance.image));
  if (!status) {
    /* Only this validated ARM entry can populate the fixed export table.
     * Entry binds imports only; it cannot install a USB/quiet callback. */
    // NOLINTNEXTLINE(performance-no-int-to-ptr)
    status = ((ax_status (*)(const struct ax_maintenance_host*,
                             const struct ax_maintenance_exports**))maintenance.image.entry)(
        &ax_core_maintenance_host, &maintenance.exports);
    const struct ax_maintenance_exports* table = maintenance.exports;
    if (!status &&
        (!image_span((uintptr_t)table, sizeof(*table)) || ((uintptr_t)table & 3u) ||
         table->size != sizeof(*table) || table->abi != AX_MAINTENANCE_MODULE_ABI ||
         !image_function((uintptr_t)table->create) || !image_function((uintptr_t)table->transfer) ||
         !image_function((uintptr_t)table->session) ||
         !image_function((uintptr_t)table->archive_context) ||
         !image_function((uintptr_t)table->archive_end) ||
         !image_function((uintptr_t)table->retire)))
      status = AX_E_ABI;
  }
  if (status) {
    ax_module_unload(&ax_stock_io, &maintenance.image);
    maintenance.resource = (struct ax_module_resource){0};
    maintenance.exports = 0;
    maintenance.busy = 0;
  } else {
    maintenance.owner = scope;
  }
  return status;
}
static ax_status release(void) {
  if (!maintenance.image.allocation)
    return AX_OK;
  if (maintenance.archive)
    return AX_E_BUSY;
  ax_status status = maintenance.exports->retire();
  if (status)
    return AX_E_BUSY; /* Unknown retirement is never permission to unload. */
  maintenance.exports = 0;
  maintenance.owner = 0;
  ax_module_unload(&ax_stock_io, &maintenance.image);
  maintenance.resource = (struct ax_module_resource){0};
  maintenance.busy = 0;
  return AX_OK;
}
static void finish_operation(void) {
  /* Existing transfer returns only after stop has detached original callbacks.
   * Keep this extra lease check fail-closed if an owner is ever added later. */
  while (release() == AX_E_BUSY)
    ax_services.key_wait(100);
}
ax_status ax_storage_create(void* context, ax_u32 sectors) {
  ax_status status = acquire(context);
  if (!status) {
    status = maintenance.exports->create(context, sectors);
    finish_operation();
  }
  return status;
}
ax_status ax_storage_transfer(void* context) {
  ax_status status = acquire(context);
  if (!status) {
    status = maintenance.exports->transfer(context);
    finish_operation();
  }
  return status;
}
ax_status ax_storage_session(void* context, ax_u32 sectors,
                             const struct ax_storage_presenter* presenter) {
  ax_status status = acquire(context);
  if (!status) {
    status = maintenance.exports->session(context, sectors, presenter);
    finish_operation();
  }
  return status;
}
ax_status ax_platform_archive_context(struct ax_service_scope* scope,
                                      const struct ax_boot_cold_context* cold,
                                      struct ax_diagnostic_context* output) {
  ax_status status = acquire(scope);
  if (status)
    return status;
  status = maintenance.exports->archive_context(scope, cold, output);
  if (!status) {
    maintenance.archive = output;
    maintenance.busy = 0;
  } else {
    finish_operation();
  }
  return status;
}
ax_status ax_platform_archive_end(struct ax_diagnostic_context* context) {
  if (!context || context != maintenance.archive)
    return AX_E_HANDLE;
  if (maintenance.busy)
    return AX_E_BUSY;
  maintenance.busy = 1;
  ax_status status = maintenance.exports->archive_end(context);
  if (context->context) {
    maintenance.busy = 0;
    return AX_E_BUSY;
  }
  maintenance.archive = 0;
  finish_operation();
  return status;
}
ax_status ax_maintenance_scope_end(struct ax_service_scope* scope) {
  /* A caller may never release a FAT/scope owner while a module callback can
   * still reach it. The cold helper explicitly ends its diagnostic first. */
  return maintenance.owner == scope ? AX_E_BUSY : AX_OK;
}
ax_status ax_maintenance_source_end(void) {
  if (maintenance.busy || maintenance.image.allocation || maintenance.owner || maintenance.archive)
    return AX_E_BUSY;
  maintenance.parent = 0;
  return AX_OK;
}
