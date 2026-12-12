/* Production file installer + AXF journal with explicit original-service seams.
 * FAT/BOT and original ARM adapters have their own independent acceptance. */
#include "internal.h"
#include "aspex_boot.h"
#include "ax_catalog_runtime.h"
#include "ax_platform.h"
#include "ax_exchange.h"
#include "ax_transfer.h"
#include "ax_sha256.h"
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
  unsigned source_reads, source_bytes, source_highest, read_failure_call, short_read_call;
  unsigned source_seeks;
  uint32_t allocation_limit, maximum_allocation;
  int projection_failure, read_failure, container_mode, import_failure, prepare_failure;
  unsigned arms, cancels, original_opens, original_closes;
  ax_u32 original_at;
  int original_opened, close_failure, arm_failure;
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
  ++state.source_reads;
  state.source_bytes += bytes;
  if (f->at + bytes > state.source_highest)
    state.source_highest = f->at + bytes;
  if (state.read_failure || state.source_reads == state.read_failure_call)
    return AX_E_IO;
  if (bytes > f->bytes - f->at)
    bytes = f->bytes - f->at;
  if (state.source_reads == state.short_read_call && bytes)
    --bytes;
  if (bytes)
    axl_copy(data, f->data + f->at, bytes);
  f->at += bytes;
  *count = bytes;
  return AX_OK;
}
ax_status ax_exchange_file_seek(struct ax_exchange_file* f, ax_i32 offset, ax_u32 origin,
                                ax_u32* position) {
  assert(f == &input && f->opened && origin == AX_SEEK_SET && offset >= 0);
  ++state.source_seeks;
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
  return state.close_failure ? AX_E_IO : AX_OK;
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
  static const ax_u16 expected[] = {'A', 'X', 'M', 'H', '0', '.', 'a', 'x', 'f', 0};
  assert(!input.opened && !state.original_opened && mode[0] == 'r' && !mode[1]);
  for (unsigned i = 0; i < sizeof(expected) / sizeof(expected[0]); ++i)
    assert(name[i] == expected[i] || (i == 4 && name[i] == '1'));
  state.original_at = 0;
  state.original_opened = 1;
  ++state.original_opens;
  return 27;
}
ax_i32 ax_stock_file_size(ax_i32 fd) {
  assert(fd == 27 && state.original_opened);
  return (ax_i32)input.bytes;
}
ax_i32 ax_stock_file_seek(ax_i32 fd, ax_i32 offset, ax_u32 origin) {
  assert(fd == 27 && state.original_opened && origin == AX_SEEK_SET && offset >= 0);
  if ((ax_u32)offset > input.bytes)
    return AX_E_RANGE;
  state.original_at = (ax_u32)offset;
  return 0; /* Original seek reports status; it does not return the offset. */
}
ax_i32 ax_stock_file_read(ax_i32 fd, void* data, ax_u32 bytes) {
  assert(fd == 27 && state.original_opened && bytes <= input.bytes - state.original_at);
  if (state.read_failure)
    return AX_E_IO;
  axl_copy(data, input.data + state.original_at, bytes);
  state.original_at += bytes;
  return (ax_i32)bytes;
}
ax_i32 ax_stock_file_write(ax_i32 fd, const void* data, ax_u32 bytes) {
  (void)fd;
  (void)data;
  (void)bytes;
  abort();
}
ax_i32 ax_stock_file_close(ax_i32 fd) {
  assert(fd == 27 && state.original_opened);
  state.original_opened = 0;
  ++state.original_closes;
  return state.close_failure ? AX_E_IO : AX_OK;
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
static void rechecksum(void) {
  axl_w32(input.data + 84, 0);
  axl_w32(input.data + 84, ~axl_crc(~0u, input.data, input.bytes));
}
static int32_t arm(const struct ax_boot_maintenance_source* source) {
  assert(input.opened && source->bytes == input.bytes && source->version == 0x30000u);
  assert(state.maximum_allocation <= 1024 && state.live <= 1);
  uint8_t buffer[17];
  assert(source->read(source->context, source->bytes, buffer, 1) == AXL_E_IO);
  for (uint32_t offset = 0; offset < source->bytes;) {
    uint32_t count = source->bytes - offset;
    if (count > sizeof(buffer))
      count = sizeof(buffer);
    assert(source->read(source->context, offset, buffer, count) == (int32_t)count);
    for (uint32_t i = 0; i < count; ++i)
      assert(buffer[i] == input.data[offset + i]);
    offset += count;
  }
  ++state.arms;
  return state.arm_failure;
}
static int32_t cancel(void) {
  assert(!input.opened);
  ++state.cancels;
  return 0;
}
static void diagnostic_tests(const char* first, const char* large) {
  struct ax_boot_api boot = {.magic = AX_BOOT_MAGIC,
                             .abi_version = AX_BOOT_ABI,
                             .bytes = sizeof(boot),
                             .maintenance_arm = arm,
                             .maintenance_cancel = cancel};
  load(large);
  axl_w32(input.data + 28, AX_BOOT_MAINTENANCE_APP_ID);
  axl_w32(input.data + 32, 0x30000u);
  rechecksum();
  state.maximum_allocation = 0;
  state.allocation_limit = 1024;
  assert(ax_platform_arm_diagnostic(&state.scope, "/Diagnostics.axf", &boot) == AX_OK);
  assert(state.arms == 1 && !state.live && !input.opened && !state.writes);
  boot.bytes = offsetof(struct ax_boot_api, maintenance_arm);
  assert(ax_platform_arm_diagnostic(&state.scope, "/Diagnostics.axf", &boot) == AX_E_UNAVAILABLE);
  assert(state.arms == 1 && !input.opened);
  boot.bytes = sizeof(boot);
  state.arm_failure = AX_BOOT_E_IO;
  assert(ax_platform_arm_diagnostic(&state.scope, "/Diagnostics.axf", &boot) == AX_E_IO);
  assert(state.arms == 2 && !state.cancels && !state.live && !input.opened);
  state.arm_failure = 0;
  state.close_failure = 1;
  assert(ax_platform_arm_diagnostic(&state.scope, "/Diagnostics.axf", &boot) == AX_E_IO);
  assert(state.arms == 3 && state.cancels == 1 && !state.live && !input.opened);
  state.close_failure = 0;
  axl_w32(input.data + 36, AX_CAP_PATH_FILES);
  rechecksum();
  assert(ax_platform_arm_diagnostic(&state.scope, "/Diagnostics.axf", &boot) == AX_E_CAPABILITY);
  assert(state.arms == 3 && !state.live && !input.opened);
  load(first);
  assert(ax_platform_arm_diagnostic(&state.scope, "/Hello.axf", &boot) == AX_E_CAPABILITY);
  axl_w32(input.data + 28, AX_BOOT_MAINTENANCE_APP_ID);
  axl_w32(input.data + 32, 0x30000u);
  rechecksum();
  struct ax_boot_cold_context cold = {
      .helper_bank = 1, .helper_bytes = input.bytes, .helper_version = 0x30000u};
  struct ax_sha256 hash;
  ax_sha256_begin(&hash);
  ax_sha256_update(&hash, input.data, input.bytes);
  ax_sha256_end(&hash, cold.helper_sha256);
  struct axl_image image = {0};
  state.allocation_limit = 0;
  assert(ax_platform_load_diagnostic(&cold, &ax_services, &image) == AXL_OK);
  assert(state.live == 1 && !state.original_opened && !input.opened);
  assert(axl_unload(&ax_stock_io, &image) == AXL_OK && !state.live);
  cold.helper_bytes++;
  assert(ax_platform_load_diagnostic(&cold, &ax_services, &image) == AXL_E_FORMAT);
  cold.helper_bytes--;
  cold.helper_sha256[0] ^= 1;
  assert(ax_platform_load_diagnostic(&cold, &ax_services, &image) == AXL_E_CRC);
  cold.helper_sha256[0] ^= 1;
  cold.helper_version++;
  assert(ax_platform_load_diagnostic(&cold, &ax_services, &image) == AXL_E_CAP);
  cold.helper_version--;
  state.read_failure = 1;
  assert(ax_platform_load_diagnostic(&cold, &ax_services, &image) == AXL_E_IO);
  state.read_failure = 0;
  state.close_failure = 1;
  assert(ax_platform_load_diagnostic(&cold, &ax_services, &image) == AXL_E_IO);
  state.close_failure = 0;
  cold.helper_bank = 2;
  assert(ax_platform_load_diagnostic(&cold, &ax_services, &image) == AXL_E_ARGUMENT);
  assert(!state.live && !state.original_opened && !input.opened && !image.allocation);
  assert(state.original_opens == state.original_closes && !state.writes);
}
static void preview_empty(const struct ax_package_info* package) {
  assert(package->size == sizeof(*package));
  const uint8_t* bytes = (const uint8_t*)package;
  for (unsigned i = sizeof(package->size); i < sizeof(*package); ++i)
    assert(!bytes[i]);
  assert(!input.opened && !state.live && !state.writes);
}
static void preview_tests(const char* path) {
  load(path);
  struct ax_package_info package = {.size = sizeof(package)};
  state.source_reads = state.source_bytes = state.source_highest = state.maximum_allocation = 0;
  state.source_seeks = 0;
  state.allocation_limit = AXL_PREVIEW_METADATA_MAX;
  unsigned closed_before = state.source_closes;
  assert(ax_platform_preview(&state.scope, "/Apps/preview.axf", &package) == AX_OK);
  assert(state.source_reads == 2 && state.source_bytes == 4224 && state.source_highest == 4224);
  assert(state.source_seeks == 0); /* Header and metadata are one sequential stream. */
  assert(state.maximum_allocation == 4096 && state.source_closes == closed_before + 1);
  assert(!state.live && !input.opened && !state.writes);
  assert(package.package.app_id == 9 && package.package.file_bytes == input.bytes);
  assert(package.minimum_abi == AXL_ABI && package.minimum_core == AXL_CORE_VERSION);
  assert(package.icon_width == 16 && package.icon_height == 8 && package.name[0] == 'P');
  /* Corrupt executable bytes cannot turn a successful unverified preview into
   * a successful public describe or RUN. */
  input.data[4224] ^= 1;
  state.source_reads = state.source_bytes = state.source_highest = 0;
  assert(ax_platform_preview(&state.scope, "/Apps/preview.axf", &package) == AX_OK);
  assert(state.source_reads == 2 && state.source_highest == 4224);
  assert(ax_storage_services.describe(&state.scope, "/Apps/preview.axf", &package) == AX_E_TYPE);
  assert(package.package.detail == AXL_E_CRC && !state.live && !input.opened);
  struct axl_image image = {0};
  state.allocation_limit = 0;
  assert(ax_platform_load(&state.scope, "/Apps/preview.axf", &ax_services, &image) == AXL_E_CRC);
  assert(!image.allocation && !state.live && !input.opened);
  input.data[4224] ^= 1;
  for (unsigned failure = 0; failure < 6; ++failure) {
    state.source_reads = state.source_bytes = state.source_highest = 0;
    state.close_failure = failure == 0;
    state.read_failure_call = failure == 1 ? 1 : failure == 2 ? 2 : 0;
    state.short_read_call = failure == 3 ? 1 : failure == 4 ? 2 : 0;
    state.allocation_limit = failure == 5 ? 1 : AXL_PREVIEW_METADATA_MAX;
    assert(ax_platform_preview(&state.scope, "/Apps/preview.axf", &package) ==
           (failure == 5 ? AX_E_RESOURCE : AX_E_IO));
    assert(state.source_reads <= 2 && state.source_bytes <= 4224 && state.source_highest <= 4224);
    preview_empty(&package);
  }
  state.close_failure = 0;
  state.read_failure_call = state.short_read_call = 0;
  state.allocation_limit = 0;
  input.data[130] = 1; /* malformed metadata still releases its allocation */
  assert(ax_platform_preview(&state.scope, "/Apps/preview.axf", &package) == AX_E_TYPE);
  preview_empty(&package);
  input.data[130] = 0;
  --input.bytes;
  state.source_reads = 0;
  assert(ax_platform_preview(&state.scope, "/Apps/preview.axf", &package) == AX_E_TYPE);
  assert(state.source_reads == 1);
  preview_empty(&package);
  ++input.bytes;
  state.source_reads = 0;
  assert(ax_platform_preview(NULL, "/Apps/preview.axf", &package) == AX_E_ARGUMENT);
  assert(!state.source_reads);
  preview_empty(&package);
}
static void runtime_pair_tests(const char* path) {
  load(path);
  struct ax_install_info info;
  state.maximum_allocation = 0;
  assert(ax_storage_services.inspect(&state.scope, "/Runtime.axrt", &info) == AX_OK);
  assert(info.kind == AX_INSTALL_AXRT && info.version == 0x3010au);
  assert(!state.maximum_allocation && !input.opened && !state.live);
  input.data[input.bytes - 1] ^= 1;
  assert(ax_storage_services.inspect(&state.scope, "/Runtime.axrt", &info) == AX_E_TYPE &&
         info.detail == AX_BOOT_E_CRC);
  load(path);
  /* A fully checksummed child with an external relocation target must still
   * fail before staging. Recompute both identities to reach that check. */
  uint8_t* shell = input.data + 68;
  axl_w32(shell + 68, 16);
  axl_w32(shell + 40, 0);
  uint32_t crc = ~axl_crc(~0u, shell, input.bytes - 68);
  axl_w32(shell + 40, crc);
  axl_w32(input.data + 52, crc);
  axl_w32(input.data + 40, 0);
  axl_w32(input.data + 40, ~axl_crc(~0u, input.data, input.bytes));
  assert(ax_storage_services.inspect(&state.scope, "/Runtime.axrt", &info) == AX_E_TYPE &&
         info.detail == AX_BOOT_E_RELOC);
  assert(!input.opened && !state.live && !state.writes);
}
int main(int argc, char** argv) {
  assert(argc == 5);
  preview_tests(argv[3]);
  state.maximum_allocation = 0;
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
  const ax_u32 future_abi = (AX_ABI_MAJOR << 16) | (AX_ABI_MINOR + 1u);
  axl_w32(input.data + 16, future_abi);
  axl_w32(input.data + 84, 0);
  axl_w32(input.data + 84, ~axl_crc(~0u, input.data, input.bytes));
  assert(ax_storage_services.describe(&state.scope, "/Apps/future.axf", &description) == AX_E_ABI);
  assert(description.minimum_abi == future_abi && !state.live && !state.writes);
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
  diagnostic_tests(argv[1], argv[2]);
  runtime_pair_tests(argv[4]);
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
