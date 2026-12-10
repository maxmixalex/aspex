/* SPDX-License-Identifier: MIT */
#include "phase.h"
#include "ax_ui.h"
#include "aspex_display.h"
#include "aspex_sdk.h"
static struct paged_analysis analysis;
static ax_status present(const struct ax_api* api, struct axui* ui) {
  if (ui->status)
    return ui->status;
  ax_status status = aspex_display_present(api);
  return status == AX_E_UNAVAILABLE ? AX_OK : status;
}
static ax_status show_analysis(const struct ax_api* api) {
  if (!api || !api->managed_surface || !api->key_wait)
    return AX_E_ARGUMENT;
  struct axui ui;
  ax_status status = axui_init(&ui, api, api->managed_surface(api->context));
  if (status)
    return status;
  axui_begin(&ui, axui_label(&ui, "Paged CSV analysis", "分页数据分析"));
  axui_text(&ui, 8, 34, 240, "Reading and analyzing CSV", 7);
  axui_text(&ui, 8, 58, 240, "Working cache: 1 KiB", 7);
  const char* waiting[6] = {"", "", "", "", "", axui_label(&ui, "Cancel", "取消")};
  axui_softkeys(&ui, waiting);
  status = present(api, &ui);
  if (status)
    return status;
  status = paged_analysis_run(api, "/Documents/paged-input.csv", &analysis);
  ax_status cleanup = paged_analysis_end(api, &analysis);
  if (cleanup)
    return cleanup;
  axui_begin(&ui, axui_label(&ui, "Paged CSV analysis", "分页数据分析"));
  if (!status) {
    for (unsigned i = 0; i < 5; ++i)
      axui_text(&ui, 8, 18 + (ax_i32)i * 18, 240, analysis.data.lines[i], 7);
  } else {
    axui_text(&ui, 8, 26, 240,
              status == AX_E_CANCELLED ? "Cancelled; temporary data closed" : "Analysis failed", 7);
    axui_text(&ui, 8, 48, 240, "Input: /Documents/paged-input.csv", 7);
    axui_text(&ui, 8, 70, 240, "Use signed 16-bit CSV integers", 7);
    axui_text(&ui, 8, 92, 240, "Copy both phase resources", 7);
  }
  const char* keys[6] = {"", "", "", "", "", axui_label(&ui, "Back", "返回")};
  axui_softkeys(&ui, keys);
  ax_status drawn = present(api, &ui);
  if (drawn)
    return drawn;
  for (;;) {
    ax_u32 key = api->key_wait(100);
    if (key == AX_KEY_F6 || key == AX_KEY_ON_C)
      return status == AX_E_CANCELLED ? AX_OK : status;
  }
}
int main(void) {
  const struct ax_api* api = aspex_api();
  ax_status status = show_analysis(api);
  if (api && api->managed_redraw) {
    ax_status restored = api->managed_redraw(api->context);
    if (restored)
      status = restored;
  }
  return status ? 1 : 0;
}
