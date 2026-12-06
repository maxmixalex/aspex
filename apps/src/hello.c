#include "aspex_sdk.h"
#include "aspex_text.h"

/* This application is linked independently of Bootstrap and Runtime. */
int main(void) {
  const struct ax_api* api = aspex_api();
  void* surface = api->managed_surface(api->context);
  if (!surface)
    return 1;

  for (ax_i32 y = 0; y < 127; ++y)
    api->line(surface, 0, y, 255, y, 0);
  api->line(surface, 26, 34, 229, 34, 7);
  api->line(surface, 26, 88, 229, 88, 7);
  api->line(surface, 26, 34, 26, 88, 7);
  api->line(surface, 229, 34, 229, 88, 7);
  aspex_draw_text(api, surface, 95, 49, "HELLO WORLD", 7);
  aspex_draw_text(api, surface, 74, 66, "NATIVE C ON HP 39GII", 7);
  aspex_draw_text(api, surface, 80, 108, "F6 OR ON TO SHELL", 7);

  for (;;) {
    ax_u32 key = api->key_wait(100);
    if (key == AX_KEY_F6 || key == AX_KEY_ON_C)
      break;
  }
  return api->managed_redraw(api->context) == AX_OK ? 0 : 2;
}
