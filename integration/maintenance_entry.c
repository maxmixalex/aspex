#include "maintenance_module.h"
#include "ax_transfer.h"
#include "ax_usb_msc.h"

const struct ax_maintenance_host* ax_maintenance_imports;
static struct ax_diagnostic_context* active_archive;

static ax_status archive_context(struct ax_service_scope* scope,
                                 const struct ax_boot_cold_context* cold,
                                 struct ax_diagnostic_context* output) {
  if (active_archive)
    return AX_E_BUSY;
  ax_status status = ax_platform_archive_context(scope, cold, output);
  if (!status)
    active_archive = output;
  return status;
}
static ax_status archive_end(struct ax_diagnostic_context* context) {
  if (!context || context != active_archive)
    return AX_E_HANDLE;
  ax_status status = ax_platform_archive_end(context);
  if (!context->context)
    active_archive = 0;
  return status;
}
static ax_status retire(void) {
  if (active_archive || !ax_usb_msc_unload_ready())
    return AX_E_BUSY;
  ax_maintenance_imports = 0;
  return AX_OK;
}
static const struct ax_maintenance_exports exports = {
    sizeof(exports),    AX_MAINTENANCE_MODULE_ABI, ax_storage_create, ax_storage_transfer,
    ax_storage_session, archive_context,           archive_end,       retire};

/* ARM entry, no original scheduler hook or dynamic symbol resolution. */
ax_status ax_runtime_dispatch(const struct ax_maintenance_host* host,
                              const struct ax_maintenance_exports** output) {
  if (!output)
    return AX_E_ARGUMENT;
  *output = 0;
  if (ax_maintenance_imports)
    return AX_E_BUSY;
  if (!host || host->size != sizeof(*host) || host->abi != AX_MAINTENANCE_MODULE_ABI ||
      !host->services || host->services->size < AX_API_V1_3_BYTES ||
      host->services->magic != AX_API_MAGIC || host->services->major != 1 || !host->scope ||
      !host->volume || !host->status || !host->prepare || !host->creation_check ||
      !host->stock_open || !host->stock_close || !host->identity || !host->sync || !host->surface ||
      !host->redraw || !host->allocate || !host->release || !host->stock_allocate ||
      !host->stock_release || !host->open || !host->read || !host->write || !host->size_of ||
      !host->close || !host->stat || !host->mkdir || !host->rename || !host->host_begin ||
      !host->host_read || !host->host_write || !host->host_eject || !host->host_end ||
      !host->sha_begin || !host->sha_update || !host->sha_end)
    return AX_E_ABI;
  ax_maintenance_imports = host;
  *output = &exports;
  return AX_OK;
}
