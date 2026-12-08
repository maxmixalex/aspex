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
#endif
