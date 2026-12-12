/* SPDX-License-Identifier: MIT */
#include "aspex_paged.h"
#include "aspex_services.h"
#include "aspex_transient_service.h"

static void* allocate(void* context, ax_u32 bytes) {
  const struct ax_api* api = context;
  return api->mem_alloc(api->context, bytes);
}
static ax_status release(void* context, void* memory) {
  const struct ax_api* api = context;
  return api->mem_free(api->context, memory);
}
static ax_i32 open_file(void* context) {
  const struct ax_api* api = context;
  struct ax_service service = {.size = sizeof(service)};
  ax_status status = aspex_query_service(api, AX_SERVICE_TRANSIENT_FILES, 1, &service);
  if (status)
    return status;
  if (service.id != AX_SERVICE_TRANSIENT_FILES || service.version != 1 ||
      service.table_bytes < sizeof(struct ax_transient_api) || !service.table ||
      service.context != api->context)
    return AX_E_ABI;
  const struct ax_transient_api* temporary = service.table;
  if (temporary->size < sizeof(*temporary) || !temporary->open)
    return AX_E_ABI;
  return temporary->open(service.context);
}
static ax_status close_file(void* context, ax_i32 token) {
  const struct ax_api* api = context;
  return api->file_close(api->context, token);
}
static ax_i32 read_at(void* context, ax_i32 token, ax_u32 offset, void* data, ax_u32 bytes) {
  const struct ax_api* api = context;
  ax_i32 at = api->file_seek(api->context, token, (ax_i32)offset, AX_SEEK_SET);
  if (at < 0)
    return at;
  if ((ax_u32)at != offset)
    return AX_E_IO;
  return api->file_read(api->context, token, data, bytes);
}
static ax_i32 write_at(void* context, ax_i32 token, ax_u32 offset, const void* data, ax_u32 bytes) {
  const struct ax_api* api = context;
  ax_i32 at = api->file_seek(api->context, token, (ax_i32)offset, AX_SEEK_SET);
  if (at < 0)
    return at;
  if ((ax_u32)at != offset)
    return AX_E_IO;
  return api->file_write(api->context, token, data, bytes);
}
ax_status axp_create(const struct ax_api* api, const struct axp_config* config,
                     struct axp_store** out) {
  if (!out)
    return AX_E_ARGUMENT;
  *out = 0;
  if (!api || api->magic != AX_API_MAGIC || api->major != 1 || api->minor < 8 ||
      api->size < AX_API_V1_8_BYTES || !(api->capabilities & AX_CAP_SYSTEM_SERVICES) ||
      !api->query_service || !(api->capabilities & AX_CAP_MEMORY) ||
      !(api->capabilities & AX_CAP_FILE_SEEK) || !api->mem_alloc || !api->mem_free ||
      !api->file_read || !api->file_write || !api->file_seek || !api->file_close)
    return AX_E_UNAVAILABLE;
  const struct axp_backend backend = {(void*)api, allocate, release, open_file,
                                      close_file, read_at,  write_at};
  return axp_create_with_backend(config, &backend, out);
}

ax_status axp_create_lazy(const struct ax_api* api, const struct axp_config* config,
                          struct axp_store** out) {
  if (!out)
    return AX_E_ARGUMENT;
  *out = 0;
  if (!api || api->magic != AX_API_MAGIC || api->major != 1 || api->minor < 8 ||
      api->size < AX_API_V1_8_BYTES || !(api->capabilities & AX_CAP_SYSTEM_SERVICES) ||
      !api->query_service || !(api->capabilities & AX_CAP_MEMORY) ||
      !(api->capabilities & AX_CAP_FILE_SEEK) || !api->mem_alloc || !api->mem_free ||
      !api->file_read || !api->file_write || !api->file_seek || !api->file_close)
    return AX_E_UNAVAILABLE;
  struct ax_service service = {.size = sizeof(service)};
  ax_status status = aspex_query_service(api, AX_SERVICE_TRANSIENT_FILES, 1, &service);
  if (status)
    return status;
  if (service.id != AX_SERVICE_TRANSIENT_FILES || service.version != 1 ||
      service.table_bytes < sizeof(struct ax_transient_api) || !service.table ||
      service.context != api->context)
    return AX_E_ABI;
  const struct ax_transient_api* temporary = service.table;
  if (temporary->size < sizeof(*temporary) || !temporary->open)
    return AX_E_ABI;
  const struct axp_backend backend = {(void*)api, allocate, release, open_file,
                                      close_file, read_at,  write_at};
  return axp_create_lazy_with_backend(config, &backend, out);
}
