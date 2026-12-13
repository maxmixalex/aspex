/* SPDX-License-Identifier: MIT */
#include "phase.h"
#include "ax_ui.h"
#include "aspex_display.h"
static struct overlay_pipeline pipeline;
ax_status axf_app_entry(const struct ax_api* api, const struct ax_call* call,
                        struct ax_result* output) {
  if (!api || !call || !output || call->argc || !api->managed_surface || !api->key_wait)
    return AX_E_ARGUMENT;
  output->kind = AX_RESULT_U32;
  output->value.number = 0;
  ax_status status = overlay_pipeline_run(api, "/Documents/overlay-input.csv", &pipeline);
  ax_status cleanup = overlay_pipeline_end(api, &pipeline);
  if (cleanup)
    return cleanup;
  struct axui ui;
  ax_status drawn = axui_init(&ui, api, api->managed_surface(api->context));
  if (drawn)
    return drawn;
  axui_begin(&ui, axui_label(&ui, "Overlay pipeline", "分阶段数据分析"));
  if (!status) {
    for (unsigned i = 0; i < 4; ++i)
      axui_text(&ui, 8, 24 + (ax_i32)i * 19, 240, pipeline.data.lines[i], 7);
  } else {
    axui_text(&ui, 8, 28, 240, "Input or phase unavailable", 7);
    axui_text(&ui, 8, 50, 240, "Copy the example resources", 7);
    axui_text(&ui, 8, 72, 240, "CSV needs signed 16-bit integers", 7);
  }
  const char* keys[6] = {"", "", "", "", "", axui_label(&ui, "Back", "返回")};
  axui_softkeys(&ui, keys);
  if (ui.status)
    return ui.status;
  drawn = aspex_display_present(api);
  if (drawn)
    return drawn;
  for (;;) {
    ax_u32 key = api->key_wait(100);
    if (key == AX_KEY_F6 || key == AX_KEY_ON_C)
      return status;
  }
}
