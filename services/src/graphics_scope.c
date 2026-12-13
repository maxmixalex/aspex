#include "system_services.h"
#include "graphics19148.h"
#include "stock_profile.h"
#include <stdint.h>

void* ax_services_graphics_surface(void* context) {
  struct ax_service_scope* scope = ax_resource_scope(context);
  if (!scope || scope->child_scopes || !scope->backend || !scope->backend->surface)
    return (void*)0;
  /* This pointer comes from the original foreground object's trusted lifetime,
   * never from an application request. The 144-byte G0 constructor establishes
   * the readable prefix. These checks do not validate arbitrary native memory. */
  ax_u32* surface = scope->surface ? scope->surface : scope->backend->surface();
  if (!surface || ((uintptr_t)surface & 3u) || surface[0] || surface[1] || surface[5] ||
      surface[2] != AX_STOCK(G0_WIDTH) || surface[3] != AX_STOCK(G0_HEIGHT) ||
      surface[4] != AX_STOCK(G0_PIXELS) || surface[9] != AX_STOCK(G0_STRIDE) ||
      surface[11] != AX_STOCK(G0_VTABLE))
    return (void*)0;
  scope->surface = surface;
  return surface;
}

static ax_status borrow(void* context, struct ax_service_scope* scope,
                        struct ax_graphics19148_lease* output) {
  if (context != scope || !ax_resource_scope(scope))
    return AX_E_HANDLE;
  ax_u32* surface = ax_services_graphics_surface(scope);
  if (!surface)
    return AX_E_UNAVAILABLE;
  *output = (struct ax_graphics19148_lease){surface, 48, (ax_u8*)AX_STOCK(G0_PIXELS),
                                            AX_STOCK(G0_STRIDE) * AX_STOCK(G0_HEIGHT), scope};
  return AX_OK;
}

static ax_status release(void* context, struct ax_service_scope* scope,
                         const struct ax_graphics19148_lease* lease) {
  return context == scope && ax_resource_scope(scope) && lease && lease->token == scope &&
                 lease->prefix == scope->surface
             ? AX_OK
             : AX_E_HANDLE;
}

static const struct ax_graphics19148_broker broker = {sizeof(broker), borrow, release};

static ax_status describe(void* context, struct ax_graphics_info* output) {
  struct ax_service_scope* scope = ax_resource_scope(context);
  if (!scope)
    return AX_E_HANDLE;
  struct ax_graphics_binding binding;
  ax_status status = ax_graphics_bind(&binding, scope, &broker, scope);
  if (status != AX_OK)
    return status;
  status = ax_graphics_services.describe(&binding, output);
  ax_graphics_unbind(&binding);
  return status;
}

static ax_status submit(void* context, const struct ax_graphics_blit* request) {
  struct ax_service_scope* scope = ax_resource_scope(context);
  if (!scope)
    return AX_E_HANDLE;
  struct ax_graphics_binding binding;
  ax_status status = ax_graphics_bind(&binding, scope, &broker, scope);
  if (status != AX_OK)
    return status;
  status = ax_graphics_services.submit(&binding, request);
  ax_graphics_unbind(&binding);
  return status;
}

const struct ax_graphics_api ax_scoped_graphics = {sizeof(struct ax_graphics_api),
                                                   AX_GRAPHICS_VERSION, describe, submit};
