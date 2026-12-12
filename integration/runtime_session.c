#include "internal.h"
#include "stock_storage.h"
#include "aspex_boot.h"
#include "ax_platform.h"
#include "ax_diagnostic.h"
#include "ax_shell.h"
#include "ax_native_migration.h"
#include "system_services.h"
#include "ax_exchange.h"
#include "ax_transfer.h"
#if defined(ASPEX_SPLIT_MAINTENANCE)
#include "maintenance_module.h"
#include "ax_module_resource.h"
#endif
#if defined(ASPEX_EXPERIMENTAL_HOME_INPUT)
#define LAUNCH_SUCCEEDED(status) ((status) >= 0)
#define SESSION_SUCCEEDED(status) ((status) >= 0)
#else
#define LAUNCH_SUCCEEDED(status) (!(status))
#define SESSION_SUCCEEDED(status) ((status) == AX_OK || (status) == AX_SHELL_RESTART)
#endif
#if defined(ASPEX_SPLIT_SHELL)
#include "ax_module.h"
#include "ax_migration_host.h"
#endif

/* One AXRT allocation owns this complete synchronous environment session.
 * App allocations and services are children; no callback escapes to stock. */
struct shell_handoff {
  void* allocation;
  const char* path;
  uint32_t bytes;
};
struct environment {
  struct ax_service_scope* shell;
  const struct ax_boot_api* boot;
  uint32_t running;
  uint32_t diagnostic_armed;
  uint32_t ui_language;
  struct shell_handoff pending;
  /* Two alternated copies let the current Shell borrow remain immutable while
   * it prepares the next launch. Larger snapshots retain the same heap path;
   * this is no cap on directory depth, marks, clipboard or resume contents. */
  uint32_t handoff_inline[2][32];
  uint32_t handoff_next;
#if defined(ASPEX_SPLIT_SHELL)
  const uint8_t* shell_base;
  uint32_t shell_bytes;
#endif
};
static void release_handoff(struct environment* environment, struct shell_handoff* handoff) {
  if (handoff->allocation != environment->handoff_inline[0] &&
      handoff->allocation != environment->handoff_inline[1])
    ax_stock_release(handoff->allocation);
  *handoff = (struct shell_handoff){0};
}
/* A busy cleanup still owns the invocation's scope, API, stack and image.
 * Keep this complete call frame alive while the original scheduler drains its
 * owners. A timeout cannot prove quiescence and must never authorize unload. */
static ax_status finish_scope(struct ax_service_scope* scope, struct ax_display_restore* restore) {
  ax_status status;
  do {
#if defined(ASPEX_SPLIT_MAINTENANCE)
    status = ax_maintenance_scope_end(scope);
    if (!status)
#endif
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
static ax_status set_ui_language(void* context, ax_u32 language) {
  struct environment* environment = context;
  if (!environment || !environment->shell ||
      (language != AX_UI_LANGUAGE_ENGLISH && language != AX_UI_LANGUAGE_CHINESE))
    return AX_E_ARGUMENT;
  if (environment->running || environment->diagnostic_armed)
    return AX_E_BUSY;
  environment->ui_language = language;
  environment->shell->ui_language = language;
  return AX_OK;
}
static ax_status storage_session(void* context, ax_u32 sectors,
                                 const struct ax_storage_presenter* presenter) {
  struct environment* environment = context;
  if (!environment || !environment->shell || environment->running || environment->diagnostic_armed)
    return AX_E_BUSY;
  return ax_storage_session(environment->shell, sectors, presenter);
}
#define MAINTENANCE_CAPS AX_PLATFORM_MAINTENANCE_CAPS
_Static_assert(AX_DIAGNOSTIC_APP_ID == AX_BOOT_MAINTENANCE_APP_ID, "diagnostic identity");
#if defined(ASPEX_SPLIT_SHELL)
static ax_status migrate_phase(void* context, ax_shell_migration_entry entry) {
  struct environment* environment = context;
  if (!environment || !environment->shell || !entry)
    return AX_E_ARGUMENT;
  if (environment->running || environment->diagnostic_armed)
    return AX_E_BUSY;
  uintptr_t address = (uintptr_t)entry & ~(uintptr_t)1u;
  uintptr_t base = (uintptr_t)environment->shell_base;
  /* A Thumb BL/BLX can occupy two halfwords. This private, trusted callback
   * must have room for that prefix inside the initialized image, not BSS. */
  const uintptr_t instruction = 4u;
  if ((!((uintptr_t)entry & 1u) && (address & 3u)) || !base || address < base ||
      address - base > environment->shell_bytes ||
      environment->shell_bytes - (address - base) < instruction)
    return AX_E_HANDLE;
  environment->running = 1;
  ax_status status = ax_stock_environment_prepare_with(environment->shell, entry);
  environment->running = 0;
  return status;
}
#else
static ax_status migrate(void* context) {
  struct environment* environment = context;
  if (!environment || !environment->shell || environment->running || environment->diagnostic_armed)
    return AX_E_BUSY;
  return ax_stock_environment_prepare(environment->shell);
}
#endif
static ax_status loader_status(int32_t status) {
  /* Private loader errors occupy a small negative range. Keep the public
   * mapping in bytes instead of resident ARM comparisons. Reserved values
   * and values outside the table retain the generic type error. */
  static const int8_t errors[] = {
      AX_OK,     AX_E_NOT_FOUND, AX_E_TYPE,     AX_E_ABI,  AX_E_ABI,  AX_E_ABI,       AX_E_ABI,
      AX_E_TYPE, AX_E_RESOURCE,  AX_E_TYPE,     AX_E_TYPE, AX_E_TYPE, AX_E_NOT_FOUND, AX_E_TYPE,
      AX_E_BUSY, AX_E_IO,        AX_E_TYPE,     AX_E_TYPE, AX_E_TYPE, AX_E_TYPE,      AX_E_TYPE,
      AX_E_TYPE, AX_E_TYPE,      AX_E_RESOURCE, AX_E_TYPE,
  };
  _Static_assert(sizeof(errors) == 1u - AXL_E_ARGUMENT, "loader status extent");
  /* Unsigned subtraction also handles INT32_MIN without signed overflow. */
  uint32_t index = 0u - (uint32_t)status;
  return index < sizeof(errors) ? errors[index] : AX_E_TYPE;
}
static ax_status defer_launch(void* context, const char* path, const void* snapshot, ax_u32 bytes) {
  struct environment* environment = context;
  if (!environment || !environment->shell || !path || path[0] != '/' || !snapshot || !bytes ||
      bytes == UINT32_MAX)
    return AX_E_ARGUMENT;
  if (environment->running || environment->diagnostic_armed || environment->pending.allocation)
    return AX_E_BUSY;
  uint32_t path_bytes = 1;
  while (path[path_bytes - 1]) {
    if (path_bytes == UINT32_MAX - bytes)
      return AX_E_RESOURCE;
    ++path_bytes;
  }
  uint32_t total = bytes + path_bytes;
  uint8_t* copy;
  if (total <= sizeof(environment->handoff_inline[0])) {
    copy = (uint8_t*)environment->handoff_inline[environment->handoff_next];
    environment->handoff_next ^= 1u;
  } else
    copy = ax_stock_allocate(total);
  if (!copy)
    return AX_E_RESOURCE;
  for (uint32_t i = 0; i < bytes; ++i)
    copy[i] = ((const uint8_t*)snapshot)[i];
  for (uint32_t i = 0; i < path_bytes; ++i)
    copy[bytes + i] = (uint8_t)path[i];
  /* The Shell's temporary snapshot and path can now be released. The copy
   * belongs to the resident frame, not either service scope. */
  environment->pending = (struct shell_handoff){copy, (const char*)copy + bytes, bytes};
  return AX_OK;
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
    child.ui_language = environment->ui_language;
    status = ax_services_share_volume(&child, environment->shell);
    /* App code cannot stage another Runtime or enter USB mode while its
     * execution image is live. These are Shell-owned session operations. */
    api.storage = 0;
    api.capabilities &= ~AX_CAP_STORAGE_MANAGEMENT;
#if defined(ASPEX_EXPERIMENTAL_HOME_INPUT)
    const struct ax_boot_home_input* home = ax_boot_home_provider(environment->boot);
    if (home)
      api.capabilities |= AX_CAP_HOME_INPUT;
#endif
    if (!status && (image.h.caps & AX_CAP_STORAGE_MANAGEMENT))
      status = AX_E_ABI;
    if (!status)
      status = loader_status(axl_invoke(&image, &api, &call, &result, &trace));
    if (result.kind == AX_RESULT_OBJECT) {
      /* Legacy function results have no expression-dispatcher recipient in
       * an environment session. Dispose an unrooted stock value correctly. */
      ax_runtime_dispose_object(result.value.object);
      status = AX_E_TYPE;
    }
    *app_result = trace.app_status ? trace.app_status : (ax_i32)result.value.number;
#if defined(ASPEX_EXPERIMENTAL_HOME_INPUT)
    if (!status && result.kind == AX_RESULT_HOME_INPUT) {
      status = home ? home->capture(home->context, result.value.input) : AX_E_UNAVAILABLE;
      if (!status)
        status = AX_BOOT_HOME_INPUT_READY;
      *app_result = 0;
    }
#endif
    ax_status cleaned = finish_scope(&child, &restore);
    if (LAUNCH_SUCCEEDED(status) && cleaned)
      status = AX_E_IO;
  }
  int32_t unloaded = finish_image(&image);
  if (LAUNCH_SUCCEEDED(status) && unloaded)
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
static ax_status storage_usage(void* context, struct ax_shell_storage_usage* output) {
  struct environment* environment = context;
  if (!environment || !environment->shell || !output || output->size != sizeof(*output))
    return AX_E_ARGUMENT;
  *output = (struct ax_shell_storage_usage){.size = sizeof(*output)};
  if (environment->running || environment->diagnostic_armed)
    return AX_E_BUSY;
  struct ax_exchange* volume = 0;
  ax_status status = ax_exchange_scope_volume(environment->shell, &volume);
  struct ax_exchange_stock_usage usage;
  if (!status)
    status = ax_exchange_stock_usage(volume, &usage);
  if (!status) {
    output->known = AX_SHELL_USAGE_ACTIVE | AX_SHELL_USAGE_BACKUPS | AX_SHELL_USAGE_OTHER |
                    AX_SHELL_USAGE_RESERVE;
    output->active_bytes = usage.active_bytes;
    output->backup_bytes = usage.retained_bytes;
    output->other_bytes = usage.other_bytes;
    output->reserve_bytes = usage.reserve_bytes;
  }
  return status;
}
static ax_status storage_plan(void* context, ax_u32 sectors, int grow,
                              struct ax_shell_storage_plan* output) {
  struct environment* environment = context;
  if (!environment || !environment->shell || !output || output->size != sizeof(*output))
    return AX_E_ARGUMENT;
  *output = (struct ax_shell_storage_plan){.size = sizeof(*output), .requested_sectors = sectors};
  if (environment->running || environment->diagnostic_armed)
    return AX_E_BUSY;
  struct ax_exchange* volume = 0;
  ax_status status = grow ? ax_exchange_scope_volume(environment->shell, &volume) : AX_OK;
  struct ax_exchange_stock_plan plan;
  if (!status)
    status = ax_exchange_stock_plan(volume, sectors, grow, &plan);
  if (!status) {
    output->known = AX_SHELL_PLAN_ALLOCATED | AX_SHELL_PLAN_ADDITIONAL | AX_SHELL_PLAN_FREE_AFTER |
                    AX_SHELL_PLAN_RESERVE;
    output->allocated_bytes = plan.allocated_bytes;
    output->additional_bytes = plan.additional_bytes;
    output->original_free_after = plan.free_after_bytes;
    output->reserve_bytes = plan.reserve_bytes;
  }
  return status;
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
  /* Text and present keep this scope's borrowed surface; no file, thread,
   * original-object or executable-memory discovery escapes this filter. */
  api.query_service = ax_system_query_maintenance;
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
    ax_runtime_dispose_object(result.value.object);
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
/* The cold startup archive has a separate scope/frame. Keep it out of the
 * ordinary Shell session's persistent frame even under cross-unit LTO. */
static __attribute__((noinline, cold)) uintptr_t
startup_diagnostic(const struct ax_boot_api* boot, const struct ax_boot_request* request) {
  if (boot->abi_version < 0x10004u || boot->bytes < offsetof(struct ax_boot_api, shell_module) ||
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
static ax_status run_shell(const struct ax_boot_api* boot, const struct ax_api* api,
                           const struct ax_shell_ops* operations) {
#if defined(ASPEX_SPLIT_SHELL)
  if (boot->abi_version < 0x10005u || boot->bytes < offsetof(struct ax_boot_api, home_input) ||
      !(boot->capabilities & AX_BOOT_CAP_SHELL_MODULE) || !boot->shell_module)
    return AX_E_ABI;
  struct ax_module_image image = {0};
#if defined(ASPEX_SPLIT_MAINTENANCE)
  ax_status status = loader_status(ax_module_load_prefix(&ax_stock_io, boot->shell_module, &image));
#else
  ax_status status = loader_status(ax_module_load(&ax_stock_io, boot->shell_module, &image));
#endif
  if (status)
    return status;
  struct environment* environment = operations->context;
  environment->shell_base = image.base;
  environment->shell_bytes = image.image_bytes;
  /* The validated ARM image entry includes its original instruction-state bit. */
  // NOLINTNEXTLINE(performance-no-int-to-ptr)
  status = ((ax_status (*)(const struct ax_api*, const struct ax_shell_ops*))image.entry)(
      api, operations);
  environment->shell_base = 0;
  environment->shell_bytes = 0;
  /* No Shell frame or pointer survives the synchronous return. The opaque
   * resume snapshot contains data only and belongs to the resident caller. */
  ax_module_unload(&ax_stock_io, &image);
  return status;
#else
  (void)boot;
  return ax_shell_run(api, operations);
#endif
}
/* Keep only the active mode's frame on the original foreground stack. */
static __attribute__((noinline)) uintptr_t environment_session(const struct ax_boot_api* boot) {
  struct ax_service_scope scope;
  struct ax_api api;
  ax_services_begin(&scope, AX_PLATFORM_APP_ID, &api);
  scope.runtime_seal = boot->runtime_seal;
  struct environment environment = {.shell = &scope, .boot = boot};
  struct ax_service text = {.size = sizeof(text)};
  ax_status text_status = ax_system_query(&scope, AX_SERVICE_TEXT, AX_TEXT_VERSION, &text);
  struct ax_shell_ops operations = {
      .size = sizeof(operations),
      .context = &environment,
      .launch = launch,
#if defined(ASPEX_SPLIT_SHELL)
      .migration_host = &ax_core_migration_host,
      .migrate_phase = migrate_phase,
#else
      .migrate = migrate,
#endif
      .arm_diagnostic = arm_diagnostic,
      .preview = preview,
      .text = !text_status && text.table_bytes >= sizeof(ax_scoped_text) ? text.table : 0,
      .text_context = text.context,
      .stock_language = stock_language,
      .defer_launch = defer_launch,
      .storage_usage = storage_usage,
      .storage_plan = storage_plan,
      .set_ui_language = set_ui_language,
      .storage_session = storage_session};
  struct shell_handoff resume = {0};
  ax_status status;
  for (;;) {
    status = run_shell(boot, &api, &operations);
    /* Every Shell stack frame and heap owner has retired before an AXF load.
     * A prior immutable snapshot is borrowed only by the completed call. */
    release_handoff(&environment, &resume);
    operations.resume = 0;
    operations.resume_bytes = 0;
    if (status != AX_SHELL_LAUNCH)
      break;
    if (!environment.pending.allocation) {
      status = AX_E_ARGUMENT;
      break;
    }
    resume = environment.pending;
    environment.pending = (struct shell_handoff){0};
    operations.launch_status = launch(&environment, resume.path, &operations.launch_result);
#if defined(ASPEX_EXPERIMENTAL_HOME_INPUT)
    if (operations.launch_status == AX_BOOT_HOME_INPUT_READY) {
      release_handoff(&environment, &resume);
      status = AX_BOOT_HOME_INPUT_READY;
      break;
    }
#endif
    operations.resume = resume.allocation;
    operations.resume_bytes = resume.bytes;
  }
  /* A failed or interrupted Shell call cannot leak a queued launch or cause
   * it to execute without the explicit, completed handoff status. */
  release_handoff(&environment, &environment.pending);
  environment.pending = (struct shell_handoff){0};
  environment.running = 1;
  ax_status cleaned = finish_scope(&scope, 0);
  environment.shell = 0;
  int32_t synced = ax_stock_storage_sync();
  if (SESSION_SUCCEEDED(status) && (cleaned || synced))
    status = AX_E_IO;
  if (status == AX_SHELL_RESTART)
    status = environment.diagnostic_armed ? AX_OK : AX_E_ARGUMENT;
  else if (environment.diagnostic_armed) {
    if (!boot->maintenance_cancel || boot->maintenance_cancel())
      status = AX_E_IO;
  }
  return (uintptr_t)status;
}

uintptr_t ax_runtime_session(const struct ax_boot_api* boot,
                             const struct ax_boot_request* request) {
  if (!boot || !request || boot->magic != AX_BOOT_MAGIC || (boot->abi_version >> 16) != 1 ||
      boot->abi_version < 0x00010003u ||
      boot->bytes < offsetof(struct ax_boot_api, maintenance_arm) ||
      boot->firmware_revision != AX_TARGET_REVISION ||
      (boot->capabilities & (AX_BOOT_CAP_RUNTIME_UPDATE | AX_BOOT_CAP_ENVIRONMENT)) !=
          (AX_BOOT_CAP_RUNTIME_UPDATE | AX_BOOT_CAP_ENVIRONMENT) ||
      ax_services.negotiate(AX_ABI_MAJOR, AX_ABI_MINOR, AX_TARGET_REVISION, 0) != AX_OK)
    return (uintptr_t)AX_E_ABI;
  if (request->argc || request->argv)
    return (uintptr_t)AX_E_ARGUMENT;
#if defined(ASPEX_SPLIT_MAINTENANCE)
  if (request->op != AX_BOOT_MAINTENANCE && request->op != AX_BOOT_SHELL)
    return (uintptr_t)AX_E_ARGUMENT;
  ax_status bound = ax_maintenance_source_bind(boot);
  if (bound)
    return (uintptr_t)bound;
  uintptr_t result = request->op == AX_BOOT_MAINTENANCE ? startup_diagnostic(boot, request)
                                                        : environment_session(boot);
  while (ax_maintenance_source_end() == AX_E_BUSY)
    ax_services.key_wait(100);
  return result;
#else
  if (request->op == AX_BOOT_MAINTENANCE)
    return startup_diagnostic(boot, request);
  if (request->op != AX_BOOT_SHELL)
    return (uintptr_t)AX_E_ARGUMENT;
  return environment_session(boot);
#endif
}
