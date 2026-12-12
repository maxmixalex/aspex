#ifndef ASPEX_TEXT19148_H
#define ASPEX_TEXT19148_H
#include "text_services.h"

/* Exact immutable input image, or an owned synthetic image in host fixtures.
 * Addresses inside font records are virtual u32 addresses relative to base.
 * No extracted stock font bytes belong in the source tree or SDK package. */
struct ax_text19148_image {
  const ax_u8* data;
  ax_u32 base, bytes, font[2];
};
struct ax_text19148_context {
  struct ax_text_backend backend;
  struct ax_text19148_image image;
  ax_u32* surface;
  void (*stock_pixel)(void*, ax_i32, ax_i32, ax_u32);
  ax_u32 saved_child, active;
};

/* Private caller contract: surface is the original G0 borrowed from a trusted
 * invocation broker, known readable for 12 words and owning valid stock pixel
 * backing. Shape checks do NOT prove arbitrary pointers safe. The broker and
 * image outlive the whole synchronous call; use only on the original UI thread.
 * Software clipping preserves every surface field except a temporary child=0;
 * end restores that child on all completed draw paths. No default font, stock
 * text renderer, clip setter, manager lookup, allocator or OS task is called. */
ax_status ax_text19148_init(struct ax_text19148_context*, const struct ax_text19148_image*,
                            ax_u32* trusted_g0, void (*stock_pixel)(void*, ax_i32, ax_i32, ax_u32));
/* Only after the existing complete Rev 19148 image identity/profile gate.
 * Static/fixture validation alone does not authorize capability advertisement. */
ax_status ax_text19148_target(struct ax_text19148_context*, ax_u32* trusted_g0);
/* Internal opaque ARM callback boundary; not an application service. */
void ax_text19148_pixel(void* context, ax_i32 x, ax_i32 y, ax_u32 shade);
#endif
