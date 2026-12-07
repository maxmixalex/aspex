#include "system_services.h"
#include "ax_transfer.h"

static const struct ax_transient_api transient = {sizeof(transient), ax_app_transient_open};
#ifdef ASPEX_EXPERIMENTAL_SERVICES
static const struct ax_display_api display = {sizeof(display), ax_services_display_present};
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
static const struct ax_system_information_api information = {
    sizeof(information), information_status, information_original_space};

ax_status ax_system_query(void* context, ax_u32 id, ax_u32 version, struct ax_service* result) {
  if (!result || result->size < sizeof(*result) || !id || !version)
    return AX_E_ARGUMENT;
  if (!ax_resource_scope(context))
    return AX_E_HANDLE;
  if (id != AX_SERVICE_TEXT && id != AX_SERVICE_GRAPHICS && id != AX_SERVICE_TRANSIENT_FILES &&
      id != AX_SERVICE_SYSTEM_INFORMATION && id != AX_SERVICE_DISPLAY)
    return AX_E_UNAVAILABLE;
  if (version != 1u)
    return AX_E_ABI;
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
