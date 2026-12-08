/* SPDX-License-Identifier: MIT */
#include "diagnostics.h"
#include "aspex_sdk.h"
#define PAGE_COUNT 5u

static void compact_size(char out[21], uint64_t bytes) {
  uint64_t unit = bytes >= 1048576u ? 1048576u : 1024u;
  diag_decimal(out, bytes / unit);
  unsigned at = 0;
  while (out[at])
    ++at;
  const char* suffix = unit == 1048576u ? " MiB" : " KiB";
  while (*suffix && at < 20u)
    out[at++] = *suffix++;
  out[at] = 0;
}
static void space_row(struct diag_ui* ui, ax_i32 y, const char* label, int known, uint64_t bytes) {
  char value[21];
  if (known) {
    compact_size(value, bytes);
    diag_row(ui, y, label, value);
  } else
    diag_row(ui, y, label, "--");
}
static void hardware_page(struct diag_ui* ui, const struct diag_system* data, unsigned page) {
#ifdef AX_SERVICE_HARDWARE
  const struct ax_hardware_snapshot* hardware = &data->hardware;
  ax_u32 valid = data->hardware_status == AX_OK ? hardware->valid : 0u;
  const ax_u32 masks[4] = {AX_HW_VALID_CPU, AX_HW_VALID_HBUS, AX_HW_VALID_XBUS,
                           AX_HW_VALID_HBUS_SLOW};
  const ax_u32 rates[4] = {hardware->cpu_hz, hardware->hbus_hz, hardware->xbus_hz,
                           hardware->hbus_slow_hz};
#else
  (void)data;
#endif
  if (page == 3) {
    const char* const labels[] = {"CPU (Hz)", "HBUS (Hz)", "XBUS (Hz)", "Slow HBUS (Hz)"};
    const char* const chinese[] = {"CPU 频率", "HBUS 频率", "XBUS 频率", "降速 HBUS"};
    for (unsigned i = 0; i < 4u; ++i) {
      const char* label = diag_label(ui, labels[i], chinese[i]);
#ifdef AX_SERVICE_HARDWARE
      if (valid & masks[i])
        diag_value(ui, 30 + 16 * (ax_i32)i, label, rates[i]);
      else
#endif
        diag_row(ui, 30 + 16 * (ax_i32)i, label, "--");
    }
    const char* automatic = "--";
#ifdef AX_SERVICE_HARDWARE
    if (valid & AX_HW_VALID_HBUS)
      automatic = hardware->flags & AX_HW_HBUS_AUTO_SLOW ? diag_label(ui, "On", "开启")
                                                         : diag_label(ui, "Off", "关闭");
#endif
    diag_row(ui, 94, diag_label(ui, "Auto-slow", "自动降速"), automatic);
  } else {
    const char* const labels[] = {"Timer (Hz)", "RTC seconds", "RTC milliseconds"};
    const char* const chinese[] = {"计时器频率", "RTC 秒计数", "RTC 毫秒计数"};
#ifdef AX_SERVICE_HARDWARE
    const ax_u32 counter_masks[] = {AX_HW_VALID_MICROSECONDS, AX_HW_VALID_RTC_SECONDS,
                                    AX_HW_VALID_RTC_MILLISECONDS};
    const ax_u32 counters[] = {hardware->microseconds_hz, hardware->rtc_seconds,
                               hardware->rtc_milliseconds};
#endif
    for (unsigned i = 0; i < 3u; ++i) {
      const char* label = diag_label(ui, labels[i], chinese[i]);
#ifdef AX_SERVICE_HARDWARE
      if (valid & counter_masks[i])
        diag_value(ui, 30 + 16 * (ax_i32)i, label, counters[i]);
      else
#endif
        diag_row(ui, 30 + 16 * (ax_i32)i, label, "--");
    }
#ifdef AX_SERVICE_HARDWARE
    if (valid & AX_HW_VALID_CHIP)
      diag_hex(ui, 78, diag_label(ui, "Chip: ", "芯片: "), hardware->chip_id);
    else
#endif
      diag_row(ui, 78, diag_label(ui, "Chip", "芯片"), "--");
    diag_row(ui, 94, diag_label(ui, "Battery", "电池"), "--");
  }
}
static void draw(struct diag_ui* ui, const struct diag_system* data, unsigned page) {
  diag_begin(ui, "System information", "系统信息");
  const char* const captions[] = {"Overview", "Storage", "App access", "Configured clocks",
                                  "Raw counters"};
  const char* const chinese[] = {"概览", "存储空间", "应用可用功能", "配置频率（Hz）", "原始计数"};
  axui_section(&ui->controls, 15, diag_label(ui, captions[page], chinese[page]));
  if (page == 0) {
    diag_row(ui, 30, diag_label(ui, "Calculator", "计算器"), "HP 39gII");
    diag_value(ui, 46, diag_label(ui, "System version", "系统版本"), ui->api->firmware_revision);
    char version[42];
    diag_decimal(version, ui->api->major);
    unsigned at = 0;
    while (version[at])
      ++at;
    version[at++] = '.';
    diag_decimal(version + at, ui->api->minor);
    diag_row(ui, 62, diag_label(ui, "App interface", "应用接口"), version);
    diag_row(ui, 78, diag_label(ui, "Display", "屏幕"), "256 x 127");
    diag_row(ui, 94, diag_label(ui, "Font", "字体"),
             data->optional.text_status == AX_OK ? diag_label(ui, "System", "系统字体")
                                                 : diag_label(ui, "Built-in", "内置字体"));
  } else if (page == 1) {
    axui_section(&ui->controls, 15, diag_label(ui, "Aspex disk", "Aspex 磁盘"));
    int total_known = data->fat_status == AX_OK && data->fat.sectors;
    int free_known = total_known && data->fat.free_sectors != AX_STORAGE_UNKNOWN_FREE;
    space_row(ui, 30, diag_label(ui, "Capacity", "容量"), total_known,
              (uint64_t)data->fat.sectors * 512u);
    space_row(ui, 44, diag_label(ui, "Free", "可用"), free_known,
              (uint64_t)data->fat.free_sectors * 512u);
    axui_progress(&ui->controls, 59, free_known ? data->fat.sectors - data->fat.free_sectors : 0,
                  free_known ? data->fat.sectors : 0);
    axui_section(&ui->controls, 72,
                 diag_label(ui, "Device (includes Aspex)", "原系统（含 Aspex）"));
    space_row(ui, 86, diag_label(ui, "Free", "可用"), data->original_status == AX_OK,
              data->original.free_bytes);
    axui_progress(
        &ui->controls, 102,
        data->original_status == AX_OK ? data->original.total_bytes - data->original.free_bytes : 0,
        data->original_status == AX_OK ? data->original.total_bytes : 0);
  } else if (page == 2) {
    const ax_u32 masks[] = {AX_CAP_TIME_KEY, AX_CAP_MEMORY, AX_CAP_MANAGED_GRAPHICS,
                            AX_CAP_PATH_FILES, AX_CAP_STORAGE_MANAGEMENT};
    const char* labels[] = {"Keyboard", "Memory", "Drawing", "Files", "Storage tools"};
    const char* translated[] = {"键盘", "内存", "绘图", "文件", "存储工具"};
    for (unsigned i = 0; i < 5; ++i)
      diag_row(ui, 30 + (ax_i32)i * 16, diag_label(ui, labels[i], translated[i]),
               (ui->api->capabilities & masks[i]) ? diag_label(ui, "Available", "可用") : "--");
  } else {
    hardware_page(ui, data, page);
  }
  const char* const keys[6] = {"Next", "Refresh", "", "", "", "Exit"};
  const char* const zh[6] = {"下页", "刷新", "", "", "", "退出"};
  diag_keys(ui, keys, zh);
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
      page = (page + 1u) % PAGE_COUNT;
    else if (key == AX_KEY_LEFT)
      page = (page + PAGE_COUNT - 1u) % PAGE_COUNT;
    else if (key == AX_KEY_F2)
      diag_collect(api, &data);
  }
}
#ifndef DIAG_CONTRACT_TEST
int main(void) {
  return diag_system_main(aspex_api());
}
#endif
