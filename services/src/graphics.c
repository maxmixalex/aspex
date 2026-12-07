#include "graphics19148.h"
#include <limits.h>
#include <stdint.h>

static struct ax_graphics_binding* binding(void* context) {
  struct ax_graphics_binding* b = context;
  if (!b || !ax_resource_scope(b->scope) || !b->broker || b->broker->size < sizeof(*b->broker) ||
      !b->broker->borrow || !b->broker->release)
    return (void*)0;
  return b;
}
ax_status ax_graphics_bind(struct ax_graphics_binding* b, struct ax_service_scope* scope,
                           const struct ax_graphics19148_broker* broker, void* context) {
  if (!b || !ax_resource_scope(scope) || !broker || broker->size < sizeof(*broker) ||
      !broker->borrow || !broker->release)
    return AX_E_ARGUMENT;
  b->scope = scope;
  b->broker = broker;
  b->broker_context = context;
  return AX_OK;
}
void ax_graphics_unbind(struct ax_graphics_binding* b) {
  if (b) {
    b->scope = (void*)0;
    b->broker = (void*)0;
    b->broker_context = (void*)0;
  }
}
static ax_status finish(struct ax_graphics_binding* b, const struct ax_graphics19148_lease* lease,
                        ax_status status) {
  ax_status released = b->broker->release(b->broker_context, b->scope, lease);
  return status != AX_OK ? status : released;
}
static int output_alias(const struct ax_graphics_info* info,
                        const struct ax_graphics19148_lease* lease) {
  uintptr_t out = (uintptr_t)info, prefix = (uintptr_t)lease->prefix,
            pixels = (uintptr_t)lease->pixels;
  if (out > UINTPTR_MAX - sizeof(*info))
    return 1;
  return (out < prefix + lease->prefix_bytes && prefix < out + sizeof(*info)) ||
         (out < pixels + lease->pixel_bytes && pixels < out + sizeof(*info));
}
static ax_status describe(void* context, struct ax_graphics_info* info) {
  struct ax_graphics_binding* b = binding(context);
  if (!b)
    return AX_E_UNAVAILABLE;
  if (!info || info->size < sizeof(*info))
    return AX_E_ARGUMENT;
  if (b->scope->child_scopes)
    return AX_E_BUSY;
  struct ax_graphics19148_lease lease = {0};
  ax_status result = b->broker->borrow(b->broker_context, b->scope, &lease);
  if (result != AX_OK)
    return result;
  result = ax_graphics19148_validate(&lease);
  if (result == AX_OK && output_alias(info, &lease))
    result = AX_E_ARGUMENT;
  result = finish(b, &lease, result);
  if (result == AX_OK) {
    struct ax_graphics_info value = {sizeof(value),
                                     AX_GRAPHICS_VERSION,
                                     256,
                                     127,
                                     AX_GRAPHICS_FORMAT_GRAY8 | AX_GRAPHICS_FORMAT_MONO1,
                                     AX_GRAPHICS_MAPPING_STOCK_332,
                                     7,
                                     3,
                                     {3, 3, 2}};
    *info = value;
  }
  return result;
}
int ax_graphics_image_valid(const struct ax_graphics_image* im) {
  if (!im || !im->pixels || !im->width || !im->height || im->width > INT32_MAX ||
      im->height > INT32_MAX ||
      (im->format != AX_GRAPHICS_GRAY8 && im->format != AX_GRAPHICS_MONO1_MSB))
    return 0;
  ax_u32 row = im->format == AX_GRAPHICS_GRAY8 ? im->width : (im->width + 7u) / 8u;
  uint64_t extent = (uint64_t)(im->height - 1u) * im->stride + row;
  return im->stride >= row && extent <= im->bytes &&
         im->bytes <= UINTPTR_MAX - (uintptr_t)im->pixels;
}
static int64_t maximum(int64_t a, int64_t b) {
  return a > b ? a : b;
}
static int64_t minimum(int64_t a, int64_t b) {
  return a < b ? a : b;
}
static ax_status submit(void* context, const struct ax_graphics_blit* request) {
  struct ax_graphics_binding* b = binding(context);
  if (!b)
    return AX_E_UNAVAILABLE;
  if (!request || request->size < sizeof(*request))
    return AX_E_ARGUMENT;
  /* Keep descriptors stable even if a caller placed one over the destination.
   * The source byte span itself is separately checked against both OS spans. */
  struct ax_graphics_blit r = *request;
  if (r.flags || !ax_graphics_image_valid(&r.image))
    return AX_E_ARGUMENT;
  if (b->scope->child_scopes)
    return AX_E_BUSY;
  int64_t x0 = maximum(0, maximum(-(int64_t)r.source.x, -(int64_t)r.destination_x));
  int64_t y0 = maximum(0, maximum(-(int64_t)r.source.y, -(int64_t)r.destination_y));
  int64_t x1 = minimum(
      r.source.width, minimum((int64_t)r.image.width - r.source.x, 256 - (int64_t)r.destination_x));
  int64_t y1 = minimum(r.source.height, minimum((int64_t)r.image.height - r.source.y,
                                                127 - (int64_t)r.destination_y));
  if (x0 >= x1 || y0 >= y1)
    return AX_OK;
  struct ax_graphics_region region = {
      (ax_u32)(r.source.x + x0),      (ax_u32)(r.source.y + y0), (ax_u32)(r.destination_x + x0),
      (ax_u32)(r.destination_y + y0), (ax_u32)(x1 - x0),         (ax_u32)(y1 - y0)};
  struct ax_graphics19148_lease lease = {0};
  ax_status result = b->broker->borrow(b->broker_context, b->scope, &lease);
  if (result != AX_OK)
    return result;
  result = ax_graphics19148_transfer(&lease, &r.image, &region);
  return finish(b, &lease, result);
}
const struct ax_graphics_api ax_graphics_services = {sizeof(struct ax_graphics_api),
                                                     AX_GRAPHICS_VERSION, describe, submit};
