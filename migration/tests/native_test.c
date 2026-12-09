#include "ax_native_migration.h"
#include "ax_exchange.h"
#include "stock_services.h"
#include "aspex_boot.h"
#include "ax_transfer.h"
#if defined(ASPEX_MIGRATION_MODULE)
#include "ax_migration_host.h"
#endif
#include <assert.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>

static ax_u8* disk_bytes;
static const ax_u32 disk_size = AX_EXCHANGE_HEADER_BYTES + 8192u * 512u;
static unsigned live;
static int missing_disk, raw_close_failure;
static unsigned created_disks;
static ax_u32 created_sectors;
static const char* raw_failure_name;
static ax_i32 raw_open_error;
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
  if (sectors) {
    assert(missing_disk);
    missing_disk = 0;
    ++created_disks;
    created_sectors = sectors;
    /* Keep this fault fixture at 4 MiB; capacity/format geometry has separate
     * real FatFs tests. This seam records the exact requested allocation. */
  }
  if (missing_disk)
    return AX_E_NOT_FOUND;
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
static int recreate_companions, ledger_write_fault, ledger_sync_fault, ledger_was_written;
static unsigned unlink_attempts, unlinked, fail_unlink_at, fail_after_unlink;
static unsigned sync_denials, retained_remove_calls;
static int pending_grant, retain_catalog;
static struct ax_service_scope* active_scope;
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
  if (raw_failure_name && !strcmp(ascii, raw_failure_name))
    return raw_open_error;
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
  if (!strncmp(file->name, "AX3RET", 6)) {
    pending_grant = 1;
    ledger_was_written = 1;
    if (ledger_write_fault == 2) {
      ledger_write_fault = 0;
      return -1;
    }
    if (ledger_write_fault == 1) {
      assert(count > 1);
      count /= 2;
      ledger_write_fault = 2;
    }
  }
  if (!strncmp(file->name, "AX3MIG", 6))
    pending_grant = 1;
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
  return raw_close_failure ? -1 : 0;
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
  if (sync_denials) {
    --sync_denials;
    return -1;
  }
  if (ledger_was_written) {
    ledger_was_written = 0;
    if (ledger_sync_fault) {
      ledger_sync_fault = 0;
      return -1;
    }
  }
  if (fail_after_unlink && unlinked == fail_after_unlink) {
    fail_after_unlink = 0;
    return -1;
  }
  if (fail_after_first_remove && removed == 1) {
    fail_after_first_remove = 0;
    return -1;
  }
  pending_grant = 0;
  return 0;
}
static void* no_surface(void) {
  return 0;
}
static const struct ax_resource_backend resources = {.allocate = allocate,
                                                     .release = release,
                                                     .open = raw_open,
                                                     .read = raw_read,
                                                     .write = raw_write,
                                                     .close = raw_close,
                                                     .surface = no_surface,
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
const struct ax_storage_api ax_storage_services = {
    .size = sizeof(ax_storage_services), .status = ax_storage_status, .create = ax_storage_create};
const struct ax_api ax_services = {.size = sizeof(ax_services), .magic = AX_API_MAGIC, .major = 1};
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
static void replace_raw_text(const char* name, const char* content) {
  ax_u16 wide[80];
  ax_u32 bytes = (ax_u32)strlen(content);
  assert(strlen(name) < 80);
  for (unsigned i = 0;; ++i) {
    wide[i] = (ax_u8)name[i];
    if (!name[i])
      break;
  }
  ax_i32 handle = raw_open(wide, "w");
  assert(handle >= 0);
  assert(raw_write(handle, content, bytes) == (ax_i32)bytes);
  assert(raw_close(handle) == 0);
}
static ax_status typed_remove(void* context, ax_u32 kind, const ax_u16* name) {
  (void)context;
  assert(!pending_grant);
  assert(kind == 7 || kind == 8);
  char original[80], path[160];
  name_ascii(name, original);
  copy_text(path, sizeof(path), "/System/Migration/Legacy/");
  append_text(path, sizeof(path), original);
  append_text(path, sizeof(path), kind == 7 ? "/retired.hpappnote" : "/retired.hpappprgm");
  append_text(original, sizeof(original), kind == 7 ? ".hpappnote" : ".hpappprgm");
  int index = find_file(original);
  assert(index >= 0 && files[index].exists && active_scope);
  /* Observe the destructive boundary: the full final bytes must already be
   * independently readable from FAT, and a protected commit must exist. */
  void* file;
  ax_u8 saved[256];
  ax_u32 bytes = files[index].bytes;
  assert(bytes <= sizeof(saved));
  assert(active_scope->paths->open(active_scope, path, AX_PATH_READ, &file) == AX_OK);
  assert(active_scope->paths->size(file) == (ax_i32)bytes);
  assert(active_scope->paths->read(file, saved, bytes) == (ax_i32)bytes);
  assert(!memcmp(saved, files[index].data, bytes));
  assert(active_scope->paths->close(file) == AX_OK);
  assert(file_exists("AX3RET0.DAT") || file_exists("AX3RET1.DAT"));
  if (++unlink_attempts == fail_unlink_at)
    return AX_E_IO;
  files[index].exists = 0;
  ++unlinked;
  return AX_OK;
}
static void remove_app(void* context, struct ax_stock_app* app) {
  (void)context;
  assert(selected && !pending_grant);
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
  if (recreate_companions) {
    if (!strcmp(ascii, "Legacy A")) {
      replace_raw_text("Legacy A.hpappnote", "regenerated-note-A");
      replace_raw_text("Legacy A.hpappprgm", "regenerated-program-A");
      replace_raw_text("Legacy B.hpappprgm", "regenerated-program-B-by-A");
    } else {
      assert(!strcmp(ascii, "Legacy B"));
      replace_raw_text("Legacy B.hpappprgm", "regenerated-program-B");
      replace_raw_text("Legacy A.hpappprgm", "regenerated-program-A-after-B");
    }
  }
  if (retain_catalog) {
    ++retained_remove_calls;
    return;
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
    0, count_apps, app_at, typed_open, program, select_platform, remove_app, typed_remove};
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
static int original_inventory_test(void) {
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

static void begin_case(struct ax_service_scope* scope) {
  assert(!live);
  // Exact static array extents; POSIX does not provide optional Annex K APIs.
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(files, 0, sizeof(files));
  // Exact static array extents; POSIX does not provide optional Annex K APIs.
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(handles, 0, sizeof(handles));
  // Exact static array extents; POSIX does not provide optional Annex K APIs.
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(apps, 0, sizeof(apps));
  file_count = removed = app_count = unlink_attempts = unlinked = 0;
  fail_after_first_remove = selected = original_io_error = 0;
  disappearing_companion = deny_companion_once = 0;
  ledger_write_fault = ledger_sync_fault = ledger_was_written = 0;
  fail_unlink_at = fail_after_unlink = 0;
  sync_denials = retained_remove_calls = 0;
  pending_grant = retain_catalog = 0;
  missing_disk = raw_close_failure = 0;
  created_disks = created_sectors = 0;
  raw_failure_name = 0;
  raw_open_error = 0;
  recreate_companions = 1;
  disk_bytes = calloc(1, disk_size);
  assert(disk_bytes && ax_exchange_format(&disk, 8192) == AX_OK);
  ax_u8 bank[128] = {0};
  add_file("BANK.axf", bank, sizeof(bank));
  add_file("FILES.axf", bank, sizeof(bank));
  add_file("Legacy A.hpappnote", "associated-note", 15);
  add_file("Legacy A.hpappprgm", "associated-program", 18);
  make_app("Legacy B", "workspace-B");
  make_app("Legacy A", "workspace-A");
  ax_resource_scope_begin(scope, AX_PLATFORM_APP_ID, &resources);
  scope->paths = &ax_exchange_resources;
  active_scope = scope;
}
static void reopen_case(struct ax_service_scope* scope) {
  assert(ax_services_end(scope) == AX_OK && !live);
  for (unsigned i = 0; i < 20; ++i)
    assert(!handles[i].open);
  ax_resource_scope_begin(scope, AX_PLATFORM_APP_ID, &resources);
  scope->paths = &ax_exchange_resources;
}
static void end_case(struct ax_service_scope* scope) {
  assert(ax_services_end(scope) == AX_OK && !live);
  for (unsigned i = 0; i < 20; ++i)
    assert(!handles[i].open);
  for (unsigned i = 0; i < app_count; ++i) {
    free(apps[i]->meta.body);
    free(apps[i]);
  }
  for (unsigned i = 0; i < file_count; ++i)
    free(files[i].data);
  free(disk_bytes);
  active_scope = 0;
}
static void expect_prepare(struct ax_service_scope* scope, ax_status expected, const char* phase) {
  ax_status actual = ax_native_environment_prepare(scope, &bank_io, &stock);
  if (actual != expected)
    // Fixed format to a stream, with no destination memory buffer.
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    fprintf(stderr, "%s: expected %d, received %d\n", phase, expected, actual);
  assert(actual == expected);
}
static void replace_fat_text(struct ax_service_scope* scope, const char* path, const char* text) {
  void* file;
  ax_u32 bytes = (ax_u32)strlen(text);
  assert(scope->paths->open(scope, path, AX_PATH_WRITE | AX_PATH_CREATE | AX_PATH_TRUNCATE,
                            &file) == AX_OK);
  assert(scope->paths->write(file, text, bytes) == (ax_i32)bytes);
  assert(scope->paths->close(file) == AX_OK);
}
static void rewrite_and_resume_test(void) {
  struct ax_service_scope scope;
  begin_case(&scope);
  fail_after_first_remove = 1;
  expect_prepare(&scope, AX_E_IO, "first destructor interrupted");
  assert(removed == 1 && app_count == 1 && file_exists("Legacy A.hpappprgm"));
  check_file(&scope, "/System/Migration/Legacy/Legacy A/stored.hpappprgm", "associated-program");
  struct ax_environment_report initial, later;
  assert(ax_environment_verify_receipt(&scope, &initial) == AX_OK);
  reopen_case(&scope);
  /* An existing name with another ID must not acquire the old cleanup grant. */
  apps[0]->meta.body->app_id = 99;
  expect_prepare(&scope, AX_E_DIRTY, "retirement identity changed");
  assert(removed == 1 && !unlinked);
  apps[0]->meta.body->app_id = 42;
  ledger_write_fault = 1;
  expect_prepare(&scope, AX_E_IO, "torn pre-retirement ledger update");
  assert(removed == 1 && app_count == 1 && !unlinked);
  check_file(&scope, "/System/Migration/Legacy/Legacy B/retiring.hpappprgm",
             "regenerated-program-B-by-A");
  assert(file_exists("Legacy A.hpappnote") && file_exists("Legacy A.hpappprgm"));
  reopen_case(&scope);
  ledger_sync_fault = 1;
  expect_prepare(&scope, AX_E_IO, "ledger durability barrier failed");
  assert(!unlinked && pending_grant && file_exists("Legacy A.hpappnote"));
  sync_denials = 1;
  expect_prepare(&scope, AX_E_IO, "cached ledger is not a durable grant");
  assert(removed == 1 && !unlinked && pending_grant);
  fail_unlink_at = 1;
  expect_prepare(&scope, AX_E_IO, "final typed unlink refused");
  assert(removed == 2 && !unlinked && file_exists("Legacy A.hpappnote"));
  int note = find_file("Legacy A.hpappnote");
  files[note].data[0] ^= 1;
  expect_prepare(&scope, AX_E_EXISTS, "source changed after protected backup");
  assert(!unlinked && files[note].exists);
  files[note].data[0] ^= 1;
  reopen_case(&scope);
  fail_after_unlink = 1;
  expect_prepare(&scope, AX_E_IO, "power boundary after unlink");
  assert(unlinked == 1 && !file_exists("Legacy A.hpappnote"));
  const char* saved = "/System/Migration/Legacy/Legacy A/retired.hpappnote";
  assert(scope.paths->unlink(&scope, saved) == AX_OK);
  expect_prepare(&scope, AX_E_NOT_FOUND, "committed final backup is missing");
  assert(unlinked == 1 && file_exists("Legacy A.hpappprgm"));
  replace_fat_text(&scope, saved, "regenerated-note-A");
  reopen_case(&scope);
  expect_prepare(&scope, AX_OK, "complete remaining orphan companions");
  assert(removed == 2 && unlinked == 3 && !app_count);
  assert(!file_exists("Legacy A.hpappprgm") && !file_exists("Legacy B.hpappprgm"));
  check_file(&scope, "/System/Migration/Legacy/Legacy A/retired.hpappprgm",
             "regenerated-program-A-after-B");
  check_file(&scope, "/System/Migration/Legacy/Legacy B/retired.hpappprgm",
             "regenerated-program-B");
  assert(ax_environment_verify_receipt(&scope, &later) == AX_OK);
  assert(initial.receipt_crc == later.receipt_crc && initial.matched == later.matched);
  /* DONE allows ordinary user ownership of all migrated files. */
  assert(scope.paths->unlink(&scope, saved) == AX_OK);
  expect_prepare(&scope, AX_OK, "DONE never repeats a retirement");
  assert(unlinked == 3);
  end_case(&scope);
}
static void ledger_fallback_test(void) {
  struct ax_service_scope scope;
  begin_case(&scope);
  fail_after_unlink = 2;
  expect_prepare(&scope, AX_E_IO, "second deletion interrupted");
  assert(removed == 2 && unlinked == 2 && file_exists("Legacy B.hpappprgm"));
  int latest = find_file("AX3RET0.DAT");
  assert(latest >= 0 && files[latest].bytes > 32);
  files[latest].data[files[latest].bytes - 1] ^= 1;
  reopen_case(&scope);
  expect_prepare(&scope, AX_E_DIRTY, "older ledger cannot forget completed deletion");
  assert(unlinked == 2 && file_exists("Legacy B.hpappprgm"));
  files[latest].data[files[latest].bytes - 1] ^= 1;
  reopen_case(&scope);
  expect_prepare(&scope, AX_OK, "restored protected ledger resumes");
  assert(unlinked == 3);
  end_case(&scope);
}
static void pre_ledger_fallback_test(void) {
  struct ax_service_scope scope;
  begin_case(&scope);
  fail_after_first_remove = 1;
  expect_prepare(&scope, AX_E_IO, "pre-destructor ledger fallback setup");
  assert(removed == 1 && app_count == 1 && !unlinked);
  int latest = find_file("AX3RET1.DAT");
  assert(latest >= 0 && files[latest].bytes > 32);
  files[latest].data[files[latest].bytes - 1] ^= 1;
  ax_u8 damaged = files[latest].data[files[latest].bytes - 1];
  reopen_case(&scope);
  expect_prepare(&scope, AX_E_DIRTY, "older ledger cannot forget removed App pre-snapshot");
  assert(removed == 1 && app_count == 1 && !unlinked);
  assert(files[latest].data[files[latest].bytes - 1] == damaged);
  files[latest].data[files[latest].bytes - 1] ^= 1;
  expect_prepare(&scope, AX_OK, "complete pre-destructor ledger restored");
  assert(removed == 2 && unlinked == 3);
  end_case(&scope);
}
static void plan_corruption_test(void) {
  struct ax_service_scope scope;
  begin_case(&scope);
  fail_after_first_remove = 1;
  expect_prepare(&scope, AX_E_IO, "plan fault setup");
  void* file;
  const char* plan = "/System/Migration/retire.bin";
  assert(scope.paths->open(&scope, plan, AX_PATH_WRITE, &file) == AX_OK);
  ax_u8 bad = 0;
  assert(scope.paths->write(file, &bad, 1) == 1);
  assert(scope.paths->close(file) == AX_OK);
  reopen_case(&scope);
  expect_prepare(&scope, AX_E_IO, "corrupted persistent retirement plan");
  assert(removed == 1 && !unlinked && app_count == 1);
  end_case(&scope);
}
static void cached_ready_test(void) {
  struct ax_service_scope scope;
  begin_case(&scope);
  sync_denials = 2;
  expect_prepare(&scope, AX_E_IO, "READY publication cannot sync");
  assert(!removed && !unlinked && pending_grant);
  expect_prepare(&scope, AX_E_IO, "same-boot cached READY still cannot sync");
  assert(!removed && !unlinked && pending_grant);
  expect_prepare(&scope, AX_OK, "READY accepted after a successful barrier");
  assert(removed == 2 && unlinked == 3);
  end_case(&scope);
}
static void cached_ledger_test(void) {
  struct ax_service_scope scope;
  begin_case(&scope);
  ledger_sync_fault = 1;
  expect_prepare(&scope, AX_E_IO, "complete ledger publication cannot sync");
  assert(!removed && !unlinked && pending_grant && file_exists("AX3RET0.DAT"));
  sync_denials = 1;
  expect_prepare(&scope, AX_E_IO, "same-boot cached ledger still cannot sync");
  assert(!removed && !unlinked && pending_grant);
  expect_prepare(&scope, AX_OK, "cached ledger accepted only after successful barrier");
  assert(removed == 2 && unlinked == 3);
  end_case(&scope);
}
static void catalog_detach_test(void) {
  struct ax_service_scope scope;
  begin_case(&scope);
  retain_catalog = 1;
  expect_prepare(&scope, AX_E_DIRTY, "file deletion did not detach Catalog object");
  assert(retained_remove_calls == 1 && app_count == 2 && !removed && !unlinked);
  end_case(&scope);
}
static void primary_layout_test(void) {
  struct ax_service_scope scope;
  begin_case(&scope);
  replace_fat_text(&scope, "/Documents", "existing-user-file");
  assert(scope.paths->mkdir(&scope, "/Updates") == AX_OK);
  replace_fat_text(&scope, "/Updates/retained.txt", "historical-update-folder");
  expect_prepare(&scope, AX_E_NOT_DIR, "existing file conflicts with default directory");
  assert(!removed && !unlinked && app_count == 2);
  check_file(&scope, "/Documents", "existing-user-file");
  assert(scope.paths->rename(&scope, "/Documents", "/Old Documents.txt") == AX_OK);
  expect_prepare(&scope, AX_OK, "legacy volume receives complete primary layout");
  static const char* const directories[] = {"/Apps",      "/Data",   "/Resources",
                                            "/Documents", "/System", "/System/Updates"};
  struct ax_path_info info;
  for (unsigned i = 0; i < sizeof directories / sizeof directories[0]; ++i)
    assert(scope.paths->stat(&scope, directories[i], &info) == AX_OK &&
           (info.attributes & AX_PATH_DIRECTORY));
  check_file(&scope, "/Old Documents.txt", "existing-user-file");
  check_file(&scope, "/Updates/retained.txt", "historical-update-folder");
  assert(removed == 2 && !app_count);
  /* An earlier 3.0 candidate could publish DONE without these directories.
   * A fresh scope must repair only the layout, never replay retirement. */
  assert(scope.paths->unlink(&scope, "/Documents") == AX_OK);
  assert(scope.paths->unlink(&scope, "/System/Updates") == AX_OK);
  replace_fat_text(&scope, "/Resources/keep.txt", "shared-resource");
  reopen_case(&scope);
  expect_prepare(&scope, AX_OK, "completed migration receives missing directories");
  assert(scope.paths->stat(&scope, "/Documents", &info) == AX_OK &&
         (info.attributes & AX_PATH_DIRECTORY));
  assert(scope.paths->stat(&scope, "/System/Updates", &info) == AX_OK &&
         (info.attributes & AX_PATH_DIRECTORY));
  check_file(&scope, "/Resources/keep.txt", "shared-resource");
  assert(removed == 2 && !app_count);
  assert(scope.paths->unlink(&scope, "/System/Updates") == AX_OK);
  replace_fat_text(&scope, "/System/Updates", "completed-migration-conflict");
  expect_prepare(&scope, AX_E_NOT_DIR, "DONE never authorizes replacing user files");
  check_file(&scope, "/System/Updates", "completed-migration-conflict");
  assert(scope.paths->unlink(&scope, "/System/Updates") == AX_OK);
  struct ax_exchange* volume;
  assert(ax_exchange_scope_volume(&scope, &volume) == AX_OK);
  assert(ax_exchange_host_begin(volume) == AX_OK);
  assert(ax_exchange_host_end(volume) == AX_OK);
  expect_prepare(&scope, AX_E_DIRTY, "layout creation cannot clear recovery ownership");
  assert(removed == 2 && !app_count);
  assert(ax_exchange_host_begin(volume) == AX_OK);
  assert(ax_exchange_host_eject(volume) == AX_OK);
  assert(ax_exchange_host_end(volume) == AX_OK);
  expect_prepare(&scope, AX_OK, "layout retry follows explicit clean host handoff");
  end_case(&scope);
}
static void first_volume_test(void) {
  static const char* const protected_names[] = {"ASPEXUSB.DAT", "ASPEXALT.DAT", "AX3MIG0.DAT",
                                                "AX3MIG1.DAT",  "AX3RET0.DAT",  "AX3RET1.DAT"};
  struct ax_service_scope scope;
  begin_case(&scope);
  missing_disk = 1;
  unsigned originals = file_count;
  expect_prepare(&scope, AX_MIGRATION_NEEDS_VOLUME, "genuine first installation requests a size");
  assert(!created_disks && !removed && file_count == originals);
  expect_prepare(&scope, AX_MIGRATION_NEEDS_VOLUME, "cancellation never creates a volume");
  assert(!created_disks && !removed && file_count == originals);
  assert(ax_storage_create(&scope, 16u * 2048u) == AX_OK);
  assert(created_disks == 1 && created_sectors == 16u * 2048u);
  expect_prepare(&scope, AX_OK, "explicit creation precedes migration");
  assert(removed == 2);
  end_case(&scope);
  for (unsigned i = 0; i < sizeof(protected_names) / sizeof(protected_names[0]); ++i) {
    begin_case(&scope);
    missing_disk = 1;
    add_file(protected_names[i], "", 0);
    originals = file_count;
    expect_prepare(&scope, AX_E_DIRTY, "even empty protected evidence requires recovery");
    assert(ax_storage_create(&scope, 65536) == AX_E_DIRTY);
    assert(!created_disks && !removed && file_count == originals);
    raw_close_failure = 1;
    expect_prepare(&scope, AX_E_IO, "a failed close is not proof of absence");
    assert(ax_storage_create(&scope, 65536) == AX_E_IO);
    raw_close_failure = 0;
    end_case(&scope);
  }
  static const ax_i32 failures[] = {-1, -7, (ax_i32)0xf030500du};
  for (unsigned i = 0; i < sizeof(protected_names) / sizeof(protected_names[0]); ++i) {
    begin_case(&scope);
    missing_disk = 1;
    raw_failure_name = protected_names[i];
    for (unsigned j = 0; j < sizeof(failures) / sizeof(failures[0]); ++j) {
      raw_open_error = failures[j];
      expect_prepare(&scope, AX_E_IO, "every unknown original-file result blocks creation");
      assert(ax_storage_create(&scope, 65536) == AX_E_IO);
      assert(!created_disks && !removed);
    }
    raw_open_error = (ax_i32)0xf030500cu;
    expect_prepare(&scope, AX_MIGRATION_NEEDS_VOLUME, "an exact missing result permits retry");
    raw_failure_name = 0;
    end_case(&scope);
  }
  begin_case(&scope);
  fail_after_first_remove = 1;
  expect_prepare(&scope, AX_E_IO, "interrupt after READY and the first retirement");
  assert(removed == 1 && file_exists("AX3MIG0.DAT"));
  reopen_case(&scope);
  missing_disk = 1;
  expect_prepare(&scope, AX_E_DIRTY, "a lost READY volume cannot become a new disk");
  assert(ax_storage_create(&scope, 65536) == AX_E_DIRTY && !created_disks && removed == 1);
  missing_disk = 0;
  expect_prepare(&scope, AX_OK, "restored READY volume resumes normally");
  reopen_case(&scope);
  missing_disk = 1;
  expect_prepare(&scope, AX_E_DIRTY, "a lost DONE volume cannot become a new disk");
  assert(ax_storage_create(&scope, 65536) == AX_E_DIRTY && !created_disks && removed == 2);
  missing_disk = 0;
  expect_prepare(&scope, AX_OK, "restored DONE volume remains usable");
  end_case(&scope);
  puts("first volume: explicit capacity, six exact-missing checks, direct CREATE guard, "
       "unknown/close failures and lost READY/DONE recovery passed");
}
int main(void) {
#if defined(ASPEX_MIGRATION_MODULE)
  assert(ax_migration_bind(NULL) == AX_E_ABI && !ax_migration_imports);
  struct ax_migration_host invalid = ax_core_migration_host;
  invalid.size--;
  assert(ax_migration_bind(&invalid) == AX_E_ABI && !ax_migration_imports);
  invalid = ax_core_migration_host;
  ++invalid.abi;
  assert(ax_migration_bind(&invalid) == AX_E_ABI && !ax_migration_imports);
#define CHECK_MISSING(member)                                                                      \
  invalid = ax_core_migration_host;                                                                \
  invalid.member = 0;                                                                              \
  assert(ax_migration_bind(&invalid) == AX_E_ABI && !ax_migration_imports)
  CHECK_MISSING(services);
  CHECK_MISSING(storage);
  CHECK_MISSING(scope);
  CHECK_MISSING(volume);
  CHECK_MISSING(status);
  CHECK_MISSING(prepare);
  CHECK_MISSING(creation_check);
  CHECK_MISSING(open);
  CHECK_MISSING(read);
  CHECK_MISSING(write);
  CHECK_MISSING(size_of);
  CHECK_MISSING(close);
  CHECK_MISSING(stat);
  CHECK_MISSING(mkdir);
  CHECK_MISSING(rename);
  CHECK_MISSING(unlink);
  CHECK_MISSING(find_first);
  CHECK_MISSING(find_next);
  CHECK_MISSING(long_name);
  CHECK_MISSING(enumerate);
  CHECK_MISSING(upper);
#undef CHECK_MISSING
  assert(ax_migration_bind(&ax_core_migration_host) == AX_OK);
  assert(ax_migration_imports == &ax_core_migration_host);
  assert(ax_migration_bind(&ax_core_migration_host) == AX_E_BUSY);
#endif
  assert(original_inventory_test() == 0);
  rewrite_and_resume_test();
  ledger_fallback_test();
  pre_ledger_fallback_test();
  plan_corruption_test();
  cached_ready_test();
  cached_ledger_test();
  catalog_detach_test();
  primary_layout_test();
  first_volume_test();
  puts("native retirement: destructor rewrites, persistent names, source changes, torn ledger, "
       "flush/unlink boundaries, exact final backups, corrupt receipts and ledger fallback passed");
#if defined(ASPEX_MIGRATION_MODULE)
  ax_migration_unbind();
  assert(!ax_migration_imports);
#endif
  return 0;
}
