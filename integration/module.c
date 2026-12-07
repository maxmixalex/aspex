#include "internal.h"
#include "stock_storage.h"
#include "aspex_boot.h"
#include "ax_platform.h"
#include "ax_diagnostic.h"
#include "ax_shell.h"
#include "ax_native_migration.h"
#include "system_services.h"

/* One AXRT allocation owns this complete synchronous environment session.
 * App allocations and services are children; no callback escapes to stock. */
struct environment {
  struct ax_service_scope* shell;
  const struct ax_boot_api* boot;
  uint32_t running;
  uint32_t diagnostic_armed;
};
/* A busy cleanup still owns the invocation's scope, API, stack and image.
 * Keep this complete call frame alive while the original scheduler drains its
 * owners. A timeout cannot prove quiescence and must never authorize unload. */
static ax_status finish_scope(struct ax_service_scope* scope, struct ax_display_restore* restore) {
  ax_status status;
  do {
    status = restore ? ax_services_end_deferred(scope, restore) : ax_services_end(scope);
    if (status == AX_E_BUSY)
      ax_services.key_wait(100);
  } while (status == AX_E_BUSY);
  return status;
}
static int32_t finish_image(struct axl_image* image) {
  /* Every caller supplies its live local image and the validated fixed stock
   * I/O table. axl_unload's only non-BUSY outcome for these inputs is AXL_OK;
   * a future fallible release contract must retain the ticket/frame on error. */
  int32_t status;
  do {
    status = axl_unload(&ax_stock_io, image);
    if (status == AXL_E_BUSY)
      ax_services.key_wait(100);
  } while (status == AXL_E_BUSY);
  return status;
}
static ax_status stock_language(void* context, ax_u32* language) {
  struct environment* environment = context;
  if (!environment || !environment->shell || !language)
    return AX_E_ARGUMENT;
  if (environment->running || environment->diagnostic_armed)
    return AX_E_BUSY;
  return ax_services_stock_language(environment->shell, language);
}
#define MAINTENANCE_CAPS AX_PLATFORM_MAINTENANCE_CAPS
_Static_assert(AX_DIAGNOSTIC_APP_ID == AX_BOOT_MAINTENANCE_APP_ID, "diagnostic identity");
static ax_status migrate(void* context) {
  struct environment* environment = context;
  if (!environment || !environment->shell || environment->running || environment->diagnostic_armed)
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
  if (environment->running || environment->diagnostic_armed)
    return AX_E_BUSY;
  environment->running = 1;
  *app_result = 0;
  struct axl_image image = {0};
  struct ax_service_scope child;
  struct ax_api api;
  struct ax_result result = {AX_RESULT_U32, {.number = 0}};
  struct axl_trace trace = {0};
  struct ax_display_restore restore = {0};
  const struct ax_call call = {0, 0, 0};
  ax_status status =
      loader_status(ax_platform_load(environment->shell, path, &ax_services, &image));
  if (!status &&
      (image.h.app_id == AX_MAINTENANCE_APP_ID || image.h.app_id == AX_DIAGNOSTIC_APP_ID))
    status = AX_E_CAPABILITY;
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
    ax_status cleaned = finish_scope(&child, &restore);
    if (!status && cleaned)
      status = AX_E_IO;
  }
  int32_t unloaded = finish_image(&image);
  if (!status && unloaded)
    status = loader_status(unloaded);
  /* The callback belongs to this still-loaded Runtime, not the AXF. Keep
   * running set until the native frame has restored the original display. */
  ax_services_restore_display(&restore);
  environment->running = 0;
  return status;
}
static ax_status preview(void* context, const char* path, struct ax_package_info* package) {
  struct environment* environment = context;
  if (!environment || !environment->shell)
    return AX_E_ARGUMENT;
  if (environment->running || environment->diagnostic_armed)
    return AX_E_BUSY;
  return ax_platform_preview(environment->shell, path, package);
}
static ax_status arm_diagnostic(void* context, const char* path) {
  struct environment* environment = context;
  if (!environment || !environment->shell || !path)
    return AX_E_ARGUMENT;
  if (environment->running || environment->diagnostic_armed)
    return AX_E_BUSY;
  environment->running = 1;
  ax_status status = ax_platform_arm_diagnostic(environment->shell, path, environment->boot);
  environment->running = 0;
  if (!status)
    environment->diagnostic_armed = 1;
  return status;
}
static ax_status maintenance_negotiate(ax_u32 major, ax_u32 minor, ax_u32 revision,
                                       ax_u32 capabilities) {
  if (capabilities & ~MAINTENANCE_CAPS)
    return AX_E_CAPABILITY;
  return ax_services.negotiate(major, minor, revision, capabilities);
}
static ax_status maintenance_execute(struct axl_image* image,
                                     const struct ax_boot_cold_context* cold,
                                     struct ax_display_restore* restore) {
  struct ax_service_scope scope;
  struct ax_api api;
  ax_services_begin(&scope, image->h.app_id, &api);
  /* The archive-only helper has no ordinary file/update API. A private scoped
   * writer can create only its exclusive archive on the existing FAT volume;
   * the internal backend remains installed for ordinary scope cleanup. */
  api.capabilities &= MAINTENANCE_CAPS;
  api.negotiate = maintenance_negotiate;
  api.paths = 0;
  api.storage = 0;
  api.file_open = 0;
  api.file_open_named = 0;
  api.file_open_workspace = 0;
  api.file_read = 0;
  api.file_write = 0;
  api.file_close = 0;
  api.file_seek = 0;
  api.file_size = 0;
  api.query_service = 0;
  struct ax_diagnostic_context diagnostic = {0};
  ax_status status = ax_platform_archive_context(&scope, cold, &diagnostic);
  const struct ax_call call = {0, 0, &diagnostic};
  struct ax_result result = {AX_RESULT_U32, {.number = 0}};
  struct axl_trace trace = {0};
  if (!status)
    status = loader_status(axl_invoke(image, &api, &call, &result, &trace));
  /* This entry accepts archive-only tools. Cancellation and normal completion
   * both return to the original startup path after all resources are closed. */
  if (trace.app_status == AX_E_CANCELLED)
    status = AX_OK;
  if (result.kind == AX_RESULT_OBJECT) {
    ((void (*)(void*))0x135DA5u)(result.value.object);
    status = AX_E_TYPE;
  }
  if (diagnostic.context) {
    ax_status archived;
    do {
      archived = ax_platform_archive_end(&diagnostic);
      if (archived == AX_E_BUSY)
        ax_services.key_wait(100);
    } while (archived == AX_E_BUSY);
    if (!status)
      status = archived;
  }
  ax_status cleaned = finish_scope(&scope, restore);
  int32_t synced = ax_stock_storage_sync();
  if (!status && (cleaned || synced))
    status = AX_E_IO;
  return status;
}
static uintptr_t startup_diagnostic(const struct ax_boot_api* boot,
                                    const struct ax_boot_request* request) {
  if (boot->abi_version < 0x10004u || boot->bytes < sizeof(*boot) ||
      !(boot->capabilities & AX_BOOT_CAP_COLD_MAINTENANCE))
    return (uintptr_t)AX_E_ABI;
  const struct ax_boot_cold_context* cold = request->self;
  if (request->kind != AX_BOOT_MAINTENANCE_ARCHIVE_ONLY ||
      request->appid != AX_BOOT_MAINTENANCE_APP_ID || request->app || request->reserved || !cold ||
      cold->magic != AX_BOOT_COLD_CONTEXT_MAGIC || cold->bytes != sizeof(*cold) ||
      cold->format != 1 || cold->origin != AX_BOOT_ORIGIN_PRIMARY_RESTORE ||
      cold->mode != AX_BOOT_MAINTENANCE_ARCHIVE_ONLY || !cold->sequence || cold->helper_bank > 1 ||
      cold->helper_version < 0x30000u || cold->reserved ||
      cold->intent_phase != AX_BOOT_MAINTENANCE_ENTERED)
    return (uintptr_t)AX_E_ARGUMENT;
  struct axl_image image = {0};
  struct ax_display_restore restore = {0};
  ax_status status = loader_status(ax_platform_load_diagnostic(cold, &ax_services, &image));
  if (!status)
    status = maintenance_execute(&image, cold, &restore);
  int32_t unloaded = finish_image(&image);
  if (!status && unloaded)
    status = loader_status(unloaded);
  ax_services_restore_display(&restore);
  return (uintptr_t)status;
}
uintptr_t ax_runtime_dispatch(const struct ax_boot_api* boot,
                              const struct ax_boot_request* request) {
  if (!boot || !request || boot->magic != AX_BOOT_MAGIC || (boot->abi_version >> 16) != 1 ||
      boot->abi_version < 0x00010003u ||
      boot->bytes < offsetof(struct ax_boot_api, maintenance_arm) ||
      boot->firmware_revision != AX_REV19148 ||
      (boot->capabilities & (AX_BOOT_CAP_RUNTIME_UPDATE | AX_BOOT_CAP_ENVIRONMENT)) !=
          (AX_BOOT_CAP_RUNTIME_UPDATE | AX_BOOT_CAP_ENVIRONMENT) ||
      ax_services.negotiate(AX_ABI_MAJOR, AX_ABI_MINOR, AX_REV19148, 0) != AX_OK)
    return (uintptr_t)AX_E_ABI;
  if (request->argc || request->argv)
    return (uintptr_t)AX_E_ARGUMENT;
  if (request->op == AX_BOOT_MAINTENANCE)
    return startup_diagnostic(boot, request);
  if (request->op != AX_BOOT_SHELL)
    return (uintptr_t)AX_E_ARGUMENT;
  struct ax_service_scope scope;
  struct ax_api api;
  ax_services_begin(&scope, AX_PLATFORM_APP_ID, &api);
  scope.runtime_seal = boot->runtime_seal;
  struct environment environment = {.shell = &scope, .boot = boot};
  struct ax_service text = {.size = sizeof(text)};
  ax_status text_status = ax_system_query(&scope, AX_SERVICE_TEXT, AX_TEXT_VERSION, &text);
  const struct ax_shell_ops operations = {
      .size = sizeof(operations),
      .context = &environment,
      .launch = launch,
      .migrate = migrate,
      .arm_diagnostic = arm_diagnostic,
      .preview = preview,
      .text = !text_status && text.table_bytes >= sizeof(ax_scoped_text) ? text.table : 0,
      .text_context = text.context,
      .stock_language = stock_language};
  ax_status status = ax_shell_run(&api, &operations);
  environment.running = 1;
  ax_status cleaned = finish_scope(&scope, 0);
  environment.shell = 0;
  int32_t synced = ax_stock_storage_sync();
  if ((status == AX_OK || status == AX_SHELL_RESTART) && (cleaned || synced))
    status = AX_E_IO;
  if (status == AX_SHELL_RESTART)
    status = environment.diagnostic_armed ? AX_OK : AX_E_ARGUMENT;
  else if (environment.diagnostic_armed) {
    if (!boot->maintenance_cancel || boot->maintenance_cancel())
      status = AX_E_IO;
  }
  return (uintptr_t)status;
}
