#include "internal.h"
#include "stock_storage.h"
#include "aspex_boot.h"
#include "ax_platform.h"
#include "ax_shell.h"
#include "ax_native_migration.h"

/* One AXRT allocation owns this complete synchronous environment session.
 * App allocations and services are children; no callback escapes to stock. */
struct environment {
  struct ax_service_scope* shell;
  uint32_t running;
};
static ax_status migrate(void* context) {
  struct environment* environment = context;
  if (!environment || !environment->shell || environment->running)
    return AX_E_BUSY;
  return ax_stock_environment_prepare(environment->shell);
}

static ax_status loader_status(int32_t status) {
  if (!status)
    return AX_OK;
  if (status == AXL_E_RESOURCE || status == AXL_E_EXHAUSTED)
    return AX_E_RESOURCE;
  if (status == AXL_E_NOFILE || status == AXL_E_NOTFOUND)
    return AX_E_NOT_FOUND;
  if (status == AXL_E_IO)
    return AX_E_IO;
  if (status == AXL_E_BUSY)
    return AX_E_BUSY;
  if (status == AXL_E_ABI || status == AXL_E_PLATFORM || status == AXL_E_REVISION ||
      status == AXL_E_CAP)
    return AX_E_ABI;
  return AX_E_TYPE;
}

static ax_status launch(void* context, const char* path, ax_i32* app_result) {
  struct environment* environment = context;
  if (!environment || !environment->shell || !path || !app_result)
    return AX_E_ARGUMENT;
  if (environment->running)
    return AX_E_BUSY;
  environment->running = 1;
  *app_result = 0;
  struct axl_image image = {0};
  struct ax_service_scope child;
  struct ax_api api;
  struct ax_result result = {AX_RESULT_U32, {.number = 0}};
  struct axl_trace trace = {0};
  const struct ax_call call = {0, 0, 0};
  ax_status status =
      loader_status(ax_platform_load(environment->shell, path, &ax_services, &image));
  if (!status) {
    ax_services_begin(&child, image.h.app_id, &api);
    status = ax_services_share_volume(&child, environment->shell);
    /* App code cannot stage another Runtime or enter USB mode while its
     * execution image is live. These are Shell-owned session operations. */
    api.storage = 0;
    api.capabilities &= ~AX_CAP_STORAGE_MANAGEMENT;
    if (!status && (image.h.caps & AX_CAP_STORAGE_MANAGEMENT))
      status = AX_E_ABI;
    if (!status)
      status = loader_status(axl_invoke(&image, &api, &call, &result, &trace));
    if (result.kind == AX_RESULT_OBJECT) {
      /* Legacy function results have no expression-dispatcher recipient in
       * an environment session. Dispose an unrooted stock value correctly. */
      ((void (*)(void*))0x135DA5u)(result.value.object);
      status = AX_E_TYPE;
    }
    *app_result = trace.app_status ? trace.app_status : (ax_i32)result.value.number;
    ax_status cleaned = ax_services_end(&child);
    if (!status && cleaned)
      status = AX_E_IO;
  }
  int32_t unloaded = axl_unload(&ax_stock_io, &image);
  if (!status && unloaded)
    status = loader_status(unloaded);
  environment->running = 0;
  return status;
}

uintptr_t ax_runtime_dispatch(const struct ax_boot_api* boot,
                              const struct ax_boot_request* request) {
  if (!boot || !request || boot->magic != AX_BOOT_MAGIC || (boot->abi_version >> 16) != 1 ||
      boot->abi_version < 0x00010003u || boot->bytes < sizeof(*boot) ||
      boot->firmware_revision != AX_REV19148 ||
      (boot->capabilities & (AX_BOOT_CAP_RUNTIME_UPDATE | AX_BOOT_CAP_ENVIRONMENT)) !=
          (AX_BOOT_CAP_RUNTIME_UPDATE | AX_BOOT_CAP_ENVIRONMENT) ||
      ax_services.negotiate(AX_ABI_MAJOR, AX_ABI_MINOR, AX_REV19148, 0) != AX_OK)
    return (uintptr_t)AX_E_ABI;
  if (request->op != AX_BOOT_SHELL || request->argc || request->argv)
    return (uintptr_t)AX_E_ARGUMENT;
  struct ax_service_scope scope;
  struct ax_api api;
  ax_services_begin(&scope, AX_PLATFORM_APP_ID, &api);
  scope.runtime_seal = boot->runtime_seal;
  struct environment environment = {&scope, 0};
  const struct ax_shell_ops operations = {
      .size = sizeof(operations), .context = &environment, .launch = launch, .migrate = migrate};
  ax_status status = ax_shell_run(&api, &operations);
  ax_status cleaned = ax_services_end(&scope);
  int32_t synced = ax_stock_storage_sync();
  if (!status && (cleaned || synced))
    status = AX_E_IO;
  return (uintptr_t)status;
}
