/* SPDX-License-Identifier: MIT. Optional exit-only text exchange demonstration. */
#include "ax_ui.h"
#include "aspex_display.h"

ax_status axf_app_entry(const struct ax_api* api, const struct ax_call* call,
                        struct ax_result* output) {
  if (!api || !call || !output || call->argc || api->magic != AX_API_MAGIC ||
      api->major != AX_ABI_MAJOR || api->size < AX_API_V1_4_BYTES || !api->managed_surface ||
      !api->key_wait)
    return AX_E_ABI;
  *output = (struct ax_result){AX_RESULT_U32, {.number = 0}};
  void* surface = api->managed_surface(api->context);
  struct axui ui;
  ax_status status = axui_init(&ui, api, surface);
  if (status)
    return status;
  int available = (api->capabilities & AX_CAP_HOME_INPUT) != 0;
  axui_begin(&ui, axui_label(&ui, "Send to Home", "发送到原厂主页"));
  axui_section(&ui, 20, axui_label(&ui, "Expression", "算式"));
  axui_text(&ui, 8, 39, 240, "1/2", 7);
  axui_text(&ui, 8, 61, 240,
            axui_label(&ui,
                       available ? "Exit and fill empty Home input" : "Requires supporting Runtime",
                       available ? "退出后填入原厂主页空输入框" : "当前运行环境不支持"),
            7);
  axui_text(&ui, 8, 80, 240,
            axui_label(&ui, "Press original Enter or STO yourself", "请用原厂确认或存储键自行提交"),
            7);
  const char* keys[6] = {available ? axui_label(&ui, "Send", "发送") : "",
                         "",
                         "",
                         "",
                         "",
                         axui_label(&ui, "Cancel", "取消")};
  axui_softkeys(&ui, keys);
  if (ui.status)
    return ui.status;
  status = aspex_display_present(api);
  if (status)
    return status;
  for (;;) {
    ax_u32 key = api->key_wait(100);
    if (key == AX_KEY_F6 || key == AX_KEY_ON_C)
      return AX_OK;
    if (key == AX_KEY_F1 && available) {
      /* Static application storage remains live until Core copies it. No
       * stack-local pointer, evaluation, root write or early redraw escapes. */
      output->kind = AX_RESULT_HOME_INPUT;
      output->value.input = "1/2";
      return AX_OK;
    }
  }
}
