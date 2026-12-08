#include "aspex_objects.h"

/* Set Z:=314159 and L9:={2,4,8} in the original environment, then launch this
 * ordinary AXF from Shell. No ax_call input or original pointer is required.
 * A lazy L9 returns AX_E_UNAVAILABLE; the probe never loads or replaces it. */
ax_status axf_app_entry(const struct ax_api* api, const struct ax_call* call,
                        struct ax_result* output) {
  if (!api || !call || !output || call->argc)
    return AX_E_ARGUMENT;
  if (api->magic != AX_API_MAGIC || api->major != AX_ABI_MAJOR || api->minor < 8 ||
      api->size < AX_API_V1_8_BYTES || !api->query_service)
    return AX_E_ABI;
  struct ax_service service;
  service.size = sizeof(service);
  ax_status status =
      api->query_service(api->context, AX_SERVICE_ORIGINAL_OBJECTS, AX_OBJECTS_VERSION, &service);
  if (status)
    return status;
  if (!service.table || service.table_bytes < sizeof(struct ax_objects_api))
    return AX_E_ABI;
  const struct ax_objects_api* objects = service.table;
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
  ax_i32 value;
  if (status)
    return status;
  if (ax_decimal_i32(&number.real, &value) || value != 314159 || number.imaginary.sign)
    return AX_E_DIRTY;
  path.root = AX_OBJECT_ROOT_LIST + 9u;
  struct ax_object_info info;
  info.size = sizeof(info);
  status = objects->inspect(service.context, &path, &info);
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
    if (ax_decimal_i32(&number.real, &value) || value != (ax_i32)(2u << index) ||
        number.imaginary.sign)
      return AX_E_DIRTY;
  }
  output->kind = AX_RESULT_U32;
  output->value.number = 314159;
  return AX_OK;
}
