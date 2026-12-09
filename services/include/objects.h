#ifndef ASPEX_INTERNAL_ORIGINAL_OBJECTS_H
#define ASPEX_INTERNAL_ORIGINAL_OBJECTS_H
#include "stock_services.h"
#include "aspex_objects.h"
/* The original adapter owns address interpretation. This read-only boundary
 * also lets host contracts use disjoint synthetic address regions. */
struct ax_object_backend {
  ax_status (*root)(ax_u32 ordinal, ax_u32* address);
  ax_status (*read)(ax_u32 address, void* output, ax_u32 bytes);
};
extern const struct ax_object_backend ax_stock_objects;
ax_status ax_objects_query(void*, struct ax_service*);
ax_status ax_objects_backing_query(void*, struct ax_service*);
/* Private fixed-root identity, retained only by a larger read-only file owner. */
struct ax_object_identity {
  ax_u32 root, address, header;
};
ax_status ax_objects_identity_check(const struct ax_object_identity*);
ax_i32 ax_resource_object_open(struct ax_service_scope*, const struct ax_object_identity*,
                               ax_u32* bytes);
#endif
