/* Production file installer + AXF journal with explicit original-service seams.
 * FAT/BOT and original ARM adapters have their own independent acceptance. */
#include "internal.h"
#include "aspex_boot.h"
#include "ax_catalog_runtime.h"
#include "ax_platform.h"
#include "ax_exchange.h"
#include "ax_transfer.h"
#include "private.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>

struct stored {
  uint32_t id, bytes;
  uint8_t* data;
  int present;
};
struct handle {
  struct stored* file;
  uint32_t at;
  int write;
};
static struct {
  struct stored files[24];
  struct handle handles[8];
  struct ax_service_scope scope;
  unsigned live, writes, projections, source_closes, phases;
  unsigned maximum_live, prepare_calls;
  uint32_t allocation_limit, maximum_allocation;
  int projection_failure, read_failure, container_mode, import_failure, prepare_failure;
  uint16_t imported_name[8];
} state;
static struct ax_stock_app imported_app;
struct ax_exchange_file {
  uint8_t* data;
  uint32_t bytes, at;
  int opened;
};
static struct ax_exchange_file input;
static struct stored* find(uint32_t id, int create) {
  struct stored* empty = 0;
  for (unsigned i = 0; i < 24; ++i) {
    if (state.files[i].present && state.files[i].id == id)
      return &state.files[i];
    if (!state.files[i].present && !empty)
      empty = &state.files[i];
  }
  if (!create)
    return 0;
  assert(empty);
  *empty = (struct stored){.id = id, .present = 1};
  return empty;
}
static int32_t opened(void* context, uint32_t id, int write) {
  (void)context;
  struct stored* file = find(id, write);
  if (!file)
    return AXL_E_NOFILE;
  for (int32_t i = 1; i < 8; ++i)
    if (!state.handles[i].file) {
      state.handles[i] = (struct handle){file, 0, write};
      if (write) {
        free(file->data);
        file->data = 0;
        file->bytes = 0;
        ++state.writes;
      }
      return i;
    }
  abort();
}
static int32_t reading(void* context, int32_t fd, void* data, uint32_t bytes) {
  (void)context;
  assert(fd > 0 && fd < 8 && state.handles[fd].file);
  struct handle* h = &state.handles[fd];
  if (bytes > h->file->bytes - h->at)
    bytes = h->file->bytes - h->at;
  if (bytes)
    axl_copy(data, h->file->data + h->at, bytes);
  h->at += bytes;
  return (int32_t)bytes;
}
static int32_t writing(void* context, int32_t fd, const void* data, uint32_t bytes) {
  (void)context;
  assert(fd > 0 && fd < 8 && state.handles[fd].file && state.handles[fd].write);
  struct handle* h = &state.handles[fd];
  assert(bytes <= UINT32_MAX - h->at);
  uint32_t count = h->at + bytes;
  uint8_t* grown = realloc(h->file->data, count);
  assert(grown || !count);
  h->file->data = grown;
  if (bytes)
    axl_copy(grown + h->at, data, bytes);
  h->file->bytes = h->at = count;
  return (int32_t)bytes;
}
static int32_t closed(void* context, int32_t fd) {
  (void)context;
  assert(fd > 0 && fd < 8 && state.handles[fd].file);
  state.handles[fd] = (struct handle){0};
  return 0;
}
static void* allocated(void* context, uint32_t bytes) {
  (void)context;
  if (bytes > state.maximum_allocation)
    state.maximum_allocation = bytes;
  if (state.allocation_limit && bytes > state.allocation_limit)
    return 0;
  if (state.maximum_live && state.live >= state.maximum_live)
    return 0;
  void* data = malloc(bytes);
  if (data)
    ++state.live;
  return data;
}
static void released(void* context, void* data) {
  (void)context;
  assert(data && state.live);
  --state.live;
  free(data);
}
static int32_t published(void* context, void* data, uint32_t bytes) {
  (void)context;
  assert(data && bytes);
  return 0;
}
static int32_t synced(void* context) {
  (void)context;
  return 0;
}
const struct axl_io ax_stock_io = {0,         opened,   reading,   writing, closed,
                                   allocated, released, published, synced};
const struct ax_api ax_services = {.magic = AX_API_MAGIC,
                                   .major = 1,
                                   .minor = AX_ABI_MINOR,
                                   .size = sizeof(struct ax_api),
                                   .firmware_revision = AX_REV19148,
                                   .capabilities = AXL_CAPS};
struct ax_service_scope* ax_resource_scope(void* context) {
  return context == &state.scope ? &state.scope : 0;
}
ax_status ax_exchange_scope_volume(struct ax_service_scope* scope, struct ax_exchange** out) {
  assert(scope == &state.scope);
  *out = (void*)&state;
  return AX_OK;
}
ax_status ax_exchange_file_open(struct ax_exchange* volume, const char* path, ax_u32 flags,
                                struct ax_exchange_file** out) {
  assert(volume == (void*)&state && path && flags == AX_EXCHANGE_OPEN_READ && !input.opened);
  input.at = 0;
  input.opened = 1;
  *out = &input;
  return AX_OK;
}
ax_status ax_exchange_file_read(struct ax_exchange_file* f, void* data, ax_u32 bytes,
                                ax_u32* count) {
  assert(f == &input && f->opened);
  if (state.read_failure)
    return AX_E_IO;
  if (bytes > f->bytes - f->at)
    bytes = f->bytes - f->at;
  if (bytes)
    axl_copy(data, f->data + f->at, bytes);
  f->at += bytes;
  *count = bytes;
  return AX_OK;
}
ax_status ax_exchange_file_seek(struct ax_exchange_file* f, ax_i32 offset, ax_u32 origin,
                                ax_u32* position) {
  assert(f == &input && f->opened && origin == AX_SEEK_SET && offset >= 0);
  if ((ax_u32)offset > f->bytes)
    return AX_E_RANGE;
  *position = f->at = (ax_u32)offset;
  return AX_OK;
}
ax_status ax_exchange_file_size(struct ax_exchange_file* f, ax_u32* bytes) {
  assert(f == &input && f->opened);
  *bytes = f->bytes;
  return AX_OK;
}
ax_status ax_exchange_file_close(struct ax_exchange_file* f) {
  assert(f == &input && f->opened);
  f->opened = 0;
  ++state.source_closes;
  return AX_OK;
}
int32_t ax_catalog_sync_one(const struct axl_io* io, const struct ax_api* api, uint32_t id) {
  assert(io == &ax_stock_io && api == &ax_services && id == 9);
  ++state.projections;
  return state.projection_failure;
}
int32_t ax_catalog_sync(const struct axl_io* io, const struct ax_api* api) {
  assert(io == &ax_stock_io && api == &ax_services);
  return 0;
}
int32_t ax_stock_storage_sync(void) {
  return 0;
}
ax_status ax_storage_status(void* context, struct ax_storage_status* out) {
  (void)context;
  (void)out;
  return AX_E_UNAVAILABLE;
}
ax_status ax_storage_create(void* context, ax_u32 sectors) {
  (void)context;
  (void)sectors;
  return AX_E_UNAVAILABLE;
}
ax_status ax_storage_transfer(void* context) {
  (void)context;
  return AX_E_UNAVAILABLE;
}
ax_i32 ax_stock_file_open(const ax_u16* name, const char* mode) {
  (void)name;
  (void)mode;
  abort();
}
ax_i32 ax_stock_file_write(ax_i32 fd, const void* data, ax_u32 bytes) {
  (void)fd;
  (void)data;
  (void)bytes;
  abort();
}
ax_i32 ax_stock_file_close(ax_i32 fd) {
  (void)fd;
  abort();
}
int32_t ax_catalog_inspect_distribution(const struct axl_io* io, const struct ax_api* api,
                                        const void* data, uint32_t bytes,
                                        struct ax_catalog_distribution_view* view) {
  (void)io;
  (void)api;
  assert(state.container_mode && data && bytes == 64 && state.live == 1);
  *view = (struct ax_catalog_distribution_view){
      .wire = 1, .header = {.app_id = 42, .version = 0x10000, .abi = 0x10006}};
  axl_copy(view->name, (const uint8_t*)data + 8, 10);
  return AXL_OK;
}
int32_t ax_catalog_import_message(const struct axl_io* io, const struct ax_api* api,
                                  const void* data, uint32_t bytes) {
  (void)io;
  (void)api;
  assert(state.container_mode && data && bytes == 64 && state.live == 1);
  if (state.import_failure)
    return state.import_failure;
  /* The original registration boundary owns the imported name/body; it never
   * borrows the incoming transfer after this call returns. */
  axl_copy(state.imported_name, (const uint8_t*)data + 8, 10);
  return AXL_OK;
}
int32_t ax_catalog_import_typed(const struct axl_io* io, const struct ax_api* api,
                                const uint16_t* name, const void* data, uint32_t bytes) {
  (void)io;
  (void)api;
  (void)name;
  (void)data;
  (void)bytes;
  abort();
}
uint32_t ax_catalog_name_utf16(uint16_t out[32], const char* text, uint32_t bytes) {
  (void)out;
  (void)text;
  (void)bytes;
  abort();
}
struct ax_stock_app* ax_catalog_find_name(const uint16_t* name) {
  assert(state.container_mode && name);
  for (unsigned index = 0; index < 5; ++index)
    assert(name[index] == state.imported_name[index]);
  return &imported_app;
}
int32_t ax_catalog_prepare_launch(const struct axl_io* io, const struct ax_api* api,
                                  struct ax_stock_app* app) {
  (void)io;
  (void)api;
  assert(state.container_mode && app == &imported_app && input.opened);
  ++state.prepare_calls;
  /* A small original heap cannot hold transport and executable allocations
   * together. A real SEAL failure must still leave the source retryable. */
  void* image = allocated(0, 80);
  if (!image)
    return AXL_E_RESOURCE;
  released(0, image);
  return state.prepare_failure;
}
int32_t ax_catalog_install_distribution(const struct axl_io* io, const struct ax_api* api,
                                        void** container, uint32_t bytes,
                                        const uint16_t* typed_name) {
  (void)typed_name;
  assert(container && *container);
  int32_t status = ax_catalog_import_message(io, api, *container, bytes);
  if (status)
    return status;
  struct ax_stock_app* app = ax_catalog_find_name(state.imported_name);
  released(0, *container);
  *container = NULL;
  return ax_catalog_prepare_launch(io, api, app);
}
int32_t axl_native_call(uintptr_t entry, const struct ax_api* api, const struct ax_call* call,
                        struct ax_result* result, uintptr_t stack, struct axl_trace* trace) {
  (void)entry;
  (void)api;
  (void)call;
  (void)result;
  (void)stack;
  (void)trace;
  abort();
}
static void progress(void* context, ax_u32 phase, ax_u32 done, ax_u32 total) {
  assert(context == &state && (!total || done <= total));
  state.phases |= 1u << phase;
}
static void load(const char* path) {
  assert(!input.opened);
  free(input.data);
  FILE* file = fopen(path, "rb");
  assert(file && fseek(file, 0, SEEK_END) == 0);
  long length = ftell(file);
  assert(length >= AXRT_HEADER_BYTES && length < 100000);
  input.bytes = (uint32_t)length;
  input.data = malloc(input.bytes);
  assert(input.data && fseek(file, 0, SEEK_SET) == 0 &&
         fread(input.data, 1, input.bytes, file) == input.bytes && fclose(file) == 0);
}
int main(int argc, char** argv) {
  assert(argc == 3);
  load(argv[2]);
  struct ax_package_info description;
  uint8_t* description_bytes = (uint8_t*)&description;
  for (unsigned i = 0; i < sizeof(description); ++i)
    description_bytes[i] = 0xA5;
  description.size = sizeof(description);
  assert(ax_storage_services.describe(NULL, "/Apps/missing.axf", &description) == AX_E_ARGUMENT);
  assert(description.size == sizeof(description));
  for (unsigned i = sizeof(description.size); i < sizeof(description); ++i)
    assert(!description_bytes[i]);
  state.allocation_limit = 1024;
  assert(ax_storage_services.describe(&state.scope, "/Apps/large.axf", &description) == AX_OK);
  assert(state.maximum_allocation <= 1024 && description.package.app_id == 9);
  struct ax_install_info info;
  assert(ax_storage_services.install(&state.scope, "/Apps/large.axf", &info) == AX_E_ARGUMENT);
  struct axl_image image = {0};
  assert(ax_platform_load(&state.scope, "/Apps/large.axf", &ax_services, &image) == AXL_E_RESOURCE);
  assert(!image.allocation && !state.live && !input.opened && !state.writes);
  state.allocation_limit = 0;
  load(argv[1]);
  assert(ax_platform_load(&state.scope, "/anywhere/renamed.axf", &ax_services, &image) == AXL_OK);
  assert(image.allocation && state.live == 1 && !input.opened && !state.writes);
  assert(axl_unload(&ax_stock_io, &image) == AXL_OK && !state.live);
  /* A current caller receives an icon extension; an old caller is bounded by
   * its explicit capacity and retains its trailing canary. */
  union {
    struct ax_package_info alignment;
    uint8_t bytes[sizeof(struct ax_package_info) + 16];
  } old;
  for (unsigned i = 0; i < sizeof(old.bytes); ++i)
    old.bytes[i] = 0xA5;
  struct ax_package_info* legacy = (struct ax_package_info*)old.bytes;
  legacy->size = AX_PACKAGE_V1_6_BYTES;
  assert(ax_storage_services.describe(&state.scope, "/Apps/app.axf", legacy) == AX_OK);
  for (unsigned i = AX_PACKAGE_V1_6_BYTES; i < sizeof(old.bytes); ++i)
    assert(old.bytes[i] == 0xA5);
  axl_w32(input.data + 16, 0x10008);
  axl_w32(input.data + 84, 0);
  axl_w32(input.data + 84, ~axl_crc(~0u, input.data, input.bytes));
  assert(ax_storage_services.describe(&state.scope, "/Apps/future.axf", &description) == AX_E_ABI);
  assert(description.minimum_abi == 0x10008 && !state.live && !state.writes);
  load(argv[1]);
  input.data[88] ^= 1;
  assert(ax_storage_services.inspect(&state.scope, "/Apps/corrupt.axf", &info) == AX_E_TYPE &&
         info.detail == AXL_E_CRC && !state.writes);
  assert(ax_platform_load(&state.scope, "/Apps/corrupt.axf", &ax_services, &image) == AXL_E_CRC);
  assert(!image.allocation && !state.live && !input.opened);
  state.read_failure = 1;
  assert(ax_storage_services.inspect(&state.scope, "/Apps/read-error.axf", &info) == AX_E_IO);
  assert(!input.opened && !state.live);
  state.read_failure = 0;
  assert(ax_storage_services.install_progress(&state.scope, "/Apps/corrupt.axf", &info, progress,
                                              &state) == AX_E_TYPE);
  assert(!(state.phases & (1u << AX_INSTALL_COMPLETE)) && !state.writes);
  free(input.data);
  puts("PASS: direct FAT loader, bounded metadata, old ABI bounds, OOM, CRC and read cleanup");
  return 0;
}

ax_status ax_storage_resize(void* context, ax_u32 sectors) {
  (void)context;
  (void)sectors;
  return AX_E_UNAVAILABLE;
}
ax_status ax_storage_original_space(void* context, struct ax_storage_space* space) {
  (void)context;
  (void)space;
  return AX_E_UNAVAILABLE;
}
