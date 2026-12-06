#include "ax_exchange.h"
#include "stock_services.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static ax_u8* data;
static ax_u32 live, mounts, closes;
static const ax_u32 size = AX_EXCHANGE_HEADER_BYTES + 8192u * 512u;
static void* allocate(ax_u32 bytes) {
  void* value = malloc(bytes);
  if (value)
    live++;
  return value;
}
static void release(void* pointer) {
  if (pointer) {
    assert(live);
    live--;
  }
  free(pointer);
}
static ax_status read_at(void* context, ax_u32 offset, void* bytes, ax_u32 length) {
  (void)context;
  if (offset > size || length > size - offset)
    return AX_E_IO;
  // Bounds are asserted above; C11 Annex K is unavailable on the host test libc.
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(bytes, data + offset, length);
  return AX_OK;
}
static ax_status write_at(void* context, ax_u32 offset, const void* bytes, ax_u32 length) {
  (void)context;
  if (offset > size || length > size - offset)
    return AX_E_IO;
  // Bounds are asserted above; C11 Annex K is unavailable on the host test libc.
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(data + offset, bytes, length);
  return AX_OK;
}
static ax_status sync_at(void* context) {
  (void)context;
  return AX_OK;
}
static ax_u32 size_at(void* context) {
  (void)context;
  return size;
}
static const struct ax_exchange_backend disk = {0,       read_at,  write_at, sync_at,
                                                size_at, allocate, release};
ax_status ax_exchange_stock_open(ax_u32 sectors, struct ax_exchange** volume) {
  assert(!sectors);
  mounts++;
  return ax_exchange_open(&disk, volume);
}
ax_status ax_exchange_stock_close(struct ax_exchange* volume) {
  closes++;
  return ax_exchange_close(volume);
}
static const struct ax_resource_backend resources = {.allocate = allocate, .release = release};
int main(void) {
  data = calloc(1, size);
  assert(data);
  assert(ax_exchange_format(&disk, 8192) == AX_OK);
  struct ax_service_scope parent, child;
  ax_resource_scope_begin(&parent, 1, &resources);
  parent.paths = &ax_exchange_resources;
  ax_resource_scope_begin(&child, 42, &resources);
  assert(ax_services_share_volume(&child, &parent) == AX_OK);
  assert(ax_services_share_volume(&parent, &child) == AX_E_ARGUMENT);
  assert(ax_services_end(&parent) == AX_E_BUSY);
  ax_i32 token = ax_app_file_open_named(&child, "私有.bin", AX_FILE_REPLACE);
  assert(token > 0 && mounts == 1 && child.path_volume == parent.path_volume);
  assert(ax_app_file_write(&child, token, "persistent", 10) == 10);
  assert(ax_exchange_host_begin(parent.path_volume) == AX_E_BUSY);
  assert(ax_services_end(&child) == AX_OK && !closes && !parent.child_scopes);
  assert(ax_app_file_read(&child, token, data, 1) == AX_E_HANDLE);
  ax_resource_scope_begin(&child, 42, &resources);
  assert(ax_services_share_volume(&child, &parent) == AX_OK);
  /* Legacy workspace and named functions now share the stable FAT private path. */
  ax_i32 current = ax_app_file_open_workspace(&child, "私有.bin", AX_FILE_READ);
  assert(current > token && mounts == 1);
  char bytes[16];
  assert(ax_app_file_read(&child, current, bytes, sizeof bytes) == 10);
  assert(!memcmp(bytes, "persistent", 10));
  assert(ax_app_file_read(&child, token, bytes, 1) == AX_E_HANDLE);
  assert(ax_app_file_close(&child, current) == AX_OK);
  current = ax_app_file_open(&child, 256, AX_FILE_WRITE);
  assert(current > 0 && ax_app_file_write(&child, current, "slot", 4) == 4);
  assert(ax_app_file_close(&child, current) == AX_OK);
  struct ax_path_info info;
  assert(ax_path_services.stat(&parent, "/Data/0000002A/私有.bin", &info) == AX_OK &&
         info.bytes == 10);
  assert(ax_path_services.stat(&parent, "/Data/0000002A/slot-00000100.dat", &info) == AX_OK &&
         info.bytes == 4);
  assert(ax_app_file_open_named(&parent, "私有.bin", AX_FILE_READ) == AX_E_NOT_FOUND);
  assert(ax_app_file_open_named(&child, "../escape", AX_FILE_WRITE) == AX_E_ARGUMENT);
  assert(ax_services_end(&child) == AX_OK);
  assert(ax_exchange_host_begin(parent.path_volume) == AX_OK);
  assert(ax_services_end(&parent) == AX_E_BUSY && ax_resource_scope(&parent));
  assert(ax_exchange_host_eject(parent.path_volume) == AX_OK);
  assert(ax_exchange_host_end(parent.path_volume) == AX_OK);
  assert(ax_services_end(&parent) == AX_OK && !live);
  assert(ax_services_end(&parent) == AX_OK);
  free(data);
  puts("scope storage: stable FAT private data, workspace compatibility, shared mount, "
       "parent lifetime, session tokens and USB ownership passed");
  return 0;
}
