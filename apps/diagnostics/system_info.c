/* SPDX-License-Identifier: MIT */
#include "diagnostics.h"
#include "aspex_sdk.h"

static void draw(const struct diag_ui* ui, const struct diag_system* data, unsigned page) {
  diag_clear(ui);
  diag_text(ui, 4, "ASPEX SYSTEM INFORMATION");
  if (page == 0) {
    diag_field(ui, 19, "API MAJOR: ", ui->api->major);
    diag_field(ui, 31, "API MINOR: ", ui->api->minor);
    diag_field(ui, 43, "FIRMWARE REVISION: ", ui->api->firmware_revision);
    diag_hex(ui, 55, "CAPABILITY MASK: ", ui->api->capabilities);
    diag_status(ui, 71, "TEXT QUERY: ", data->optional.text_status);
    diag_status(ui, 83, "BATCH DRAW: ", data->optional.graphics_status);
    diag_text(ui, 99, "DISPLAY BUFFER: LOGICAL SHADES");
  } else if (page == 1) {
    diag_text(ui, 17, "FAT VOLUME - LOGICAL BYTES");
    if (data->fat_status == AX_OK) {
      diag_field(ui, 28, "TOTAL: ", (uint64_t)data->fat.sectors * 512u);
      if (data->fat.free_sectors == AX_STORAGE_UNKNOWN_FREE)
        diag_text(ui, 39, "FREE: UNKNOWN");
      else
        diag_field(ui, 39, "FREE: ", (uint64_t)data->fat.free_sectors * 512u);
      diag_text(ui, 50, data->fat.host_owned ? "OWNER: HOST" : "OWNER: DEVICE");
      diag_text(ui, 61, data->fat.dirty ? "STATE: DIRTY" : "STATE: CLEAN");
    } else
      diag_status(ui, 28, "FAT QUERY: ", data->fat_status);
    diag_text(ui, 74, "ORIGINAL DATA ALLOCATOR - BYTES");
    if (data->original_status == AX_OK) {
      diag_field(ui, 85, "TOTAL: ", data->original.total_bytes);
      diag_field(ui, 96, "FREE: ", data->original.free_bytes);
      diag_field(ui, 107, "ALLOCATION UNIT: ", data->original.allocation_unit);
    } else
      diag_status(ui, 85, "SPACE QUERY: ", data->original_status);
  } else if (page == 2) {
    diag_text(ui, 18, "ADVERTISED CAPABILITIES");
    const ax_u32 masks[] = {AX_CAP_TIME_KEY,           AX_CAP_MEMORY,
                            AX_CAP_MANAGED_GRAPHICS,   AX_CAP_PATH_FILES,
                            AX_CAP_STORAGE_MANAGEMENT, AX_CAP_REALLOC};
    const char* labels[] = {
        "TIME / KEY: ", "ALLOCATION: ", "MANAGED DRAW: ", "PATH FILES: ", "STORAGE: ", "REALLOC: "};
    for (unsigned i = 0; i < sizeof(masks) / sizeof(masks[0]); ++i)
      diag_status(ui, 31 + (ax_i32)i * 13, labels[i],
                  (ui->api->capabilities & masks[i]) ? AX_OK : AX_E_UNAVAILABLE);
  } else {
    diag_text(ui, 20, "CPU FREQUENCY: UNAVAILABLE");
    diag_text(ui, 34, "RTC DATE / TIME: UNAVAILABLE");
    diag_text(ui, 48, "BATTERY LEVEL: UNAVAILABLE");
    diag_text(ui, 62, "PHYSICAL GRAY LEVELS: UNVERIFIED");
    diag_text(ui, 82, "NO ESTIMATED HARDWARE VALUES");
    diag_text(ui, 96, "CAPACITY IS NOT PHYSICAL NAND");
  }
  diag_text(ui, 119, "F1 NEXT   F2 REFRESH   F6 EXIT");
}
int diag_system_main(const struct ax_api* api) {
  struct diag_ui ui;
  if (!diag_open(&ui, api))
    return 1;
  struct diag_system data;
  unsigned page = 0;
  diag_collect(api, &data);
  for (;;) {
    draw(&ui, &data, page);
    ax_u32 key = diag_key(&ui);
    if (key == AX_KEY_F6 || key == AX_KEY_ON_C)
      return diag_close(&ui);
    if (key == AX_KEY_F1 || key == AX_KEY_RIGHT)
      page = (page + 1u) % 4u;
    else if (key == AX_KEY_LEFT)
      page = (page + 3u) % 4u;
    else if (key == AX_KEY_F2)
      diag_collect(api, &data);
  }
}
#ifndef DIAG_CONTRACT_TEST
int main(void) {
  return diag_system_main(aspex_api());
}
#endif
