/* SPDX-License-Identifier: MIT. Real FatFs + runtime scope + SDK adapter. */
#include "aspex_paged.h"
#include "aspex_transient_service.h"
#include "ax_exchange.h"
#include "stock_services.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static ax_u8* disk_data;
static ax_u32 live, unlinks, closes, fail_sync, backend_write_bytes;
static ax_status unlink_fault, close_fault;
static char last_path[40];
static const ax_u32 disk_bytes = AX_EXCHANGE_HEADER_BYTES + 8192u * 512u;
static void* allocate(ax_u32 bytes) {
  void* p = malloc(bytes);
  if (p)
    ++live;
  return p;
}
static void release(void* p) {
  if (p) {
    assert(live);
    --live;
    free(p);
  }
}
static ax_status read_disk(void* context, ax_u32 offset, void* out, ax_u32 count) {
  (void)context;
  if (offset > disk_bytes || count > disk_bytes - offset)
    return AX_E_IO;
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(out, disk_data + offset, count);
  return AX_OK;
}
static ax_status write_disk(void* context, ax_u32 offset, const void* in, ax_u32 count) {
  (void)context;
  if (offset > disk_bytes || count > disk_bytes - offset)
    return AX_E_IO;
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(disk_data + offset, in, count);
  backend_write_bytes += count;
  return AX_OK;
}
static ax_status sync_disk(void* context) {
  (void)context;
  return fail_sync && !--fail_sync ? AX_E_IO : AX_OK;
}
static ax_u32 size_disk(void* context) {
  (void)context;
  return disk_bytes;
}
static const struct ax_exchange_backend disk = {0,         read_disk, write_disk, sync_disk,
                                                size_disk, allocate,  release};
ax_status ax_exchange_stock_open(ax_u32 sectors, struct ax_exchange** volume) {
  assert(!sectors);
  return ax_exchange_open(&disk, volume);
}
ax_status ax_exchange_stock_close(struct ax_exchange* volume) {
  return ax_exchange_close(volume);
}
static const struct ax_resource_backend memory = {.allocate = allocate, .release = release};
static struct ax_path_backend paths;
static ax_status open_path(void* context, const char* path, ax_u32 flags, void** out) {
  if (flags & AX_PATH_EXCLUSIVE) {
    assert(flags == (AX_PATH_READ | AX_PATH_WRITE | AX_PATH_CREATE | AX_PATH_EXCLUSIVE));
    assert(strlen(path) < sizeof(last_path));
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    memcpy(last_path, path, strlen(path) + 1);
  }
  return ax_exchange_resources.open(context, path, flags, out);
}
static ax_status close_path(void* stream) {
  ++closes;
  ax_status status = ax_exchange_resources.close(stream);
  return close_fault ? close_fault : status;
}
static ax_status unlink_path(void* context, const char* path) {
  ++unlinks;
  return unlink_fault ? unlink_fault : ax_exchange_resources.unlink(context, path);
}
static const struct ax_transient_api temporary = {sizeof(temporary), ax_app_transient_open};
static ax_status query(void* context, ax_u32 id, ax_u32 version, struct ax_service* out) {
  assert(id == AX_SERVICE_TRANSIENT_FILES && version == 1);
  *out = (struct ax_service){sizeof(*out),      id,         version, AX_SERVICE_UI_THREAD,
                             sizeof(temporary), &temporary, context};
  return AX_OK;
}
static struct ax_api api_for(struct ax_service_scope* scope) {
  return (struct ax_api){.magic = AX_API_MAGIC,
                         .major = 1,
                         .minor = 8,
                         .size = sizeof(struct ax_api),
                         .capabilities = AX_CAP_SYSTEM_SERVICES | AX_CAP_MEMORY | AX_CAP_FILE_SEEK,
                         .context = scope,
                         .mem_alloc = ax_app_mem_alloc,
                         .mem_free = ax_app_mem_free,
                         .file_read = ax_app_file_read,
                         .file_write = ax_app_file_write,
                         .file_seek = ax_app_file_seek,
                         .file_close = ax_app_file_close,
                         .query_service = query};
}
static void begin(struct ax_service_scope* parent, struct ax_service_scope* child) {
  ax_resource_scope_begin(parent, 1, &memory);
  parent->paths = &paths;
  ax_resource_scope_begin(child, 42, &memory);
  assert(ax_services_share_volume(child, parent) == AX_OK);
}
static void rejected_io(struct ax_service_scope* scope, ax_i32 token) {
  char b = 0;
  assert(ax_app_file_read(scope, token, &b, 1) == AX_E_HANDLE);
  assert(ax_app_file_write(scope, token, &b, 1) == AX_E_HANDLE);
  assert(ax_app_file_seek(scope, token, 0, AX_SEEK_SET) == AX_E_HANDLE);
  assert(ax_app_file_size(scope, token) == AX_E_HANDLE);
}
static void clean_and_collision(void) {
  struct ax_service_scope parent, child;
  begin(&parent, &child);
  struct ax_api api = api_for(&child);
  struct axp_config c = {sizeof(c), 65536 + 17, 1024, 2, 8192};
  struct axp_store* s = NULL;
  api.minor = 7;
  assert(axp_create(&api, &c, &s) == AX_E_UNAVAILABLE && !s && !live);
  api.minor = 8;
  assert(axp_create(&api, &c, &s) == AX_OK);
  assert(!strncmp(last_path, "/System/Temp/A0000002A-", 22));
  ax_u8 input[1031], output[1031];
  for (unsigned i = 0; i < sizeof(input); ++i)
    input[i] = (ax_u8)(i * 37u);
  ax_u32 done;
  for (ax_u32 offset = 0; offset + sizeof(input) <= c.logical_bytes; offset += 1019)
    assert(axp_write(s, offset, input, sizeof(input), &done) == AX_OK && done == sizeof(input));
  assert(axp_flush(s) == AX_OK);
  assert(ax_exchange_host_begin(parent.path_volume) == AX_E_BUSY);
  assert(axp_read(s, 61140, output, sizeof(output), &done) == AX_OK && done == sizeof(output));
  assert(!memcmp(input, output, 1019));
  /* Intentional abandonment exercises scope-owned cache + backstore cleanup. */
  assert(ax_services_end(&child) == AX_OK);
  struct ax_path_info info;
  assert(ax_path_services.stat(&parent, last_path, &info) == AX_E_NOT_FOUND);
  assert(ax_services_end(&parent) == AX_OK && !live);

  begin(&parent, &child);
  /* A preexisting reserved-name collision is never truncated or deleted. */
  const char* collision = "/System/Temp/A0000002A-00000001.TMP";
  ax_i32 existing =
      ax_path_services.open(&parent, collision, AX_PATH_READ | AX_PATH_WRITE | AX_PATH_CREATE);
  assert(existing > 0);
  assert(ax_app_file_write(&parent, existing, "keep", 4) == 4);
  assert(ax_app_file_close(&parent, existing) == AX_OK);
  parent.next_token = 1; /* Fixture deliberately forces the exact collision. */
  ax_i32 transient = ax_app_transient_open(&child);
  assert(transient == 2);
  assert(ax_app_file_close(&child, transient) == AX_OK);
  assert(ax_path_services.stat(&parent, collision, &info) == AX_OK && info.bytes == 4);
  assert(ax_path_services.unlink(&parent, collision) == AX_OK);
  assert(ax_services_end(&child) == AX_OK);
  assert(ax_services_end(&parent) == AX_OK && !live);
}
static void cleanup_errors(void) {
  struct ax_service_scope parent, child;
  begin(&parent, &child);
  ax_i32 token = ax_app_transient_open(&child);
  assert(token > 0);
  close_fault = AX_E_IO;
  ax_u32 before_close = closes;
  assert(ax_app_file_close(&child, token) == AX_E_IO);
  close_fault = AX_OK;
  rejected_io(&child, token);
  assert(closes == before_close + 1);
  /* Deletion already succeeded, but original close error was still reported.
   * A retry retires its marker without another stream close or path deletion. */
  ax_u32 before_unlink = unlinks;
  assert(ax_app_file_close(&child, token) == AX_OK);
  assert(closes == before_close + 1 && unlinks == before_unlink);

  token = ax_app_transient_open(&child);
  assert(token > 0);
  unlink_fault = AX_E_IO;
  assert(ax_app_file_close(&child, token) == AX_E_IO);
  rejected_io(&child, token);
  before_close = closes;
  before_unlink = unlinks;
  assert(ax_services_end(&child) == AX_E_IO && !ax_resource_scope(&child));
  assert(!parent.child_scopes && closes == before_close && unlinks == before_unlink + 1);
  unlink_fault = AX_OK;
  struct ax_path_info info;
  assert(ax_path_services.stat(&parent, last_path, &info) == AX_OK);
  assert(ax_exchange_host_begin(parent.path_volume) == AX_OK);
  assert(ax_exchange_host_eject(parent.path_volume) == AX_OK);
  assert(ax_exchange_host_end(parent.path_volume) == AX_OK);
  before_unlink = unlinks;
  assert(ax_services_end(&child) == AX_OK && unlinks == before_unlink);
  assert(ax_path_services.stat(&parent, last_path, &info) == AX_OK);
  /* Test fixture explicitly removes the confirmed orphan after checking no
   * automatic deletion followed the host exposure. */
  assert(ax_path_services.unlink(&parent, last_path) == AX_OK);
  assert(ax_services_end(&parent) == AX_OK && !live);
}
static void actual_dirty_media(void) {
  struct ax_service_scope parent, child;
  begin(&parent, &child);
  ax_i32 token = ax_app_transient_open(&child);
  assert(token > 0 && ax_app_file_write(&child, token, "dirty", 5) == 5);
  fail_sync = 1; /* Actual exchange durability failure: recovery owner persists. */
  assert(ax_app_file_close(&child, token) == AX_E_IO);
  rejected_io(&child, token);
  ax_u32 before_close = closes, before_unlink = unlinks;
  assert(ax_services_end(&child) == AX_E_IO && !ax_resource_scope(&child));
  assert(closes == before_close && unlinks == before_unlink + 1);
  struct ax_path_info info;
  assert(ax_path_services.stat(&parent, last_path, &info) == AX_OK);
  struct ax_exchange_status status;
  assert(ax_exchange_get_status(parent.path_volume, &status) == AX_OK && status.dirty);
  assert(ax_services_end(&parent) == AX_OK && !live);
}
static void compact_backing_cost(void) {
  struct ax_service_scope parent, child;
  begin(&parent, &child);
  struct ax_api api = api_for(&child);
  struct axp_config c = {sizeof(c), 1024u * 1024u, 4096, 2, 16384};
  struct axp_store* store = NULL;
  assert(axp_create(&api, &c, &store) == AX_OK);
  ax_u32 before = backend_write_bytes, completed;
  ax_u8 byte = 0xc7;
  assert(axp_write(store, c.logical_bytes - 1u, &byte, 1, &completed) == AX_OK && completed == 1);
  assert(axp_flush(store) == AX_OK);
  ax_u32 first_cost = backend_write_bytes - before;
  struct ax_path_info info;
  assert(ax_path_services.stat(&child, last_path, &info) == AX_OK && info.bytes == 4096);
  struct axp_stats stats = {.size = sizeof(stats)};
  assert(axp_get_stats(store, &stats) == AX_OK && stats.backed_pages == 1 &&
         stats.write_bytes == 4096);
  /* The whole FAT/container boundary includes allocation, directory and
   * durability-header writes, and still cannot contain a one-MiB gap fill. */
  assert(first_cost >= 4096 && first_cost < 65536);
  before = backend_write_bytes;
  byte = 0x2e;
  assert(axp_write(store, c.logical_bytes - 1u, &byte, 1, &completed) == AX_OK);
  assert(axp_flush(store) == AX_OK);
  ax_u32 rewrite_cost = backend_write_bytes - before;
  assert(rewrite_cost >= 4096 && rewrite_cost < 65536);
  assert(axp_destroy(&store) == AX_OK);
  assert(ax_services_end(&child) == AX_OK);
  assert(ax_services_end(&parent) == AX_OK && !live);
  printf("backing-cost: {\"logical_bytes\":1048576,\"modified_bytes\":1,"
         "\"page_bytes\":4096,\"backstore_bytes\":4096,\"library_write_bytes_per_flush\":4096,"
         "\"container_first_write_bytes\":%u,\"container_rewrite_bytes\":%u,"
         "\"physical_nand_writes_measured\":false}\n",
         first_cost, rewrite_cost);
}
static void interrupted_scope_end(void) {
  struct ax_service_scope scope;
  ax_resource_scope_begin(&scope, 42, &memory);
  scope.paths = &paths;
  ax_i32 token = ax_app_transient_open(&scope);
  assert(token > 0);
  unlink_fault = AX_E_IO;
  assert(ax_app_file_close(&scope, token) == AX_E_IO);
  unlink_fault = AX_OK;
  /* Deliberately bypass the service guard to simulate an unexpected lower
   * layer owner change. Never retain a pathname action across this boundary. */
  assert(ax_exchange_host_begin(scope.path_volume) == AX_OK);
  ax_u32 before_unlink = unlinks;
  assert(ax_services_end(&scope) == AX_E_BUSY && ax_resource_scope(&scope));
  assert(unlinks == before_unlink + 1);
  assert(ax_exchange_host_eject(scope.path_volume) == AX_OK);
  assert(ax_exchange_host_end(scope.path_volume) == AX_OK);
  before_unlink = unlinks;
  assert(ax_services_end(&scope) == AX_E_IO && !ax_resource_scope(&scope));
  assert(unlinks == before_unlink && !live);
  ax_resource_scope_begin(&scope, 42, &memory);
  scope.paths = &paths;
  struct ax_path_info info;
  assert(ax_path_services.stat(&scope, last_path, &info) == AX_OK);
  assert(ax_path_services.unlink(&scope, last_path) == AX_OK);
  assert(ax_services_end(&scope) == AX_OK && !live);
}

static void lazy_scope_ownership(void) {
  struct ax_service_scope parent, child;
  begin(&parent, &child);
  struct ax_api api = api_for(&child);
  struct axp_config c = {sizeof(c), 4096, 512, 1, 4096};
  struct axp_store* s = NULL;
  /* Mount through the real default path before isolating lazy I/O counters. */
  assert(axp_create(&api, &c, &s) == AX_OK && axp_destroy(&s) == AX_OK);
  ax_u32 before_writes = backend_write_bytes, before_closes = closes, before_unlinks = unlinks;
  api.minor = 7;
  assert(axp_create_lazy(&api, &c, &s) == AX_E_UNAVAILABLE && !s);
  api.minor = 8;
  assert(axp_create_lazy(&api, &c, &s) == AX_OK);
  ax_u32 done;
  ax_u8 byte = 0x73, result = 0;
  assert(axp_write(s, 0, &byte, 1, &done) == AX_OK && done == 1);
  assert(axp_read(s, 0, &result, 1, &done) == AX_OK && result == byte);
  assert(backend_write_bytes == before_writes && closes == before_closes &&
         unlinks == before_unlinks);
  assert(axp_destroy(&s) == AX_OK && !s);
  assert(backend_write_bytes == before_writes && closes == before_closes &&
         unlinks == before_unlinks);

  assert(axp_create_lazy(&api, &c, &s) == AX_OK);
  assert(axp_write(s, 0, &byte, 1, &done) == AX_OK);
  /* Deliberately change ownership below the caller contract. No lease exists
   * yet; first spill must obey the real Runtime's current host exclusion. */
  assert(ax_exchange_host_begin(parent.path_volume) == AX_OK);
  assert(axp_write(s, 512, &byte, 1, &done) == AX_E_BUSY && !done);
  struct axp_stats st = {.size = sizeof(st)};
  assert(axp_get_stats(s, &st) == AX_OK && st.dirty_pages == 1 && !st.backed_pages);
  assert(ax_exchange_host_eject(parent.path_volume) == AX_OK);
  assert(ax_exchange_host_end(parent.path_volume) == AX_OK);
  assert(axp_write(s, 512, &byte, 1, &done) == AX_OK && done == 1);
  assert(ax_exchange_host_begin(parent.path_volume) == AX_E_BUSY);
  assert(axp_read(s, 0, &result, 1, &done) == AX_OK && result == byte);
  assert(axp_destroy(&s) == AX_OK && !s);
  assert(ax_services_end(&child) == AX_OK);
  assert(ax_services_end(&parent) == AX_OK && !live);
}

int main(void) {
  disk_data = calloc(1, disk_bytes);
  assert(disk_data);
  assert(ax_exchange_format(&disk, 8192) == AX_OK);
  paths = ax_exchange_resources;
  paths.open = open_path;
  paths.close = close_path;
  paths.unlink = unlink_path;
  lazy_scope_ownership();
  clean_and_collision();
  cleanup_errors();
  interrupted_scope_end();
  compact_backing_cost();
  actual_dirty_media();
  free(disk_data);
  puts("paged runtime: real FatFs, scope cleanup, collision, closed tokens, dirty media, orphan "
       "boundary PASS");
  return 0;
}
