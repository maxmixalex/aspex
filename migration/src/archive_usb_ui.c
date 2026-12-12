/* SPDX-License-Identifier: MIT. No original font calls during USB ownership. */
#include "ax_archive_usb_ui.h"
#include "aspex_display.h"
#include "aspex_lcd.h"
#include "aspex_text.h"
#include "aspex_unicode.h"
#include "ax_ui.h"
#include "ax_decimal.h"

enum label {
  TITLE,
  CONNECTED,
  CONNECT,
  ERROR,
  DIRTY,
  EJECT,
  READ,
  WRITTEN,
  EXIT,
  RESUME,
  STOP,
  DISCONNECTED,
  CONFIRM,
  UNSAVED,
  CHECK,
  FINISH,
  KEEP_ON,
  LABEL_COUNT
};
static const char* const labels[LABEL_COUNT][2] = {
    {"USB backup transfer", "USB 备份传输"},
    {"USB connected", "USB 已连接"},
    {"Connect the USB cable", "请连接 USB 数据线"},
    {"Transfer error - check the computer", "传输异常，请检查电脑"},
    {"Repair the disk on the computer", "请在电脑上修复磁盘"},
    {"Eject the disk when finished", "完成后请在电脑上弹出磁盘"},
    {"Read (KiB)", "已读取 (KiB)"},
    {"Written (KiB)", "已写入 (KiB)"},
    {"Exit", "退出"},
    {"Resume", "继续"},
    {"Stop", "停止"},
    {"USB disconnected", "USB 已断开"},
    {"Stop before ejecting the disk?", "未弹出磁盘，要停止吗？"},
    {"Unfinished files may be lost.", "未完成的文件可能丢失。"},
    {"The disk will need checking.", "重新连接后需检查磁盘。"},
    {"Finishing the transfer...", "正在结束传输…"},
    {"Keep the calculator switched on.", "请保持计算器开启。"},
};

static const char* label(const struct ax_archive_usb_ui* ui, enum label id) {
  return labels[id][ui->language == AXUI_CHINESE];
}
static ax_u32 length(const char* text) {
  ax_u32 bytes = 0;
  while (text[bytes])
    ++bytes;
  return bytes;
}
static const struct ax_archive_usb_glyph* find(const struct ax_archive_usb_ui* ui, ax_u32 scalar) {
  for (ax_u32 i = 0; i < ui->count; ++i)
    if (ui->glyphs[i].scalar == scalar)
      return &ui->glyphs[i];
  return 0;
}
static ax_status cache_text(struct ax_archive_usb_ui* ui, const struct ax_text_backend* source,
                            const char* text, ax_u32 room) {
  ax_u32 bytes = length(text), at = 0, advance = 0;
  while (at < bytes) {
    ax_u32 scalar, used;
    ax_status status = aspex_utf8_decode(text + at, bytes - at, &scalar, &used);
    if (status)
      return status;
    at += used;
    const struct ax_archive_usb_glyph* cached = find(ui, scalar);
    if (!cached) {
      if (ui->count == AX_ARCHIVE_USB_GLYPHS)
        return AX_E_RESOURCE;
      struct ax_text_glyph glyph;
      status = source->glyph(source->context, AX_TEXT_FONT_SMALL, scalar, &glyph);
      if (status)
        return status;
      ax_u32 required = (glyph.width * glyph.height + 7u) / 8u;
      if (glyph.width > 16u || glyph.height > 12u || glyph.advance > 16u || glyph.left < -2 ||
          glyph.left > 16 || glyph.top < 0 || (ax_u32)glyph.top + glyph.height > ui->line_height ||
          required > 24u || glyph.bytes < required || (required && !glyph.bits))
        return AX_E_FIRMWARE;
      struct ax_archive_usb_glyph* out = &ui->glyphs[ui->count++];
      *out = (struct ax_archive_usb_glyph){.scalar = scalar,
                                           .width = (ax_u8)glyph.width,
                                           .height = (ax_u8)glyph.height,
                                           .advance = (ax_u8)glyph.advance,
                                           .left = (signed char)glyph.left,
                                           .top = (signed char)glyph.top};
      for (ax_u32 i = 0; i < required; ++i)
        out->bits[i] = glyph.bits[i];
      cached = out;
    }
    ax_i32 right = (ax_i32)advance + cached->left + cached->width;
    advance += cached->advance;
    if (right > (ax_i32)room || advance > room)
      return AX_E_RANGE;
  }
  return AX_OK;
}
ax_status ax_archive_usb_prepare(struct ax_archive_usb_ui* ui, const struct ax_api* api,
                                 void* surface, ax_u32 language,
                                 const struct ax_text_backend* source) {
  if (!ui || !api || !surface || !api->pixel || !api->line ||
      (language != AXUI_ENGLISH && language != AXUI_CHINESE))
    return AX_E_ARGUMENT;
  *ui = (struct ax_archive_usb_ui){
      .api = api, .surface = surface, .language = language, .line_height = 7};
  ax_status status = AX_E_UNAVAILABLE;
  if (source && source->font_info && source->glyph) {
    struct ax_text_font_info font = {.size = sizeof(font)};
    status = source->font_info(source->context, AX_TEXT_FONT_SMALL, &font);
    if (!status && (font.size < sizeof(font) || font.font != AX_TEXT_FONT_SMALL ||
                    font.line_height < 8u || font.line_height > 12u))
      status = AX_E_FIRMWARE;
    if (!status)
      ui->line_height = font.line_height;
    for (ax_u32 i = 0; !status && i < LABEL_COUNT; ++i)
      status = cache_text(ui, source, label(ui, (enum label)i),
                          i == EXIT || i == RESUME || i == STOP ? 40u
                          : i == READ || i == WRITTEN           ? 104u
                                                                : 232u);
    if (!status)
      status = cache_text(ui, source, "0123456789", 160);
    for (ax_u32 digit = '0'; !status && digit <= '9'; ++digit) {
      const struct ax_archive_usb_glyph* glyph = find(ui, digit);
      if (!glyph || glyph->advance > 10u || glyph->left + glyph->width > 10)
        status = AX_E_RANGE;
    }
  }
  if (status) {
    ui->language = AXUI_ENGLISH;
    ui->line_height = 7;
    ui->count = 0;
  }
  /* Borrow only the resident display request; font/query APIs are never used
   * by draw(). Absence preserves the original automatic G0 refresh. */
  struct ax_service service = {.size = sizeof(service)};
  if (!aspex_query_service(api, AX_SERVICE_DISPLAY, AX_DISPLAY_VERSION, &service) &&
      service.size >= sizeof(service) && service.id == AX_SERVICE_DISPLAY &&
      service.version == AX_DISPLAY_VERSION && (service.flags & AX_SERVICE_UI_THREAD) &&
      !(service.flags & ~(AX_SERVICE_UI_THREAD | AX_SERVICE_EXPERIMENTAL)) &&
      service.table_bytes >= sizeof(struct ax_display_api) && service.table && service.context) {
    const struct ax_display_api* display = service.table;
    if (display->size >= sizeof(*display) && display->present) {
      ui->present = display->present;
      ui->display_context = service.context;
    }
  }
  ui->prepared = 1;
  return AX_OK;
}
static void fill(struct ax_archive_usb_ui* ui, ax_i32 x, ax_i32 y, ax_i32 width, ax_i32 height,
                 ax_u32 shade) {
  for (ax_i32 row = 0; row < height; ++row)
    ui->api->line(ui->surface, x, y + row, x + width - 1, y + row, shade);
}
static ax_u32 text_width(const struct ax_archive_usb_ui* ui, const char* text) {
  if (!ui->count)
    return length(text) * 6u - 1u;
  ax_u32 bytes = length(text), at = 0, advance = 0, right = 0;
  while (at < bytes) {
    ax_u32 scalar, used;
    if (aspex_utf8_decode(text + at, bytes - at, &scalar, &used))
      return 0;
    const struct ax_archive_usb_glyph* glyph = find(ui, scalar);
    if (!glyph)
      return 0;
    ax_i32 edge = (ax_i32)advance + glyph->left + glyph->width;
    if (edge > (ax_i32)right)
      right = (ax_u32)edge;
    advance += glyph->advance;
    at += used;
  }
  return advance > right ? advance : right;
}
static void text(struct ax_archive_usb_ui* ui, ax_i32 x, ax_i32 y, const char* value,
                 ax_u32 shade) {
  if (!ui->count) {
    aspex_draw_text(ui->api, ui->surface, x, y, value, shade);
    return;
  }
  ax_u32 bytes = length(value), at = 0;
  while (at < bytes) {
    ax_u32 scalar, used;
    if (aspex_utf8_decode(value + at, bytes - at, &scalar, &used)) {
      ui->status = AX_E_TYPE;
      return;
    }
    const struct ax_archive_usb_glyph* glyph = find(ui, scalar);
    if (!glyph) {
      ui->status = AX_E_NOT_FOUND;
      return;
    }
    for (ax_u32 row = 0; row < glyph->height; ++row)
      for (ax_u32 column = 0; column < glyph->width; ++column) {
        ax_u32 bit = row * glyph->width + column;
        ax_i32 px = x + glyph->left + (ax_i32)column;
        ax_i32 py = y + glyph->top + (ax_i32)row;
        if (px >= 0 && px < 256 && py >= 0 && py < 127 &&
            (glyph->bits[bit / 8u] & (0x80u >> (bit & 7u))))
          ui->api->pixel(ui->surface, px, py, shade);
      }
    x += glyph->advance;
    at += used;
  }
}
static void softkey(struct ax_archive_usb_ui* ui, ax_u32 key, enum label id) {
  ax_i32 x = (ax_i32)(key * 256u / 6u), end = (ax_i32)((key + 1u) * 256u / 6u);
  fill(ui, x + 1, 115, end - x - 2, 12, AX_LCD_BLACK);
  ax_u32 width = text_width(ui, label(ui, id));
  text(ui, x + (end - x - (ax_i32)width) / 2, ui->count ? 115 : 118, label(ui, id), AX_LCD_WHITE);
}
static void number(struct ax_archive_usb_ui* ui, ax_i32 x, ax_u32 value) {
  char buffer[11];
  (void)ax_decimal_u32(buffer, value);
  fill(ui, x, 86, 104, 12, AX_LCD_WHITE);
  text(ui, x, 86, buffer, AX_LCD_BLACK);
}
void ax_archive_usb_draw(void* context, const struct ax_storage_view* view) {
  struct ax_archive_usb_ui* ui = context;
  if (!ui || !ui->prepared || !view || view->size < sizeof(*view) ||
      view->phase > AX_STORAGE_VIEW_FINISH)
    return;
  int full = (view->flags & AX_STORAGE_VIEW_FULL) || view->phase != AX_STORAGE_VIEW_USB;
  if (full) {
    fill(ui, 0, 0, 256, 127, AX_LCD_WHITE);
    fill(ui, 0, 0, 256, 12, AX_LCD_BLACK);
    text(ui, 4, ui->count ? 0 : 2, label(ui, TITLE), AX_LCD_WHITE);
    fill(ui, 0, 114, 256, 1, AX_LCD_BLACK);
    if (view->phase == AX_STORAGE_VIEW_USB)
      softkey(ui, 5, EXIT);
    else if (view->phase == AX_STORAGE_VIEW_CONFIRM) {
      softkey(ui, 0, RESUME);
      softkey(ui, 5, STOP);
    }
  }
  if (view->phase == AX_STORAGE_VIEW_USB) {
    if (full) {
      text(ui, 12, 28, label(ui, view->flags & AX_STORAGE_VIEW_CONNECTED ? CONNECTED : CONNECT),
           AX_LCD_BLACK);
      text(ui, 12, 46,
           label(ui, view->flags & AX_STORAGE_VIEW_ERROR   ? ERROR
                     : view->flags & AX_STORAGE_VIEW_DIRTY ? DIRTY
                                                           : EJECT),
           AX_LCD_DARK);
      text(ui, 12, 68, label(ui, READ), AX_LCD_DARK);
      text(ui, 140, 68, label(ui, WRITTEN), AX_LCD_DARK);
    }
    if (full || (view->flags & AX_STORAGE_VIEW_READ))
      number(ui, 12, view->read_kib);
    if (full || (view->flags & AX_STORAGE_VIEW_WRITTEN))
      number(ui, 140, view->written_kib);
  } else if (view->phase == AX_STORAGE_VIEW_CONFIRM) {
    text(ui, 12, 28, label(ui, view->flags & AX_STORAGE_VIEW_DISCONNECTED ? DISCONNECTED : CONFIRM),
         AX_LCD_BLACK);
    text(ui, 12, 51, label(ui, UNSAVED), AX_LCD_BLACK);
    text(ui, 12, 69, label(ui, CHECK), AX_LCD_DARK);
  } else {
    text(ui, 12, 32, label(ui, FINISH), AX_LCD_BLACK);
    text(ui, 12, 52, label(ui, KEEP_ON), AX_LCD_DARK);
  }
  if (ui->present) {
    ax_status status = ui->present(ui->display_context);
    if (status)
      ui->status = status;
  }
}
