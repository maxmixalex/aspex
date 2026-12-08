/* SPDX-License-Identifier: MIT */
#include "ax_ui.h"
#include "aspex_text.h"
#include "aspex_text_service.h"
#include <stddef.h>
#include <stdint.h>
#ifdef AX_API_V1_8_BYTES
#include "aspex_services.h"
#include "aspex_system_information_service.h"
#endif

static ax_u32 character(const char* value) {
  const ax_u8* p = (const ax_u8*)value;
  if (p[0] >= 0xc2u && p[0] <= 0xdfu && p[1] >= 0x80u && p[1] <= 0xbfu)
    return 2;
  if (p[0] >= 0xe0u && p[0] <= 0xefu && p[1] >= (p[0] == 0xe0u ? 0xa0u : 0x80u) &&
      p[1] <= (p[0] == 0xedu ? 0x9fu : 0xbfu) && p[2] >= 0x80u && p[2] <= 0xbfu)
    return 3;
  if (p[0] >= 0xf0u && p[0] <= 0xf4u && p[1] >= (p[0] == 0xf0u ? 0x90u : 0x80u) &&
      p[1] <= (p[0] == 0xf4u ? 0x8fu : 0xbfu) && p[2] >= 0x80u && p[2] <= 0xbfu && p[3] >= 0x80u &&
      p[3] <= 0xbfu)
    return 4;
  return 1;
}
static ax_u32 text_bytes(struct axui* ui, const char* value, ax_u32* scalars) {
  ax_u32 bytes = 0, count = 0;
  if (!value) {
    ui->status = AX_E_ARGUMENT;
    return 0;
  }
  while (value[bytes] && bytes < AX_TEXT_MAX_BYTES && count < AX_TEXT_MAX_SCALARS) {
    bytes += character(value + bytes);
    ++count;
  }
  if (bytes > AX_TEXT_MAX_BYTES || value[bytes]) {
    ui->status = AX_E_RANGE;
    return 0;
  }
  if (scalars)
    *scalars = count;
  return bytes;
}
static ax_u32 width(struct axui* ui, const char* value) {
  ax_u32 count = 0, bytes = text_bytes(ui, value, &count);
  if (ui->status)
    return 0;
  if (ui->text) {
    struct ax_text_style style = {sizeof(style), AX_TEXT_FONT_SMALL, 7, AX_TEXT_MISSING_QUESTION,
                                  0};
    struct ax_text_metrics result = {.size = sizeof(result)};
    ui->status = ui->text->measure(ui->text_context, value, bytes, &style, 0x7fffffffu, &result);
    if (!ui->status) {
      if (result.size < sizeof(result) || result.advance > 0x7fffffffu) {
        ui->status = AX_E_ABI;
        return 0;
      }
      return result.ink_right > (ax_i32)result.advance ? (ax_u32)result.ink_right : result.advance;
    }
    return 0;
  }
  return count ? count * 6u - 1u : 0;
}
ax_status axui_init(struct axui* ui, const struct ax_api* api, void* surface) {
  if (!ui || !api || !surface || api->magic != AX_API_MAGIC || api->major != 1 ||
      api->size < offsetof(struct ax_api, managed_redraw) + sizeof(api->managed_redraw) ||
      !api->line || !api->pixel)
    return AX_E_ARGUMENT;
  *ui = (struct axui){.api = api, .surface = surface, .line_height = 7, .language = AXUI_ENGLISH};
#ifdef AX_API_V1_8_BYTES
  struct ax_service service = {.size = sizeof(service)};
  if (aspex_query_service(api, AX_SERVICE_TEXT, AX_TEXT_VERSION, &service) ||
      service.size < sizeof(service) || service.id != AX_SERVICE_TEXT ||
      service.version != AX_TEXT_VERSION || !service.table || !service.context ||
      service.table_bytes < offsetof(struct ax_text_service, draw) + sizeof(ui->text->draw) ||
      !(service.flags & AX_SERVICE_UI_THREAD) ||
      (service.flags & ~(AX_SERVICE_UI_THREAD | AX_SERVICE_EXPERIMENTAL)))
    return AX_OK;
  const struct ax_text_service* text = service.table;
  if (text->size < offsetof(struct ax_text_service, draw) + sizeof(text->draw) ||
      text->version != AX_TEXT_VERSION || !text->font_info || !text->measure || !text->draw)
    return AX_OK;
  struct ax_text_font_info font = {.size = sizeof(font)};
  if (text->font_info(service.context, AX_TEXT_FONT_SMALL, &font) || font.size < sizeof(font) ||
      font.font != AX_TEXT_FONT_SMALL || font.line_height < 8u || font.line_height > 12u)
    return AX_OK;
  ui->text = text;
  ui->text_context = service.context;
  ui->line_height = font.line_height;
  if (service.table_bytes >= sizeof(*text) && text->size >= sizeof(*text) &&
      text->current_language) {
    struct ax_text_language_info language = {.size = sizeof(language)};
    if (!text->current_language(service.context, &language) && language.size >= sizeof(language) &&
        language.tag[0] == 'z' && language.tag[1] == 'h')
      ui->language = AXUI_CHINESE;
  }
  service = (struct ax_service){.size = sizeof(service)};
  if (!aspex_query_service(api, AX_SERVICE_SYSTEM_INFORMATION, 1, &service) &&
      service.size >= sizeof(service) && service.id == AX_SERVICE_SYSTEM_INFORMATION &&
      service.version == 1 && service.flags == AX_SERVICE_UI_THREAD && service.table &&
      service.context && service.table_bytes >= sizeof(struct ax_system_information_api)) {
    const struct ax_system_information_api* information = service.table;
    if (information->size >= sizeof(*information) && information->ui_language) {
      ax_u32 language = 0;
      if (!information->ui_language(service.context, &language)) {
        if (language == AX_UI_LANGUAGE_ENGLISH)
          ui->language = AXUI_ENGLISH;
        else if (language == AX_UI_LANGUAGE_CHINESE)
          ui->language = AXUI_CHINESE;
      }
    }
  }
#endif
  return AX_OK;
}
const char* axui_label(const struct axui* ui, const char* english, const char* chinese) {
  return ui && ui->text && ui->language == AXUI_CHINESE ? chinese : english;
}
void axui_fill(struct axui* ui, ax_i32 x, ax_i32 y, ax_u32 w, ax_u32 h, ax_u32 shade) {
  if (!ui || !ui->api || !ui->surface || ui->status || !w || !h || shade > 7u)
    return;
  int64_t right = (int64_t)x + w, bottom = (int64_t)y + h;
  if (x < 0)
    x = 0;
  if (y < 0)
    y = 0;
  if (right > 256)
    right = 256;
  if (bottom > 127)
    bottom = 127;
  if (x >= right)
    return;
  for (; y < bottom; ++y)
    ui->api->line(ui->surface, x, y, (ax_i32)right - 1, y, shade);
}
void axui_text(struct axui* ui, ax_i32 x, ax_i32 y, ax_u32 w, const char* value, ax_u32 shade) {
  if (!ui || ui->status || !ui->api || !ui->surface || !w || x < 0 || y < 0 || x >= 256 ||
      y >= 127 || shade > 7u)
    return;
  ax_u32 bytes = text_bytes(ui, value, 0);
  if (ui->status)
    return;
  if (w > 256u - (ax_u32)x)
    w = 256u - (ax_u32)x;
  if (ui->text) {
    struct ax_text_style style = {sizeof(style), AX_TEXT_FONT_SMALL, shade,
                                  AX_TEXT_MISSING_QUESTION, AX_TEXT_ELLIPSIS};
    ax_u32 height = ui->line_height;
    if (height > 127u - (ax_u32)y)
      height = 127u - (ax_u32)y;
    struct ax_text_rect rect = {sizeof(rect), x, y, w, height};
    struct ax_text_metrics result = {.size = sizeof(result)};
    ui->status = ui->text->draw(ui->text_context, value, bytes, &style, &rect, &result);
  } else {
    char clipped[44];
    ax_u32 used = 0, limit = (w + 1u) / 6u;
    while (*value && used < limit) {
      ax_u8 c = (ax_u8)*value;
      clipped[used++] = c >= 32u && c < 127u ? (char)c : '?';
      value += character(value);
    }
    if (*value && used >= 3u)
      clipped[used - 1u] = clipped[used - 2u] = clipped[used - 3u] = '.';
    clipped[used] = 0;
    aspex_draw_text(ui->api, ui->surface, x, y, clipped, shade);
  }
}
void axui_header(struct axui* ui, const char* title) {
  axui_fill(ui, 0, 0, 256, 12, 7);
  axui_text(ui, 4, ui && ui->text ? 0 : 2, 248, title, 0);
}
void axui_begin(struct axui* ui, const char* title) {
  axui_fill(ui, 0, 0, 256, 127, 0);
  axui_header(ui, title);
}
void axui_section(struct axui* ui, ax_i32 y, const char* label) {
  axui_fill(ui, 0, y, 256, 12, AX_LCD_LIGHT);
  axui_text(ui, 4, y, 248, label, AX_LCD_BLACK);
}
void axui_row(struct axui* ui, ax_i32 y, const char* label, const char* value, int selected) {
  if (!ui || ui->status || y < 0 || y >= 127)
    return;
  ax_u32 value_width = width(ui, value);
  if (value_width > 118u)
    value_width = 118u;
  axui_fill(ui, 1, y - 1, 254, 14, selected ? AX_LCD_DARK : AX_LCD_WHITE);
  ax_u32 shade = selected ? 0u : 7u;
  axui_text(ui, 5, y, 242u - value_width, label, shade);
  axui_text(ui, 250 - (ax_i32)value_width, y, value_width, value, shade);
}
void axui_progress(struct axui* ui, ax_i32 y, ax_u32 done, ax_u32 total) {
  if (y < 0 || y >= 127)
    return;
  axui_fill(ui, 5, y, 246, 8, AX_LCD_DARK);
  axui_fill(ui, 6, y + 1, 244, 6, 0);
  if (!total)
    return;
  if (done > total)
    done = total;
  ax_u32 remainder = 0, amount = 0;
  for (ax_u32 i = 0; i < 242u; ++i) {
    if (remainder >= total - done) {
      remainder -= total - done;
      ++amount;
    } else
      remainder += done;
  }
  axui_fill(ui, 7, y + 2, amount, 4, AX_LCD_DARK);
}
void axui_softkeys(struct axui* ui, const char* const labels[6]) {
  if (!ui || ui->status || !labels)
    return;
  axui_fill(ui, 0, 114, 256, 1, 7);
  for (ax_u32 i = 0; i < 6u; ++i) {
    if (!labels[i] || !*labels[i])
      continue;
    ax_i32 x = (ax_i32)(i * 256u / 6u), end = (ax_i32)((i + 1u) * 256u / 6u);
    ax_u32 label_width = width(ui, labels[i]), room = (ax_u32)(end - x - 2);
    if (label_width > room)
      label_width = room;
    axui_fill(ui, x + 1, 115, room, 12, 7);
    axui_text(ui, x + (end - x - (ax_i32)label_width) / 2, ui->text ? 115 : 118, label_width,
              labels[i], 0);
  }
}
