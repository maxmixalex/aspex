#include "system_services.h"
#include "aspex_threads.h"
#include "ax_transfer.h"
#include "stock_memory.h"
#ifdef ASPEX_EXPERIMENTAL_HARDWARE
#include "hardware.h"
static const struct ax_hardware_api hardware = {sizeof(hardware), AX_HARDWARE_VERSION,
                                                ax_hardware_snapshot, ax_hardware_microseconds};
#endif
#ifdef ASPEX_EXPERIMENTAL_THREADS
#include "threads.h"
#endif
#ifdef ASPEX_EXPERIMENTAL_OBJECTS
#include "objects.h"
#endif

static const struct ax_transient_api transient = {sizeof(transient), ax_app_transient_open};
#ifdef ASPEX_EXPERIMENTAL_SERVICES
static const struct ax_display_api display = {sizeof(display), ax_services_display_present};
static ax_status publish_owned(void* context, void* memory, ax_u32 bytes) {
  ax_status status = ax_resource_owned_memory(context, memory, bytes);
  if (!status)
    ax_stock_publish_code(memory, bytes);
  return status;
}
static const struct ax_executable_memory_api executable_memory = {
    sizeof(executable_memory), AX_EXECUTABLE_MEMORY_VERSION, publish_owned};
#endif

static ax_status information_status(void* context, struct ax_storage_status* out) {
  const struct ax_service_scope* scope = ax_resource_scope(context);
  if (!scope)
    return AX_E_HANDLE;
  if (scope->child_scopes)
    return AX_E_BUSY;
  return ax_storage_status(context, out);
}
static ax_status information_original_space(void* context, struct ax_storage_space* out) {
  const struct ax_service_scope* scope = ax_resource_scope(context);
  if (!scope)
    return AX_E_HANDLE;
  if (scope->child_scopes)
    return AX_E_BUSY;
  return ax_storage_original_space(context, out);
}
static ax_status information_ui_language(void* context, ax_u32* out) {
  const struct ax_service_scope* scope = ax_resource_scope(context);
  if (!scope)
    return AX_E_HANDLE;
  if (scope->child_scopes)
    return AX_E_BUSY;
  if (!out)
    return AX_E_ARGUMENT;
  if (scope->ui_language != AX_UI_LANGUAGE_ENGLISH && scope->ui_language != AX_UI_LANGUAGE_CHINESE)
    return AX_E_UNAVAILABLE;
  *out = scope->ui_language;
  return AX_OK;
}
static const struct ax_system_information_api information = {
    sizeof(information), information_status, information_original_space, information_ui_language};

static ax_status maintenance_information_unavailable(void* context) {
  const struct ax_service_scope* scope = ax_resource_scope(context);
  return !scope ? AX_E_HANDLE : scope->child_scopes ? AX_E_BUSY : AX_E_UNAVAILABLE;
}
static ax_status maintenance_status(void* context, struct ax_storage_status* output) {
  (void)output;
  return maintenance_information_unavailable(context);
}
static ax_status maintenance_space(void* context, struct ax_storage_space* output) {
  (void)output;
  return maintenance_information_unavailable(context);
}
static const struct ax_system_information_api maintenance_information = {
    sizeof(maintenance_information), maintenance_status, maintenance_space,
    information_ui_language};

ax_status ax_system_query_maintenance(void* context, ax_u32 id, ax_u32 version,
                                      struct ax_service* result) {
  if (id != AX_SERVICE_TEXT && id != AX_SERVICE_SYSTEM_INFORMATION && id != AX_SERVICE_DISPLAY)
    return AX_E_UNAVAILABLE;
  ax_status status = ax_system_query(context, id, version, result);
  if (!status && id == AX_SERVICE_SYSTEM_INFORMATION)
    result->table = &maintenance_information;
  return status;
}

ax_status ax_system_query(void* context, ax_u32 id, ax_u32 version, struct ax_service* result) {
  if (!result || result->size < sizeof(*result) || !id || !version)
    return AX_E_ARGUMENT;
  if (!ax_resource_scope(context))
    return AX_E_HANDLE;
  if (id != AX_SERVICE_TEXT && id != AX_SERVICE_GRAPHICS && id != AX_SERVICE_TRANSIENT_FILES &&
      id != AX_SERVICE_SYSTEM_INFORMATION && id != AX_SERVICE_DISPLAY &&
      id != AX_SERVICE_EXECUTABLE_MEMORY && id != AX_SERVICE_THREADS &&
      id != AX_SERVICE_ORIGINAL_OBJECTS && id != AX_SERVICE_HARDWARE)
    return AX_E_UNAVAILABLE;
  if (version != 1u && !(id == AX_SERVICE_THREADS && version == AX_THREADS_CONTEXT_VERSION) &&
      !(id == AX_SERVICE_ORIGINAL_OBJECTS && version == 2u))
    return AX_E_ABI;
  if (id == AX_SERVICE_HARDWARE) {
#ifdef ASPEX_EXPERIMENTAL_HARDWARE
    *result = (struct ax_service){
        sizeof(*result),  id,        version, AX_SERVICE_EXPERIMENTAL | AX_SERVICE_UI_THREAD,
        sizeof(hardware), &hardware, context};
    return AX_OK;
#else
    return AX_E_UNAVAILABLE;
#endif
  }
  if (id == AX_SERVICE_ORIGINAL_OBJECTS) {
#ifdef ASPEX_EXPERIMENTAL_OBJECTS
    return version == AX_OBJECTS_BACKING_VERSION ? ax_objects_backing_query(context, result)
                                                 : ax_objects_query(context, result);
#else
    return AX_E_UNAVAILABLE;
#endif
  }
  if (id == AX_SERVICE_THREADS) {
#ifdef ASPEX_EXPERIMENTAL_THREADS
    return version == AX_THREADS_CONTEXT_VERSION ? ax_threads_context_query(context, result)
                                                 : ax_threads_query(context, result);
#else
    return AX_E_UNAVAILABLE;
#endif
  }
  if (id == AX_SERVICE_SYSTEM_INFORMATION) {
    *result = (struct ax_service){sizeof(*result),     id,           version, AX_SERVICE_UI_THREAD,
                                  sizeof(information), &information, context};
    return AX_OK;
  }
  if (id == AX_SERVICE_TRANSIENT_FILES) {
    const struct ax_service_scope* scope = ax_resource_scope(context);
    if (!scope->paths || !scope->paths->open || !scope->paths->close || !scope->paths->unlink ||
        !scope->paths->mkdir || !scope->paths->stat)
      return AX_E_UNAVAILABLE;
    *result = (struct ax_service){sizeof(*result),   id,         version, AX_SERVICE_UI_THREAD,
                                  sizeof(transient), &transient, context};
    return AX_OK;
  }
#ifdef ASPEX_EXPERIMENTAL_SERVICES
  if (id == AX_SERVICE_EXECUTABLE_MEMORY) {
    *result = (struct ax_service){sizeof(*result),
                                  id,
                                  version,
                                  AX_SERVICE_EXPERIMENTAL | AX_SERVICE_UI_THREAD,
                                  sizeof(executable_memory),
                                  &executable_memory,
                                  context};
    return AX_OK;
  }
  if (id == AX_SERVICE_DISPLAY) {
    *result = (struct ax_service){
        sizeof(*result), id,       version, AX_SERVICE_EXPERIMENTAL | AX_SERVICE_UI_THREAD,
        sizeof(display), &display, context};
    return AX_OK;
  }
  *result = (struct ax_service){
      sizeof(*result),
      id,
      version,
      AX_SERVICE_EXPERIMENTAL | AX_SERVICE_UI_THREAD,
      id == AX_SERVICE_TEXT ? sizeof(ax_scoped_text) : sizeof(ax_scoped_graphics),
      id == AX_SERVICE_TEXT ? (const void*)&ax_scoped_text : (const void*)&ax_scoped_graphics,
      context};
  return AX_OK;
#else
  /* Default distributions do not advertise unaccepted original-font calls.
   * The explicit development build flag is recorded in the AXRT receipt. */
  return AX_E_UNAVAILABLE;
#endif
}
