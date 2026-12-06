#include "stock_services.h"
#include "ax_exchange.h"

ax_status ax_exchange_scope_volume(struct ax_service_scope* scope, struct ax_exchange** out) {
  if (!ax_resource_scope(scope) || !out)
    return AX_E_UNAVAILABLE;
  if (scope->path_parent) {
    struct ax_service_scope* parent = ax_resource_scope(scope->path_parent);
    if (!parent)
      return AX_E_UNAVAILABLE;
    ax_status result = ax_exchange_scope_volume(parent, out);
    if (!result)
      scope->path_volume = *out;
    return result;
  }
  if (!scope->path_volume) {
    struct ax_exchange* opened = 0;
    ax_status status = ax_exchange_stock_open(0, &opened);
    if (status)
      return status;
    scope->path_volume = opened;
  }
  *out = scope->path_volume;
  return AX_OK;
}
static void copy_info(struct ax_path_info* out, const struct ax_exchange_info* in) {
  *out = (struct ax_path_info){in->size, in->attributes, in->modified_date, in->modified_time};
}
static ax_status open_file(void* context, const char* path, ax_u32 flags, void** out) {
  struct ax_exchange* exchange;
  ax_status status = ax_exchange_scope_volume(context, &exchange);
  if (status)
    return status;
  struct ax_exchange_file* file = 0;
  status = ax_exchange_file_open(exchange, path, flags, &file);
  *out = file;
  return status;
}
static ax_i32 read_file(void* file, void* data, ax_u32 bytes) {
  ax_u32 count = 0;
  ax_status status = ax_exchange_file_read(file, data, bytes, &count);
  return status ? status : count <= 0x7FFFFFFFu ? (ax_i32)count : AX_E_RANGE;
}
static ax_i32 write_file(void* file, const void* data, ax_u32 bytes) {
  ax_u32 count = 0;
  ax_status status = ax_exchange_file_write(file, data, bytes, &count);
  /* A successful partial write remains observable through fwrite/write. */
  return status ? status : count <= 0x7FFFFFFFu ? (ax_i32)count : AX_E_RANGE;
}
static ax_i32 seek_file(void* file, ax_i32 offset, ax_u32 origin) {
  ax_u32 position = 0;
  ax_status status = ax_exchange_file_seek(file, offset, origin, &position);
  return status ? status : position <= 0x7FFFFFFFu ? (ax_i32)position : AX_E_RANGE;
}
static ax_i32 size_file(void* file) {
  ax_u32 bytes = 0;
  ax_status status = ax_exchange_file_size(file, &bytes);
  return status ? status : bytes <= 0x7FFFFFFFu ? (ax_i32)bytes : AX_E_RANGE;
}
static ax_status close_file(void* file) {
  return ax_exchange_file_close(file);
}
static ax_status path_stat(void* context, const char* path, struct ax_path_info* out) {
  struct ax_exchange* exchange;
  ax_status status = ax_exchange_scope_volume(context, &exchange);
  if (status)
    return status;
  struct ax_exchange_info info;
  status = ax_exchange_stat(exchange, path, &info);
  if (!status)
    copy_info(out, &info);
  return status;
}
static ax_status directory_open(void* context, const char* path, void** out) {
  struct ax_exchange* exchange;
  ax_status status = ax_exchange_scope_volume(context, &exchange);
  if (status)
    return status;
  struct ax_exchange_dir* directory = 0;
  status = ax_exchange_dir_open(exchange, path, &directory);
  *out = directory;
  return status;
}
static ax_i32 directory_read(void* directory, struct ax_directory_entry* out) {
  struct ax_exchange_entry entry;
  ax_status status = ax_exchange_dir_read(directory, &entry);
  if (status)
    return status;
  copy_info(&out->info, &entry.info);
  for (ax_u32 i = 0; i < AX_PATH_NAME_BYTES; ++i) {
    out->name[i] = entry.name[i];
    if (!entry.name[i])
      return i ? 1 : 0;
  }
  out->name[AX_PATH_NAME_BYTES - 1] = 0;
  return AX_E_RANGE;
}
static ax_status directory_close(void* directory) {
  return ax_exchange_dir_close(directory);
}
static ax_status path_mkdir(void* context, const char* path) {
  struct ax_exchange* exchange;
  ax_status status = ax_exchange_scope_volume(context, &exchange);
  return status ? status : ax_exchange_mkdir(exchange, path);
}
static ax_status path_unlink(void* context, const char* path) {
  struct ax_exchange* exchange;
  ax_status status = ax_exchange_scope_volume(context, &exchange);
  return status ? status : ax_exchange_unlink(exchange, path);
}
static ax_status path_rename(void* context, const char* old_path, const char* new_path) {
  struct ax_exchange* exchange;
  ax_status status = ax_exchange_scope_volume(context, &exchange);
  return status ? status : ax_exchange_rename(exchange, old_path, new_path);
}
static ax_status end(void* context) {
  struct ax_service_scope* scope = context;
  if (!scope->path_volume)
    return AX_OK;
  if (scope->path_parent) {
    scope->path_volume = 0;
    return AX_OK;
  }
  ax_status status = ax_exchange_stock_close(scope->path_volume);
  if (status != AX_EXCHANGE_E_BUSY)
    scope->path_volume = 0;
  return status;
}
const struct ax_path_backend ax_exchange_resources = {open_file,      read_file,
                                                      write_file,     seek_file,
                                                      size_file,      close_file,
                                                      path_stat,      directory_open,
                                                      directory_read, directory_close,
                                                      path_mkdir,     path_unlink,
                                                      path_rename,    end};

_Static_assert(AX_PATH_NAME_BYTES == AX_EXCHANGE_NAME_BYTES, "FAT name representation");
_Static_assert(AX_E_BUSY == AX_EXCHANGE_E_BUSY && AX_E_DIRTY == AX_EXCHANGE_E_DIRTY &&
                   AX_E_RANGE == AX_EXCHANGE_E_RANGE && AX_E_NOT_FOUND == AX_EXCHANGE_E_NOT_FOUND &&
                   AX_E_EXISTS == AX_EXCHANGE_E_EXISTS && AX_E_NOT_DIR == AX_EXCHANGE_E_NOT_DIR &&
                   AX_E_READ_ONLY == AX_EXCHANGE_E_READ_ONLY &&
                   AX_E_NO_SPACE == AX_EXCHANGE_E_NO_SPACE,
               "storage error contract");
_Static_assert(AX_PATH_READ == AX_EXCHANGE_OPEN_READ && AX_PATH_WRITE == AX_EXCHANGE_OPEN_WRITE &&
                   AX_PATH_CREATE == AX_EXCHANGE_OPEN_CREATE &&
                   AX_PATH_TRUNCATE == AX_EXCHANGE_OPEN_TRUNCATE &&
                   AX_PATH_EXCLUSIVE == AX_EXCHANGE_OPEN_EXCLUSIVE &&
                   AX_PATH_APPEND == AX_EXCHANGE_OPEN_APPEND,
               "storage open flags");
