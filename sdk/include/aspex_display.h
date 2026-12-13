#ifndef ASPEX_SDK_DISPLAY_H
#define ASPEX_SDK_DISPLAY_H
#include "aspex_services.h"

/* Optional foreground display service. Unlike the legacy redraw functions,
 * present requests transfer of the current ordinary G0 pixels without asking
 * the original UI to repaint its view. It retains the managed surface lease.
 * AX_OK means the original request returned, not that LCD/DMA completed. The
 * caller must finish drawing before this call and keep the invocation alive.
 * No alternate framebuffer, display mode, cadence or physical gray level is
 * selected. The original active refresh configuration is preserved. */
#define AX_DISPLAY_VERSION 1u
struct ax_display_api {
  ax_u32 size;
  ax_status (*present)(void* context);
};

/* ABI 1.7 callers can opt in and handle unavailable on older Runtimes. Do not
 * substitute redraw on failure: redraw restores the original UI. */
static inline ax_status aspex_display_present(const struct ax_api* api) {
  struct ax_service service = {sizeof(struct ax_service), 0, 0, 0, 0, 0, 0};
  ax_status status = aspex_query_service(api, AX_SERVICE_DISPLAY, AX_DISPLAY_VERSION, &service);
  if (status)
    return status;
  if (service.size < sizeof(service) || service.id != AX_SERVICE_DISPLAY ||
      service.version != AX_DISPLAY_VERSION || !(service.flags & AX_SERVICE_UI_THREAD) ||
      (service.flags & ~(AX_SERVICE_UI_THREAD | AX_SERVICE_EXPERIMENTAL)) ||
      service.table_bytes < sizeof(struct ax_display_api) || !service.table || !service.context)
    return AX_E_ABI;
  const struct ax_display_api* display = (const struct ax_display_api*)service.table;
  if (display->size < sizeof(*display) || !display->present)
    return AX_E_ABI;
  return display->present(service.context);
}
#endif
