#include "aspex_text.h"
#include "ax_catalog.h"
#include "internal.h"
#include "stock_profile.h"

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
static void* frame(const char* title) {
  void* screen = surface();
  if (!screen)
    return 0;
  const struct ax_api api = {.pixel = pixel};
  for (int32_t y = 0; y < 127; ++y)
    line(screen, 0, y, 255, y, y < 14 || y > 114 ? 7 : 0);
  if (title)
    aspex_draw_text(&api, screen, 5, 4, title, 0);
  return screen;
}
static void draw(int32_t status, int confirm) {
  void* screen = frame("ASPEX RECOVERY");
  if (!screen)
    return;
  const struct ax_api api = {.pixel = pixel};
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
static char* decimal(char* out, uint32_t value) {
  static const uint32_t places[] = {10000, 1000, 100, 10, 1};
  int started = 0;
  for (uint32_t i = 0; i < 5; ++i) {
    char digit = '0';
    while (value >= places[i]) {
      value -= places[i];
      ++digit;
    }
    if (digit != '0' || started || i == 4) {
      *out++ = digit;
      started = 1;
    }
  }
  return out;
}
/* Use the original firmware's UTF-16 renderer and fonts, as the Catalog does.
 * This foreground screen is outside a Runtime scope; it owns no font or file.
 */
static void update_text(void* screen, int32_t x, int32_t y, const uint16_t* text, int inverse) {
  uint32_t* words = screen;
  uint32_t child = words[6];
  words[6] = 0;
  uint32_t format = (inverse ? 0x0FE0C200u : 0x0FE0CE00u) + (256u - (uint32_t)x);
  ((int (*)(void*, const uint16_t*, int32_t, int32_t, uint32_t, uint32_t))AX_STOCK(DRAW_TEXT))(
      screen, text, x, y, format, 0);
  words[6] = child;
}
static void version(void* screen, int32_t y, const uint16_t* label, uint32_t value) {
  char number[16], *out = number;
  out = decimal(out, value >> 16);
  *out++ = '.';
  out = decimal(out, (value >> 8) & 255u);
  *out++ = '.';
  out = decimal(out, value & 255u);
  *out = 0;
  uint16_t text[40];
  uint32_t at = 0;
  while (*label && at + 1u < 40u)
    text[at++] = *label++;
  for (uint32_t i = 0; number[i] && at + 1u < 40u; ++i)
    text[at++] = (uint8_t)number[i];
  text[at] = 0;
  update_text(screen, 5, y, text, 0);
}
static int32_t offer_update(uint32_t current, uint32_t bundled) {
  const uint8_t* manager = ax_catalog_stock_manager();
  /* The original language field is shared by both verified firmware profiles.
   * Unsupported languages retain the English fallback used by Aspex. */
  int chinese = manager && *(const volatile uint32_t*)(manager + AX_STOCK(LANGUAGE_OFFSET)) == 2u;
  int confirm = 0;
  for (;;) {
    void* screen = frame(0);
    if (!screen)
      return AX_BOOT_E_STATE;
    update_text(screen, 5, 1, chinese ? u"Aspex 更新" : u"Aspex update", 1);
    update_text(screen, 5, 23,
                chinese ? (confirm ? u"确认更新？" : u"发现新版本")
                        : (confirm ? u"Update now?" : u"An update is available"),
                0);
    version(screen, 42, chinese ? u"当前版本：" : u"Current: ", current);
    version(screen, 59, chinese ? u"新版本：" : u"New: ", bundled);
    update_text(screen, 5, 79, chinese ? u"您的文件会保留。" : u"Your files will be kept.", 0);
    update_text(screen, 5, 96,
                chinese ? u"以后仍可恢复上一版本。" : u"You can restore the previous version.", 0);
    update_text(screen, 5, 115,
                chinese ? (confirm ? u"确认" : u"更新") : (confirm ? u"Confirm" : u"Update"), 1);
    update_text(screen, chinese ? 170 : 150, 115, chinese ? u"保留当前" : u"Keep current", 1);
    uint32_t key;
    do {
      key = ((uint32_t (*)(uint32_t))AX_STOCK(KEY_WAIT))(20);
    } while (key == AX_KEY_NONE || key == AX_KEY_INTERNAL);
    if (key == AX_KEY_F6 || key == AX_KEY_ON_C)
      return AX_BOOT_OK;
    if (key == AX_KEY_F1) {
      if (confirm) {
        uint32_t installed;
        return ax_boot_restore_builtin(&installed);
      }
      confirm = 1;
    }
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
    ax_catalog_message("Aspex entry conflicts with existing data.\nRename the "
                       "original Aspex object.",
                       status);
    return;
  }
  uint32_t current, bundled;
  status = ax_boot_bundled_update(&current, &bundled);
  if (status == 1)
    status = offer_update(current, bundled);
  if (!status)
    status = enter();
  if (status == AX_BOOT_E_ABSENT || status == AX_BOOT_E_VERSION) {
    /* The bundled platform installs its Runtime in one transaction on first
     * use. Older Runtime banks and all application/user data remain available.
     */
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
