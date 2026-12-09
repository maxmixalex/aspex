#include "aspex_objects.h"
#include "aspex_display.h"
#include "ax_object_reader.h"
#include "ax_ui.h"

/* Prepare these four values through the original UI. The probe reads the live
 * roots, so persistence must be verified by a separate save/cold-start run.
 * A lazy L9 uses the optional bounded backing reader. It never invokes the
 * original getter, loads an original object, or replaces a live value. */
static int matches(const struct ax_object_number* number, ax_i32 real, ax_i32 imaginary) {
  ax_i32 value;
  return !ax_decimal_i32(&number->real, &value) && value == real &&
         !ax_decimal_i32(&number->imaginary, &value) && value == imaginary;
}

static ax_status saved_list(const struct ax_api* api, struct ax_object_path* path) {
  struct ax_object_reader reader = {0};
  const struct ax_object_reader_limits limits = {4096, 64, 4};
  ax_status status = ax_object_reader_open(&reader, api, path->root, &limits);
  if (status)
    return status;
  struct ax_object_info info = {.size = sizeof(info)};
  status = ax_object_reader_inspect(&reader, path, &info);
  if (!status && (info.kind != AX_OBJECT_LIST || info.count != 3))
    status = AX_E_DIRTY;
  struct ax_object_number number = {.size = sizeof(number)};
  ax_u32 index;
  struct ax_object_path child = {path->root, 1, &index};
  for (index = 0; !status && index < 3; ++index) {
    status = ax_object_reader_number(&reader, &child, &number);
    if (!status && !matches(&number, (ax_i32)(2u << index), 0))
      status = AX_E_DIRTY;
  }
  ax_status closed = ax_object_reader_close(&reader);
  return closed ? closed : status;
}

static ax_status list_unavailable(const struct ax_api* api, ax_status reason) {
  if (!api->managed_surface || !api->key_wait)
    return reason;
  struct axui ui;
  ax_status status = axui_init(&ui, api, api->managed_surface(api->context));
  if (status)
    return status;
  axui_begin(&ui, axui_label(&ui, "Saved list unavailable", "暂时无法读取列表"));
  axui_text(&ui, 5, 30, 246,
            axui_label(&ui,
                       reason == AX_E_UNAVAILABLE || reason == AX_E_ABI
                           ? "This Runtime cannot read a saved list."
                           : "The saved list could not be verified.",
                       reason == AX_E_UNAVAILABLE || reason == AX_E_ABI
                           ? "当前运行环境不支持读取尚未载入的列表。"
                           : "未能完整核对已保存的列表。"),
            AX_LCD_DARK);
  axui_text(&ui, 5, 64, 246,
            axui_label(&ui, "Original data and Home input are unchanged.",
                       "原厂数据及主页输入保持不变。"),
            AX_LCD_DARK);
  const char* keys[6] = {"", "", "", "", "", axui_label(&ui, "Back", "返回")};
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
  }
}

static ax_status confirmed_result(const struct ax_api* api, struct ax_result* output) {
  if (!api->managed_surface || !api->key_wait)
    return AX_E_ABI;
  struct axui ui;
  ax_status status = axui_init(&ui, api, api->managed_surface(api->context));
  if (status)
    return status;
  int available = (api->capabilities & AX_CAP_HOME_INPUT) != 0;
  axui_begin(&ui, axui_label(&ui, "Original values verified", "原厂数据核对完成"));
  axui_row(&ui, 20, "Z", "314159", 0);
  axui_row(&ui, 37, "Z0", "(2,3)", 0);
  axui_row(&ui, 54, "M1", "[[1,2],[3,4]]", 0);
  axui_row(&ui, 71, "L9", "{2,4,8}", 0);
  axui_text(&ui, 5, 92, 246,
            axui_label(&ui, available ? "Send Z to empty Home input" : "Home transfer unavailable",
                       available ? "可将 Z 发送到原厂主页空输入框" : "当前环境不支持原厂主页交接"),
            AX_LCD_DARK);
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
      /* This literal is offered only after the copied Z and every other value
       * matched. Core copies it before retiring the app; no evaluation occurs. */
      output->kind = AX_RESULT_HOME_INPUT;
      output->value.input = "314159";
      return AX_OK;
    }
  }
}

ax_status axf_app_entry(const struct ax_api* api, const struct ax_call* call,
                        struct ax_result* output) {
  if (!api || !call || !output || call->argc)
    return AX_E_ARGUMENT;
  if (api->magic != AX_API_MAGIC || api->major != AX_ABI_MAJOR || api->minor < 8 ||
      api->size < AX_API_V1_8_BYTES || !api->query_service)
    return AX_E_ABI;
  *output = (struct ax_result){AX_RESULT_U32, {.number = 0}};
  struct ax_service service = {.size = sizeof(service)};
  ax_status status =
      aspex_query_service(api, AX_SERVICE_ORIGINAL_OBJECTS, AX_OBJECTS_VERSION, &service);
  if (status)
    return status;
  if (service.size < sizeof(service) || service.id != AX_SERVICE_ORIGINAL_OBJECTS ||
      service.version != AX_OBJECTS_VERSION || !(service.flags & AX_SERVICE_UI_THREAD) ||
      (service.flags & ~(AX_SERVICE_UI_THREAD | AX_SERVICE_EXPERIMENTAL)) || !service.context ||
      !service.table || service.table_bytes < sizeof(struct ax_objects_api))
    return AX_E_ABI;
  const struct ax_objects_api* objects = service.table;
  if (objects->size < sizeof(*objects) || !objects->root || !objects->inspect || !objects->number ||
      !objects->matrix_number)
    return AX_E_ABI;
  struct ax_object_root root;
  root.size = sizeof(root);
  for (ax_u32 i = 0; i < AX_OBJECT_ROOT_COUNT; ++i) {
    status = objects->root(service.context, i, &root);
    if (status || root.id != i || !root.name[0])
      return status ? status : AX_E_DIRTY;
  }
  if (objects->root(service.context, AX_OBJECT_ROOT_COUNT, &root) != AX_E_NOT_FOUND)
    return AX_E_DIRTY;
  struct ax_object_path path = {AX_OBJECT_ROOT_GLOBAL + 25u, 0, 0};
  struct ax_object_number number;
  number.size = sizeof(number);
  status = objects->number(service.context, &path, &number);
  if (status)
    return status;
  if (!matches(&number, 314159, 0))
    return AX_E_DIRTY;
  path.root = AX_OBJECT_ROOT_COMPLEX;
  status = objects->number(service.context, &path, &number);
  if (status)
    return status;
  if (number.kind != AX_OBJECT_COMPLEX || !matches(&number, 2, 3))
    return AX_E_DIRTY;
  struct ax_object_info info;
  info.size = sizeof(info);
  path.root = AX_OBJECT_ROOT_MATRIX + 1u;
  status = objects->inspect(service.context, &path, &info);
  if (status)
    return status;
  if (info.kind != AX_OBJECT_MATRIX || info.state != AX_OBJECT_READY || info.count != 4 ||
      info.rows != 2 || info.columns != 2)
    return AX_E_DIRTY;
  for (ax_u32 row = 0; row < 2; ++row)
    for (ax_u32 column = 0; column < 2; ++column) {
      status = objects->matrix_number(service.context, &path, row, column, &number);
      if (status)
        return status;
      if (!matches(&number, (ax_i32)(1u + row * 2u + column), 0))
        return AX_E_DIRTY;
    }
  /* Read the file-backed list last: a cold lazy result still has independent
   * observations of the preceding scalar, complex and packed matrix values. */
  path.root = AX_OBJECT_ROOT_LIST + 9u;
  status = objects->inspect(service.context, &path, &info);
  if (status == AX_E_UNAVAILABLE && info.state == AX_OBJECT_LAZY) {
    status = saved_list(api, &path);
    return status ? list_unavailable(api, status) : confirmed_result(api, output);
  }
  if (status)
    return status;
  if (info.kind != AX_OBJECT_LIST || info.state != AX_OBJECT_READY || info.count != 3)
    return AX_E_DIRTY;
  ax_u32 index;
  path.depth = 1;
  path.indices = &index;
  for (index = 0; index < 3; ++index) {
    status = objects->number(service.context, &path, &number);
    if (status)
      return status;
    if (!matches(&number, (ax_i32)(2u << index), 0))
      return AX_E_DIRTY;
  }
  return confirmed_result(api, output);
}
