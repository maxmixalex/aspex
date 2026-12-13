#ifndef ASPEX_GRAPHICS_SERVICES_H
#define ASPEX_GRAPHICS_SERVICES_H
#include "aspex_graphics_service.h"
#include "stock_services.h"

struct ax_graphics19148_broker;
/* Invocation-owned binding; only Runtime integration creates this context.
 * Invalidate it before the owner scope storage can be reused. */
struct ax_graphics_binding {
  struct ax_service_scope* scope;
  const struct ax_graphics19148_broker* broker;
  void* broker_context;
};
ax_status ax_graphics_bind(struct ax_graphics_binding*, struct ax_service_scope*,
                           const struct ax_graphics19148_broker*, void*);
void ax_graphics_unbind(struct ax_graphics_binding*);
extern const struct ax_graphics_api ax_graphics_services;
/* Internal checked transfer region after simultaneous source/destination clip. */
struct ax_graphics_region {
  ax_u32 source_x, source_y, destination_x, destination_y, width, height;
};
int ax_graphics_image_valid(const struct ax_graphics_image*);
#endif
