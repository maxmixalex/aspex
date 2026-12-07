#include "system_services.h"

ax_status ax_system_query(void* context, ax_u32 id, ax_u32 version, struct ax_service* result) {
  if (!result || result->size < sizeof(*result) || !id || !version)
    return AX_E_ARGUMENT;
  if (!ax_resource_scope(context))
    return AX_E_HANDLE;
  if (id != AX_SERVICE_TEXT && id != AX_SERVICE_GRAPHICS)
    return AX_E_UNAVAILABLE;
  if (version != 1u)
    return AX_E_ABI;
#ifdef ASPEX_EXPERIMENTAL_SERVICES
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
