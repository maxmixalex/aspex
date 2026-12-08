/* Exercise the actual private adapters without exposing a production test API.
 * The linker drops the unrelated service table and firmware bindings. */
#include "../src/stock19148.c"

void ax_fixture_graphics(void* surface, ax_i32 x, ax_i32 y, ax_u32 shade, ax_u32 kind) {
  if (!kind)
    graphics_pixel(surface, x, y, shade);
  else if (kind == 1)
    graphics_line(surface, x, y, x + 8, y, shade);
  else
    graphics_line(surface, x, y, x, y + 8, shade);
}
