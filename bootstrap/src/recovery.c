#include "internal.h"
#include "ax_catalog.h"
#include "stock_profile.h"
#include "aspex_text.h"

static void pixel(void* surface, ax_i32 x, ax_i32 y, ax_u32 shade) {
  uint32_t* words = surface;
  uint32_t child = words[6];
  words[6] = 0;
  ((void (*)(void*, int32_t, int32_t, uint32_t))AX_STOCK(PIXEL))(surface, x, y, shade);
  words[6] = child;
}
static void line(void* surface, int32_t x1, int32_t y1, int32_t x2, int32_t y2, uint32_t shade) {
  uint32_t* words = surface;
  uint32_t child = words[6];
  words[6] = 0;
  ((void (*)(void*, int32_t, int32_t, int32_t, int32_t, uint32_t))AX_STOCK(LINE))(surface, x1, y1,
                                                                                  x2, y2, shade);
  words[6] = child;
}
static void* surface(void) {
  uint32_t* words = ax_catalog_stock_surface();
  return words && words[2] == AX_STOCK(G0_WIDTH) && words[3] == AX_STOCK(G0_HEIGHT) && words[4] &&
                 words[9] == AX_STOCK(G0_STRIDE) && words[11] == AX_STOCK(G0_VTABLE)
             ? words
             : 0;
}
static void draw(int32_t status, int confirm) {
  void* screen = surface();
  if (!screen)
    return;
  const struct ax_api api = {.pixel = pixel};
  for (int32_t y = 0; y < 127; ++y)
    line(screen, 0, y, 255, y, y < 14 || y > 114 ? 7 : 0);
  aspex_draw_text(&api, screen, 5, 4, "ASPEX RECOVERY", 0);
  if (confirm) {
    aspex_draw_text(&api, screen, 5, 28, "RESTORE BUNDLED RUNTIME?", 7);
    aspex_draw_text(&api, screen, 5, 45, "CURRENT FILES ARE RETAINED.", 7);
    aspex_draw_text(&api, screen, 5, 62, "F1 CONFIRMS. F6 CANCELS.", 7);
    aspex_draw_text(&api, screen, 5, 118, "RESTORE                        CANCEL", 0);
  } else {
    aspex_draw_text(&api, screen, 5, 24, "RUNTIME COULD NOT START.", 7);
    aspex_draw_text(&api, screen, 5, 42, "F1 RESTORE BUNDLED RUNTIME", 7);
    aspex_draw_text(&api, screen, 5, 56, "F2 RESTORE PREVIOUS RUNTIME", 7);
    aspex_draw_text(&api, screen, 5, 70, "F3 RETRY. F6 RETURN TO HP.", 7);
    char number[12];
    static const char hex[] = "0123456789ABCDEF";
    number[0] = '0';
    number[1] = 'X';
    for (uint32_t i = 0; i < 8; ++i)
      number[2 + i] = hex[((uint32_t)status >> (28 - 4 * i)) & 15u];
    number[10] = 0;
    aspex_draw_text(&api, screen, 5, 91, "STATUS", 7);
    aspex_draw_text(&api, screen, 55, 91, number, 7);
    aspex_draw_text(&api, screen, 5, 118, "RESTORE PREV  RETRY              EXIT", 0);
  }
}
static int32_t enter(void) {
  const struct ax_boot_request request = {AX_BOOT_SHELL, 0, 0, AX_PLATFORM_APP_ID, 0, 0, 0, 0};
  return (int32_t)ax_boot_dispatch(&request);
}
void ax_boot_open_shell(void) {
  void* manager = ax_catalog_stock_manager();
  if (!manager)
    return;
  int32_t status = ax_platform_entry_ensure();
  ((int (*)(void*, const void*))AX_STOCK(APP_RETURN_HOME))(manager, 0);
  if (status) {
    ax_catalog_message(
        "Aspex entry conflicts with existing data.\nRename the original Aspex object.", status);
    return;
  }
  status = enter();
  if (status == AX_BOOT_E_ABSENT || status == AX_BOOT_E_VERSION) {
    /* The bundled platform installs its Runtime in one transaction on first
     * use. Older Runtime banks and all application/user data remain available. */
    uint32_t version;
    int32_t installed = ax_boot_restore_builtin(&version);
    status = installed ? installed : enter();
  }
  int confirm = 0;
  while (status) {
#if defined(ASPEX_EXPERIMENTAL_HOME_INPUT)
    if (status == AX_BOOT_HOME_INPUT_CANCELLED) {
      ax_catalog_message("Home input changed.\nThe result was not inserted.", 0);
      break;
    }
#endif
    if (!surface()) {
      ax_catalog_message("Aspex could not start.", status);
      return;
    }
    draw(status, confirm);
    uint32_t key;
    do {
      key = ((uint32_t (*)(uint32_t))AX_STOCK(KEY_WAIT))(20);
    } while (key == AX_KEY_NONE || key == AX_KEY_INTERNAL);
    if (key == AX_KEY_F6 || key == AX_KEY_ON_C) {
      if (!confirm)
        break;
      confirm = 0;
    } else if (key == AX_KEY_F1) {
      if (!confirm)
        confirm = 1;
      else {
        uint32_t version;
        status = ax_boot_restore_builtin(&version);
        if (!status)
          status = enter();
        confirm = 0;
      }
    } else if (!confirm && key == AX_KEY_F2) {
      uint32_t version;
      status = ax_boot_rollback(&version);
      if (!status)
        status = enter();
    } else if (!confirm && key == AX_KEY_F3)
      status = enter();
  }
  void* screen = surface();
  if (screen)
    /* The editor can leave the original surface marked already painted.
     * Its normal conditional refresh then retains the Shell's pixels. The
     * original redraw service's second argument requests a full repaint. */
    ((void (*)(void*, uint32_t))AX_STOCK(REDRAW))(screen, 1);
}
