/* SPDX-License-Identifier: MIT. Application-side packed graphics; no display mode changes. */
#include "aspex_display.h"
#include "aspex_sdk.h"
#include "ax_softgfx.h"
#include "ax_ui.h"

#define WIDTH 192u
#define HEIGHT 48u
#define SPRITE_WIDTH 32u
#define SPRITE_HEIGHT 24u
static uint8_t canvas_storage[WIDTH * HEIGHT / 2u];
static uint8_t sprite_storage[SPRITE_WIDTH * SPRITE_HEIGHT / 2u];
static uint8_t mask_storage[SPRITE_WIDTH * SPRITE_HEIGHT];
static uint8_t shades[WIDTH * HEIGHT];
static const enum axg_format mask_formats[] = {AXG_MONO1, AXG_GRAY2, AXG_GRAY4, AXG_GRAY8};
static const char* const mask_names[] = {"Mono1", "Gray2", "Gray4", "Gray8"};
static const uint8_t alphas[] = {64, 128, 192, 255};
static const char* const alpha_names[] = {"64/255", "128/255", "192/255", "255/255"};
struct demo_state {
  unsigned format, mask, alpha, key, dither;
  int32_t x, y;
};
static struct demo_state state = {1, 2, 3, 1, 0, 80, 12};

static int compose(void) {
  struct axg_image canvas = {canvas_storage,
                             sizeof(canvas_storage),
                             WIDTH / (state.format ? 2u : 4u),
                             WIDTH,
                             HEIGHT,
                             state.format ? AXG_GRAY4 : AXG_GRAY2};
  struct axg_image sprite = {sprite_storage, sizeof(sprite_storage), SPRITE_WIDTH / 2u,
                             SPRITE_WIDTH,   SPRITE_HEIGHT,          AXG_GRAY4};
  const unsigned per_byte[] = {8, 4, 2, 1};
  struct axg_image mask_image = {
      mask_storage, sizeof(mask_storage), SPRITE_WIDTH / per_byte[state.mask],
      SPRITE_WIDTH, SPRITE_HEIGHT,        mask_formats[state.mask]};
  for (unsigned x = 0; x < WIDTH; ++x)
    if (axg_fill(&canvas, (struct axg_rect){(int32_t)x, 0, 1, HEIGHT},
                 (uint8_t)(x * 255u / (WIDTH - 1u))))
      return 1;
  for (unsigned y = 0; y < SPRITE_HEIGHT; ++y)
    for (unsigned x = 0; x < SPRITE_WIDTH; ++x) {
      int dx = (int)x - 16, dy = (int)y - 12;
      uint8_t shade = dx * dx + dy * dy < 144 ? (uint8_t)(255u - x * 255u / 31u) : 0;
      if (axg_pixel(&sprite, (int32_t)x, (int32_t)y, shade) ||
          axg_pixel(&mask_image, (int32_t)x, (int32_t)y, (uint8_t)(x * 255u / 31u)))
        return 1;
    }
  struct axg_rect clip = {4, 4, WIDTH - 8u, HEIGHT - 8u};
  const struct axg_rect border[] = {{3, 3, WIDTH - 6u, 1},
                                    {3, HEIGHT - 4, WIDTH - 6u, 1},
                                    {3, 3, 1, HEIGHT - 6u},
                                    {WIDTH - 4, 3, 1, HEIGHT - 6u}};
  for (unsigned i = 0; i < 4u; ++i)
    if (axg_fill(&canvas, border[i], 255))
      return 1;
  struct axg_blend blend = {alphas[state.alpha], 0, (int)state.key};
  struct axg_mask mask = {&mask_image, 0, 0};
  if (axg_blit_masked(&canvas, state.x, state.y, &sprite,
                      (struct axg_rect){0, 0, SPRITE_WIDTH, SPRITE_HEIGHT}, &clip, &blend, &mask))
    return 1;
  return axg_export_shades(&canvas, shades, sizeof(shades), WIDTH, 7, (int)state.dither) != AXG_OK;
}
static void draw(struct axui* ui) {
  axui_begin(ui, axui_label(ui, "Packed graphics", "打包图形"));
  axui_section(ui, 15,
               state.format
                   ? axui_label(ui, "Gray4 canvas / Gray4 sprite", "Gray4 画布 / Gray4 图块")
                   : axui_label(ui, "Gray2 canvas / Gray4 sprite", "Gray2 画布 / Gray4 图块"));
  for (unsigned y = 0; y < HEIGHT; ++y) {
    unsigned begin = 0;
    while (begin < WIDTH) {
      unsigned end = begin + 1u;
      uint8_t shade = shades[y * WIDTH + begin];
      while (end < WIDTH && shades[y * WIDTH + end] == shade)
        ++end;
      ui->api->line(ui->surface, 32 + (int32_t)begin, 31 + (int32_t)y, 31 + (int32_t)end,
                    31 + (int32_t)y, shade);
      begin = end;
    }
  }
  axui_row(ui, 84, axui_label(ui, "Coverage mask", "覆盖遮罩"), mask_names[state.mask], 0);
  axui_row(ui, 98, axui_label(ui, "Alpha / key / dither", "透明度 / 色键 / 抖动"),
           alpha_names[state.alpha], 0);
  const char* labels[6] = {
      axui_label(ui, "Format", "格式"),
      axui_label(ui, "Mask", "遮罩"),
      axui_label(ui, "Alpha", "透明度"),
      state.key ? axui_label(ui, "Key:on", "色键开") : axui_label(ui, "Key:off", "色键关"),
      state.dither ? axui_label(ui, "Dth:on", "抖动开") : axui_label(ui, "Dth:off", "抖动关"),
      axui_label(ui, "Exit", "退出")};
  axui_softkeys(ui, labels);
}
int main(void) {
  const struct ax_api* api = aspex_api();
  if (!api || !api->managed_surface || !api->managed_redraw || !api->key_wait)
    return 1;
  void* surface = api->managed_surface(api->context);
  if (!surface)
    return 1;
  struct axui ui;
  int result = axui_init(&ui, api, surface) != AX_OK;
  while (!result) {
    result = compose();
    if (result)
      break;
    draw(&ui);
    if (ui.status) {
      result = 2;
      break;
    }
    ax_status status = aspex_display_present(api);
    if (status != AX_OK && status != AX_E_UNAVAILABLE) {
      result = 2;
      break;
    }
    ax_u32 key;
    do {
      key = api->key_wait(100);
    } while (key == AX_KEY_NONE || key == AX_KEY_INTERNAL);
    if (key == AX_KEY_F6 || key == AX_KEY_ON_C)
      break;
    if (key == AX_KEY_F1)
      state.format ^= 1u;
    else if (key == AX_KEY_F2)
      state.mask = (state.mask + 1u) % 4u;
    else if (key == AX_KEY_F3)
      state.alpha = (state.alpha + 1u) % 4u;
    else if (key == AX_KEY_F4)
      state.key ^= 1u;
    else if (key == AX_KEY_F5)
      state.dither ^= 1u;
    else if (key == AX_KEY_LEFT && state.x > -16)
      state.x -= 4;
    else if (key == AX_KEY_RIGHT && state.x < (int32_t)WIDTH - 16)
      state.x += 4;
    else if (key == AX_KEY_UP && state.y > -12)
      state.y -= 4;
    else if (key == AX_KEY_DOWN && state.y < (int32_t)HEIGHT - 12)
      state.y += 4;
  }
  return api->managed_redraw(api->context) ? 2 : result;
}
