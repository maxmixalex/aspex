#include "ax_native_migration.h"
#include "ax_exchange.h"
#include "stock_services.h"
#include "aspex_boot.h"
#include <assert.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>

static ax_u8* disk_bytes;
static const ax_u32 disk_size = AX_EXCHANGE_HEADER_BYTES + 8192u * 512u;
static unsigned live;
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
  }
  free(p);
}
static ax_status disk_read(void* ctx, ax_u32 at, void* p, ax_u32 n) {
  (void)ctx;
  assert(at <= disk_size && n <= disk_size - at);
  // Extents are checked above; newlib/POSIX do not provide optional Annex K APIs.
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(p, disk_bytes + at, n);
  return AX_OK;
}
static ax_status disk_write(void* ctx, ax_u32 at, const void* p, ax_u32 n) {
  (void)ctx;
  assert(at <= disk_size && n <= disk_size - at);
  // Extents are checked above; newlib/POSIX do not provide optional Annex K APIs.
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(disk_bytes + at, p, n);
  return AX_OK;
}
static ax_status disk_sync(void* ctx) {
  (void)ctx;
  return AX_OK;
}
static ax_u32 disk_length(void* ctx) {
  (void)ctx;
  return disk_size;
}
static const struct ax_exchange_backend disk = {0,           disk_read, disk_write, disk_sync,
                                                disk_length, allocate,  release};
ax_status ax_exchange_stock_open(ax_u32 sectors, struct ax_exchange** volume) {
  assert(!sectors);
  return ax_exchange_open(&disk, volume);
}
ax_status ax_exchange_stock_close(struct ax_exchange* volume) {
  return ax_exchange_close(volume);
}

struct file {
  char name[80];
  ax_u8* data;
  ax_u32 bytes;
  int exists;
};
struct handle {
  int file, open;
  ax_u32 at;
};
static struct file files[40];
static struct handle handles[20];
static unsigned file_count, removed;
static int fail_after_first_remove, selected, original_io_error;
static int disappearing_companion, deny_companion_once;
static void copy_text(char* target, size_t capacity, const char* source) {
  size_t bytes = strlen(source);
  assert(bytes < capacity);
  for (size_t i = 0; i <= bytes; ++i)
    target[i] = source[i];
}
static void append_text(char* target, size_t capacity, const char* source) {
  size_t bytes = strlen(target);
  assert(bytes < capacity);
  copy_text(target + bytes, capacity - bytes, source);
}
static void name_ascii(const ax_u16* name, char* out) {
  unsigned n = 0;
  while (name[n]) {
    assert(name[n] < 128 && n < 79);
    out[n] = (char)name[n];
    ++n;
  }
  out[n] = 0;
}
static int find_file(const char* name) {
  for (unsigned i = 0; i < file_count; ++i)
    if (!strcmp(name, files[i].name))
      return (int)i;
  return -1;
}
static int file_exists(const char* name) {
  int index = find_file(name);
  return index >= 0 && files[index].exists;
}
static int add_file(const char* name, const void* data, unsigned bytes) {
  assert(file_count < 40);
  struct file* file = &files[file_count];
  copy_text(file->name, sizeof(file->name), name);
  file->data = malloc(bytes ? bytes : 1);
  assert(file->data);
  if (bytes)
    // Extents are checked above; newlib/POSIX do not provide optional Annex K APIs.
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    memcpy(file->data, data, bytes);
  file->bytes = bytes;
  file->exists = 1;
  return (int)file_count++;
}
static ax_i32 raw_open(const ax_u16* name, const char* mode) {
  if (original_io_error)
    return -7;
  char ascii[80];
  name_ascii(name, ascii);
  if (deny_companion_once && !strcmp(ascii, "Legacy A.hpappnote")) {
    deny_companion_once = 0;
    return (ax_i32)0xf030500c;
  }
  int index = find_file(ascii);
  if (mode[0] == 'r' && (index < 0 || !files[index].exists))
    return (ax_i32)0xf030500c;
  if (index < 0)
    index = add_file(ascii, "", 0);
  if (mode[0] == 'w') {
    files[index].bytes = 0;
    files[index].exists = 1;
  }
  for (unsigned i = 0; i < 20; ++i)
    if (!handles[i].open) {
      handles[i] = (struct handle){index, 1, 0};
      return (ax_i32)i;
    }
  return -1;
}
static ax_i32 raw_read(ax_i32 handle, void* out, ax_u32 count) {
  assert(handle >= 0 && handle < 20 && handles[handle].open);
  struct handle* h = &handles[handle];
  struct file* file = &files[h->file];
  if (count > file->bytes - h->at)
    count = file->bytes - h->at;
  if (count)
    // Extents are checked above; newlib/POSIX do not provide optional Annex K APIs.
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    memcpy(out, file->data + h->at, count);
  h->at += count;
  return (ax_i32)count;
}
static ax_i32 raw_write(ax_i32 handle, const void* data, ax_u32 count) {
  assert(handle >= 0 && handle < 20 && handles[handle].open);
  struct handle* h = &handles[handle];
  struct file* file = &files[h->file];
  if (h->at + count > file->bytes) {
    file->bytes = h->at + count;
    file->data = realloc(file->data, file->bytes);
    assert(file->data);
  }
  // Extents are checked above; newlib/POSIX do not provide optional Annex K APIs.
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(file->data + h->at, data, count);
  h->at += count;
  return (ax_i32)count;
}
static ax_i32 raw_close(ax_i32 handle) {
  if (handle == 1000)
    return 0;
  assert(handle >= 0 && handle < 20 && handles[handle].open);
  handles[handle].open = 0;
  return 0;
}
static ax_i32 raw_seek(ax_i32 handle, ax_i32 at, ax_u32 origin) {
  assert(!origin && at >= 0 && (ax_u32)at <= files[handles[handle].file].bytes);
  handles[handle].at = (ax_u32)at;
  return 0;
}
static ax_i32 raw_size(ax_i32 handle) {
  return (ax_i32)files[handles[handle].file].bytes;
}
static ax_i32 raw_sync(void) {
  if (fail_after_first_remove && removed == 1) {
    fail_after_first_remove = 0;
    return -1;
  }
  return 0;
}
static const struct ax_resource_backend resources = {.allocate = allocate,
                                                     .release = release,
                                                     .open = raw_open,
                                                     .read = raw_read,
                                                     .write = raw_write,
                                                     .close = raw_close,
                                                     .sync = raw_sync,
                                                     .seek = raw_seek,
                                                     .size = raw_size};
static ax_i32 directory_entry(struct ax_stock_directory_entry* entry, unsigned start) {
  for (unsigned i = start; i < file_count; ++i)
    if (files[i].exists) {
      // Extents are checked above; newlib/POSIX do not provide optional Annex K APIs.
      // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
      memset(entry, 0, sizeof(*entry));
      entry->bytes = files[i].bytes;
      entry->next_index = i + 1;
      return 0;
    }
  return (ax_i32)0xf030501f;
}
ax_i32 ax_stock_file_find_first(struct ax_stock_directory_entry* entry, const char* pattern) {
  assert(!strcmp(pattern, "*.*"));
  ax_i32 status = directory_entry(entry, 0);
  return status ? status : 1000;
}
ax_i32 ax_stock_file_find_next(ax_i32 handle, struct ax_stock_directory_entry* entry) {
  assert(handle == 1000);
  return directory_entry(entry, entry->next_index);
}
ax_i32 ax_stock_file_long_name(ax_i32 handle, ax_i32 index, ax_u16* name) {
  assert(handle == 1000 && index >= 0 && (unsigned)index < file_count);
  for (unsigned i = 0;; ++i) {
    name[i] = (ax_u8)files[index].name[i];
    if (!name[i])
      break;
  }
  return 0;
}
static ax_status disk_status(void* context, struct ax_storage_status* out) {
  struct ax_exchange* volume;
  ax_status status = ax_exchange_scope_volume(context, &volume);
  if (!status)
    *out = (struct ax_storage_status){8192, 0, 0, 0};
  return status;
}
static ax_status create_disk(void* context, ax_u32 sectors) {
  (void)context;
  (void)sectors;
  abort();
}
const struct ax_storage_api ax_storage_services = {.status = disk_status, .create = create_disk};
const struct ax_api ax_services = {0};
static int32_t bank_open(void* context, uint32_t id, int writing) {
  (void)context;
  assert((id == 2 || id == 6) && !writing);
  const ax_u16 name[] = {'B', 'A', 'N', 'K', '.', 'a', 'x', 'f', 0};
  const ax_u16 old_files[] = {'F', 'I', 'L', 'E', 'S', '.', 'a', 'x', 'f', 0};
  return raw_open(id == 2 ? name : old_files, "r");
}
static const struct axl_io bank_io = {.open = bank_open};
int32_t axl_enumerate(const struct axl_io* io, const struct ax_api* api,
                      axl_catalog_visitor visitor, void* context) {
  assert(io == &bank_io && api == &ax_services);
  struct axl_catalog_entry entry = {.record = {.app_id = 42, .file_bytes = 128}};
  copy_text(entry.metadata.internal_name, sizeof(entry.metadata.internal_name), "hello");
  int32_t status = visitor(context, &entry);
  if (status)
    return status;
  entry.slot = 1;
  entry.record.app_id = 9;
  entry.metadata.h.caps = AX_CAP_STORAGE_MANAGEMENT;
  copy_text(entry.metadata.internal_name, sizeof(entry.metadata.internal_name), "files");
  return visitor(context, &entry);
}
static struct ax_stock_app* apps[3];
static unsigned app_count;
static ax_u32 count_apps(void* context) {
  (void)context;
  return app_count;
}
static struct ax_stock_app* app_at(void* context, ax_u32 index) {
  (void)context;
  return index < app_count ? apps[index] : NULL;
}
static ax_status typed_open(void* context, ax_u32 kind, const ax_u16* name, ax_i32* handle) {
  (void)context;
  char ascii[80];
  name_ascii(name, ascii);
  append_text(ascii, sizeof(ascii), kind == 2 ? ".hpapp" : kind == 7 ? ".hpappnote" : ".hpappprgm");
  ax_u16 wide[80];
  unsigned i = 0;
  do {
    wide[i] = (ax_u8)ascii[i];
  } while (ascii[i++]);
  *handle = raw_open(wide, "r");
  if (*handle >= 0 && kind == 7 && disappearing_companion)
    deny_companion_once = 1;
  return *handle < 0 ? (ax_u32)*handle == 0xf030500cu ? AX_E_NOT_FOUND : AX_E_IO : AX_OK;
}
static ax_status program(void* context, struct ax_stock_app* app, const void** data,
                         ax_u32* bytes) {
  (void)context;
  (void)app;
  static const ax_u16 source[] = {'x', '+', '1'};
  *data = source;
  *bytes = sizeof(source);
  return AX_OK;
}
static ax_status select_platform(void* context) {
  (void)context;
  selected = 1;
  return AX_OK;
}
static void remove_app(void* context, struct ax_stock_app* app) {
  (void)context;
  assert(selected);
  char ascii[80];
  name_ascii(app->name, ascii);
  const char* suffixes[] = {".hpapp", ".hpappnote", ".hpappprgm"};
  for (unsigned k = 0; k < 3; ++k) {
    char path[80];
    copy_text(path, sizeof(path), ascii);
    append_text(path, sizeof(path), suffixes[k]);
    int i = find_file(path);
    if (i >= 0)
      files[i].exists = 0;
  }
  unsigned i;
  for (i = 0; i < app_count && apps[i] != app; ++i) {
  }
  assert(i < app_count);
  // Extents are checked above; newlib/POSIX do not provide optional Annex K APIs.
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memmove(apps + i, apps + i + 1, (app_count - i - 1) * sizeof(*apps));
  --app_count;
  free(app->meta.body);
  free(app);
  ++removed;
}
static const struct ax_native_legacy_backend stock = {
    0, count_apps, app_at, typed_open, program, select_platform, remove_app};
static void put32(ax_u8* p, ax_u32 n) {
  for (unsigned i = 0; i < 4; ++i)
    p[i] = (ax_u8)(n >> (i * 8));
}
static void make_app(const char* name, const char* value) {
  struct ax_stock_app* app = calloc(1, sizeof(*app));
  assert(app);
  for (unsigned i = 0; name[i]; ++i)
    app->name[i] = (ax_u8)name[i];
  app->meta.type = AX_CATALOG_TYPE;
  app->meta.version = 1;
  app->meta.digits = 4;
  ax_u32 n = (ax_u32)strlen(value), payload = 12 + 9 + n, total = 32 + 8 + ((payload + 3) & ~3u);
  ax_u8* body = calloc(1, total);
  assert(body);
  app->meta.body = (void*)body;
  *app->meta.body = (struct ax_catalog_body){AX_CATALOG_MAGIC, 1, total, 42, 1, 1, 1, total - 32};
  body[32] = 1;
  body[33] = 0xa5;
  put32(body + 36, payload);
  put32(body + 40, 0x31465357);
  put32(body + 44, 9);
  put32(body + 48, n);
  // Extents are checked above; newlib/POSIX do not provide optional Annex K APIs.
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(body + 52, "state.dat", 9);
  // Extents are checked above; newlib/POSIX do not provide optional Annex K APIs.
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(body + 61, value, n);
  ax_u8* serialized = calloc(1, 28 + total);
  assert(serialized);
  put32(serialized, 15);
  put32(serialized + 4, 1);
  put32(serialized + 16, 4);
  put32(serialized + 24, total);
  // Extents are checked above; newlib/POSIX do not provide optional Annex K APIs.
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(serialized + 28, body, total);
  char path[80];
  copy_text(path, sizeof(path), name);
  append_text(path, sizeof(path), ".hpapp");
  add_file(path, serialized, 28 + total);
  free(serialized);
  apps[app_count++] = app;
}
static void check_file(struct ax_service_scope* scope, const char* path, const char* content) {
  void* file;
  assert(scope->paths->open(scope, path, AX_PATH_READ, &file) == AX_OK);
  char data[256];
  ax_i32 size = scope->paths->size(file);
  assert(size == (ax_i32)strlen(content));
  assert(scope->paths->read(file, data, (ax_u32)size) == size);
  assert(!memcmp(data, content, (size_t)size));
  assert(scope->paths->close(file) == AX_OK);
}
int main(void) {
  disk_bytes = calloc(1, disk_size);
  assert(disk_bytes);
  assert(ax_exchange_format(&disk, 8192) == AX_OK);
  ax_u8 bank[128];
  // Extents are checked above; newlib/POSIX do not provide optional Annex K APIs.
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(bank, 0x42, sizeof(bank));
  add_file("BANK.axf", bank, sizeof(bank));
  add_file("FILES.axf", bank, sizeof(bank));
  add_file("U0000002A_state.dat", "named-private", 13);
  add_file("D0000002A01.dat", "slot-private", 12);
  add_file("Unrelated.hpprgm", "ordinary-original-data", 22);
  add_file("Legacy A.hpappnote", "associated-note", 15);
  add_file("Legacy A.hpappprgm", "associated-program", 18);
  add_file("Legacy A.hpnote", "ordinary-note-same-name", 23);
  add_file("Legacy A.hpprgm", "ordinary-program-same-name", 26);
  make_app("Legacy B", "workspace-B");
  make_app("Legacy A", "workspace-A");
  struct ax_service_scope scope;
  ax_resource_scope_begin(&scope, AX_PLATFORM_APP_ID, &resources);
  scope.paths = &ax_exchange_resources;
  original_io_error = 1;
  assert(ax_native_environment_prepare(&scope, &bank_io, &stock) == AX_E_IO && !removed);
  original_io_error = 0;
  disappearing_companion = 1;
  assert(ax_native_environment_prepare(&scope, &bank_io, &stock) == AX_E_DIRTY && !removed);
  disappearing_companion = 0;
  fail_after_first_remove = 1;
  assert(ax_native_environment_prepare(&scope, &bank_io, &stock) == AX_E_IO && removed == 1 &&
         app_count == 1);
  check_file(&scope, "/Data/0000002A/state.dat", "named-private");
  check_file(&scope, "/Data/0000002A/slot-00000001.dat", "slot-private");
  check_file(&scope, "/System/Migration/Workspaces/Legacy A/state.dat", "workspace-A");
  check_file(&scope, "/System/Migration/Workspaces/Legacy B/state.dat", "workspace-B");
  check_file(&scope, "/System/Migration/Legacy/Legacy A/stored.hpappnote", "associated-note");
  check_file(&scope, "/System/Migration/Legacy/Legacy A/stored.hpappprgm", "associated-program");
  void* old_files;
  assert(scope.paths->open(&scope, "/System/Migration/Packages/00000009.axf", AX_PATH_READ,
                           &old_files) == AX_OK);
  ax_u8 recovered[128];
  assert(scope.paths->size(old_files) == (ax_i32)sizeof(recovered));
  assert(scope.paths->read(old_files, recovered, sizeof(recovered)) == (ax_i32)sizeof(recovered));
  assert(!memcmp(recovered, bank, sizeof(recovered)));
  assert(scope.paths->close(old_files) == AX_OK);
  assert(scope.paths->open(&scope, "/Apps/files-00000009.axf", AX_PATH_READ, &old_files) ==
         AX_E_NOT_FOUND);
  struct ax_environment_report report;
  assert(ax_environment_verify_receipt(&scope, &report) == AX_OK);
  assert(ax_native_environment_prepare(&scope, &bank_io, &stock) == AX_OK && removed == 2 &&
         !app_count);
  assert(file_exists("Unrelated.hpprgm") && file_exists("BANK.axf"));
  assert(file_exists("U0000002A_state.dat"));
  assert(file_exists("Legacy A.hpnote") && file_exists("Legacy A.hpprgm"));
  assert(!file_exists("Legacy A.hpappnote") && !file_exists("Legacy A.hpappprgm"));
  /* Once DONE is durable, ordinary user edits/removals do not resurrect old data. */
  assert(scope.paths->unlink(&scope, "/Data/0000002A/state.dat") == AX_OK);
  assert(ax_native_environment_prepare(&scope, &bank_io, &stock) == AX_OK && removed == 2);
  assert(ax_services_end(&scope) == AX_OK && !live);
  for (unsigned i = 0; i < 20; ++i)
    assert(!handles[i].open);
  for (unsigned i = 0; i < file_count; ++i)
    free(files[i].data);
  free(disk_bytes);
  puts("native migration: private/workspace/code preservation, exact receipt, interrupted "
       "retirement, durable DONE and unrelated original files passed");
  return 0;
}
