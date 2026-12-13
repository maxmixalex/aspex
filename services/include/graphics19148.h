#ifndef ASPEX_GRAPHICS19148_H
#define ASPEX_GRAPHICS19148_H
#include "graphics_services.h"

/* Runtime-internal trusted borrowing boundary. The broker establishes that
 * prefix points to accessible original surface words and that pixels/bytes
 * describe the owned-by-OS G0 allocation before returning AX_OK. The batch
 * service's shape checks cannot establish native pointer readability. The
 * original Runtime broker admits only the profiled ordinary G0 constructor's
 * fixed backing span and foreground lifetime; generic/resize surfaces are not
 * supported. Owned test fixtures may relocate these objects through a broker.
 * The broker keeps both spans stable until release, on the original UI thread.
 * The batch service never fetches an unchecked G0 global or follows
 * parent/child links.
 * prefix[4] must match pixels and ordinary G0 geometry/vtable must match.
 * A successful borrow is paired with exactly one release, including rejection
 * of an invalid layout. Release occurs after restoration of prefix[6]. */
struct ax_graphics19148_lease {
  volatile ax_u32* prefix;
  ax_u32 prefix_bytes;
  ax_u8* pixels;
  ax_u32 pixel_bytes;
  void* token;
};
struct ax_graphics19148_broker {
  ax_u32 size;
  ax_status (*borrow)(void* broker_context, struct ax_service_scope*,
                      struct ax_graphics19148_lease*);
  ax_status (*release)(void* broker_context, struct ax_service_scope*,
                       const struct ax_graphics19148_lease*);
};
ax_status ax_graphics19148_validate(const struct ax_graphics19148_lease*);
ax_status ax_graphics19148_transfer(const struct ax_graphics19148_lease*,
                                    const struct ax_graphics_image*,
                                    const struct ax_graphics_region*);
#endif
