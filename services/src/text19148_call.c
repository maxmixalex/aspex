#include "text19148.h"
#include "lcd19148.h"

/* This callback may be the original Thumb pixel entry. Keep the call and
 * return in the opaque ARM adapter even when font decoding uses Thumb/LTO. */
void ax_text19148_pixel(void* opaque, ax_i32 x, ax_i32 y, ax_u32 shade) {
  struct ax_text19148_context* context = opaque;
  context->stock_pixel(context->surface, x, y, ax_lcd19148_shade(shade));
}
