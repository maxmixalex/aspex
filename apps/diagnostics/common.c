/* SPDX-License-Identifier: MIT */
#include "diagnostics.h"
#include "aspex_text.h"
#include <stddef.h>
#ifdef AX_API_V1_8_BYTES
#include "aspex_graphics_service.h"
#include "aspex_services.h"
#include "aspex_display.h"
#include "aspex_text_service.h"
#ifdef AX_SERVICE_SYSTEM_INFORMATION
#include "aspex_system_information_service.h"
#endif
#endif

#define MEMBER_BYTES(type, member) (offsetof(type, member) + sizeof(((type*)0)->member))

int diag_open(struct diag_ui* ui, const struct ax_api* api) {
  const ax_u32 required = AX_CAP_TIME_KEY | AX_CAP_DIRECT_GRAPHICS | AX_CAP_MANAGED_GRAPHICS;
  if (!ui || !api || api->magic != AX_API_MAGIC || api->major != 1 || api->minor < 3 ||
      api->size < MEMBER_BYTES(struct ax_api, managed_redraw) ||
      (api->capabilities & required) != required || !api->context || !api->key_wait ||
      !api->time_now || !api->pixel || !api->line || !api->managed_surface || !api->managed_redraw)
    return 0;
  ui->api = api;
  ui->surface = api->managed_surface(api->context);
  return ui->surface && axui_init(&ui->controls, api, ui->surface) == AX_OK;
}
int diag_close(struct diag_ui* ui) {
  ax_status result = ui->api->managed_redraw(ui->api->context);
  ui->surface = (void*)0;
  ui->api = (void*)0;
  return result == AX_OK ? 0 : 2;
}
void diag_clear(const struct diag_ui* ui) {
  for (ax_i32 y = 0; y < 127; ++y)
    ui->api->line(ui->surface, 0, y, 255, y, 0);
}
void diag_begin(struct diag_ui* ui, const char* english, const char* chinese) {
  axui_begin(&ui->controls, axui_label(&ui->controls, english, chinese));
}
const char* diag_label(const struct diag_ui* ui, const char* english, const char* chinese) {
  return axui_label(&ui->controls, english, chinese);
}
void diag_keys(struct diag_ui* ui, const char* const english[6], const char* const chinese[6]) {
  const char* labels[6];
  for (unsigned i = 0; i < 6u; ++i)
    labels[i] = diag_label(ui, english[i], chinese[i]);
  axui_softkeys(&ui->controls, labels);
}
void diag_row(struct diag_ui* ui, ax_i32 y, const char* label, const char* value) {
  axui_row(&ui->controls, y, label, value, 0);
}
void diag_value(struct diag_ui* ui, ax_i32 y, const char* label, uint64_t value) {
  char digits[21];
  diag_decimal(digits, value);
  diag_row(ui, y, label, digits);
}
void diag_text(const struct diag_ui* ui, ax_i32 y, const char* text) {
  aspex_draw_text(ui->api, ui->surface, 4, y, text, 7);
}
void diag_decimal(char output[21], uint64_t value) {
  char reverse[20];
  unsigned used = 0, at = 0;
  do {
    reverse[used++] = (char)('0' + value % 10u);
    value /= 10u;
  } while (value);
  while (used)
    output[at++] = reverse[--used];
  output[at] = 0;
}
static void joined(char output[42], const char* label, const char* value) {
  unsigned used = 0;
  while (*label && used < 41)
    output[used++] = *label++;
  while (*value && used < 41)
    output[used++] = *value++;
  output[used] = 0;
}
void diag_field(const struct diag_ui* ui, ax_i32 y, const char* label, uint64_t value) {
  char digits[21], text[42];
  diag_decimal(digits, value);
  joined(text, label, digits);
  diag_text(ui, y, text);
}
void diag_hex(const struct diag_ui* ui, ax_i32 y, const char* label, ax_u32 value) {
  char digits[11] = "0X00000000", text[42];
  const char alphabet[] = "0123456789ABCDEF";
  for (unsigned i = 0; i < 8; ++i)
    digits[9 - i] = alphabet[(value >> (i * 4u)) & 15u];
  joined(text, label, digits);
  diag_text(ui, y, text);
}
void diag_status(const struct diag_ui* ui, ax_i32 y, const char* label, ax_status status) {
  char text[42];
  const char* value = status == AX_OK              ? "AVAILABLE"
                      : status == AX_E_UNAVAILABLE ? "UNAVAILABLE"
                      : status == AX_E_CANCELLED   ? "CANCELLED"
                                                   : "ERROR";
  joined(text, label, value);
  diag_text(ui, y, text);
}
ax_status diag_present(const struct diag_ui* ui) {
  if (ui->controls.status)
    return ui->controls.status;
#ifdef AX_API_V1_8_BYTES
  return aspex_display_present(ui->api);
#else
  (void)ui;
  return AX_E_UNAVAILABLE;
#endif
}
ax_u32 diag_key(const struct diag_ui* ui) {
  ax_u32 key;
  /* Unavailable keeps the original periodic refresh; never substitute redraw. */
  ax_status status = diag_present(ui);
  if (status != AX_OK && status != AX_E_UNAVAILABLE)
    return AX_KEY_F6;
  do {
    key = ui->api->key_wait(100);
  } while (key == AX_KEY_NONE || key == AX_KEY_INTERNAL);
  return key;
}
void diag_discover(const struct ax_api* api, struct diag_optional* output) {
  *output =
      (struct diag_optional){.text_status = AX_E_UNAVAILABLE, .graphics_status = AX_E_UNAVAILABLE};
#ifdef AX_API_V1_8_BYTES
  struct ax_service service = {.size = sizeof(service)};
  ax_status status = aspex_query_service(api, AX_SERVICE_TEXT, AX_TEXT_VERSION, &service);
  if (status == AX_OK && (service.size < sizeof(service) || service.id != AX_SERVICE_TEXT ||
                          service.version != AX_TEXT_VERSION || !service.table ||
                          service.table_bytes < MEMBER_BYTES(struct ax_text_service, draw) ||
                          !service.context || !(service.flags & AX_SERVICE_UI_THREAD) ||
                          (service.flags & ~(AX_SERVICE_EXPERIMENTAL | AX_SERVICE_UI_THREAD))))
    status = AX_E_ABI;
  if (status == AX_OK) {
    const struct ax_text_service* text = service.table;
    if (text->size < MEMBER_BYTES(struct ax_text_service, draw) ||
        text->version != AX_TEXT_VERSION || !text->font_info || !text->measure || !text->draw)
      status = AX_E_ABI;
    else {
      output->text = text;
      output->text_context = service.context;
    }
  }
  output->text_status = status;
  service = (struct ax_service){.size = sizeof(service)};
  status = aspex_query_service(api, AX_SERVICE_GRAPHICS, AX_GRAPHICS_VERSION, &service);
  if (status == AX_OK && (service.size < sizeof(service) || service.id != AX_SERVICE_GRAPHICS ||
                          service.version != AX_GRAPHICS_VERSION || !service.context ||
                          !service.table || service.table_bytes < sizeof(struct ax_graphics_api) ||
                          !(service.flags & AX_SERVICE_UI_THREAD) ||
                          (service.flags & ~(AX_SERVICE_EXPERIMENTAL | AX_SERVICE_UI_THREAD))))
    status = AX_E_ABI;
  if (status == AX_OK) {
    const struct ax_graphics_api* table = service.table;
    if (table->size < sizeof(*table) || table->version != AX_GRAPHICS_VERSION || !table->describe ||
        !table->submit)
      status = AX_E_ABI;
    else {
      struct ax_graphics_info info = {.size = sizeof(info)};
      status = table->describe(service.context, &info);
      if (status == AX_OK &&
          (info.size < sizeof(info) || info.version != AX_GRAPHICS_VERSION || info.width != 256 ||
           info.height != 127 || !(info.source_formats & AX_GRAPHICS_FORMAT_GRAY8) ||
           info.mapping != AX_GRAPHICS_MAPPING_STOCK_332 || info.logical_shade_max != 7 ||
           info.pixels_per_group != 3 || info.precision_bits[0] != 3 ||
           info.precision_bits[1] != 3 || info.precision_bits[2] != 2))
        status = AX_E_UNAVAILABLE;
      if (status == AX_OK) {
        output->graphics = table;
        output->context = service.context;
      }
    }
  }
  output->graphics_status = status;
#else
  (void)api;
#endif
}
void diag_collect(const struct ax_api* api, struct diag_system* output) {
  *output =
      (struct diag_system){.fat_status = AX_E_UNAVAILABLE, .original_status = AX_E_UNAVAILABLE};
  diag_discover(api, &output->optional);
#ifdef AX_SERVICE_HARDWARE
  output->hardware.size = sizeof(output->hardware);
  output->hardware_status = aspex_hardware_snapshot(api, &output->hardware);
#endif
#ifdef AX_SERVICE_SYSTEM_INFORMATION
  struct ax_service information = {.size = sizeof(information)};
  ax_status queried = aspex_query_service(api, AX_SERVICE_SYSTEM_INFORMATION, 1, &information);
  if (queried == AX_OK) {
    if (information.size < sizeof(information) || information.id != AX_SERVICE_SYSTEM_INFORMATION ||
        information.version != 1 || !information.context || !information.table ||
        information.table_bytes < AX_SYSTEM_INFORMATION_STORAGE_BYTES ||
        information.flags != AX_SERVICE_UI_THREAD) {
      output->fat_status = output->original_status = AX_E_ABI;
      return;
    }
    const struct ax_system_information_api* table = information.table;
    if (table->size < AX_SYSTEM_INFORMATION_STORAGE_BYTES || !table->status ||
        !table->original_space) {
      output->fat_status = output->original_status = AX_E_ABI;
      return;
    }
    output->fat_status = table->status(information.context, &output->fat);
    output->original_status = table->original_space(information.context, &output->original);
    if (output->fat_status == AX_OK && output->fat.free_sectors != AX_STORAGE_UNKNOWN_FREE &&
        output->fat.free_sectors > output->fat.sectors)
      output->fat_status = AX_E_RANGE;
    if (output->original_status == AX_OK &&
        (!output->original.allocation_unit ||
         output->original.free_bytes > output->original.total_bytes))
      output->original_status = AX_E_RANGE;
    return;
  }
  if (queried != AX_E_UNAVAILABLE) {
    output->fat_status = output->original_status = queried;
    return;
  }
#endif
  if (!api || api->minor < 6 ||
      api->size < offsetof(struct ax_api, storage) + sizeof(const struct ax_storage_api*) ||
      !(api->capabilities & AX_CAP_STORAGE_MANAGEMENT) || !api->storage)
    return;
  const struct ax_storage_api* storage = api->storage;
  if (storage->size >= MEMBER_BYTES(struct ax_storage_api, status) && storage->status) {
    output->fat_status = storage->status(api->context, &output->fat);
    if (output->fat_status == AX_OK && output->fat.free_sectors != AX_STORAGE_UNKNOWN_FREE &&
        output->fat.free_sectors > output->fat.sectors)
      output->fat_status = AX_E_RANGE;
  }
  if (api->minor >= 7 && storage->size >= MEMBER_BYTES(struct ax_storage_api, original_space) &&
      storage->original_space) {
    output->original_status = storage->original_space(api->context, &output->original);
    if (output->original_status == AX_OK &&
        (!output->original.allocation_unit ||
         output->original.free_bytes > output->original.total_bytes))
      output->original_status = AX_E_RANGE;
  }
}
