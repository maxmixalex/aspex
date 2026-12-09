#define _POSIX_C_SOURCE 200809L
#include <assert.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <locale.h>
#include <stddef.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include <uchar.h>

/* Exercise the production UI and its bounded traversal against real host
 * files, with the same close-before-mutation rule as the FAT backend. */
#include "../src/shell.c"

struct allocation {
  max_align_t alignment;
  size_t bytes;
};
struct handle {
  FILE* file;
  DIR* directory;
};
static struct handle handles[32];
static char root[4096];
static size_t live_bytes, peak_bytes, live_allocations;
static int allocation_budget = -1;
static unsigned live_handles, opened, closed;
static unsigned directory_opens, directory_reads;
static ax_status directory_close_status;
static struct shell* handoff_shell;
static int write_budget = -1, read_limit = 83, write_limit = 17;
static int directory_budget = -1;
static unsigned char screens[2][127][256];
static unsigned screen_index, surface_calls, launch_count, install_count, describe_count;
static unsigned present_count;
static unsigned pixel_count;
static int display_pending, surface_acquired;
static ax_status present_result;
static unsigned preview_count, checking_after_surface;
static ax_status preview_result;
static unsigned transfer_count, resize_count;
static unsigned migration_count, migration_failures;
static unsigned create_count, space_count, status_count;
static ax_u32 create_sectors;
static unsigned prepare_count;
static ax_status inspect_status, prepare_status;
static ax_status disk_result, create_result, migration_result;
static ax_u32 installed_kind = AX_INSTALL_AXF, inspected_app_id = 7;
static const ax_u32* keys;
static size_t key_count, key_index;
static int check_after_launch;
static char launched[4096];
static char prepared[4096];

static void fixture_copy(char* destination, size_t capacity, const char* source) {
  size_t bytes = strlen(source) + 1;
  assert(bytes <= capacity);
  /* The host libc has no Annex K; the destination bound is checked above. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(destination, source, bytes);
}
static void fixture_fill(void* destination, size_t bytes, unsigned char value) {
  /* Every caller supplies its complete array or allocated object's sizeof.
   * The host libc does not implement Annex K memset_s. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(destination, value, bytes);
}
static void fixture_format(char* destination, size_t capacity, const char* format, ...) {
  va_list arguments;
  va_start(arguments, format);
  /* Bounded output with checked result; host libc has no Annex K variant. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  int n = vsnprintf(destination, capacity, format, arguments);
  va_end(arguments);
  assert(n >= 0 && (size_t)n < capacity);
}

static ax_status error_status(void) {
  return errno == ENOENT    ? AX_E_NOT_FOUND
         : errno == EEXIST  ? AX_E_EXISTS
         : errno == ENOTDIR ? AX_E_NOT_DIR
                            : AX_E_IO;
}
static void full_path(char out[4096], const char* path) {
  fixture_format(out, 4096, "%s%s", root, path);
}
static void* mock_alloc(void* context, ax_u32 bytes) {
  (void)context;
  if (!allocation_budget)
    return 0;
  if (allocation_budget > 0)
    --allocation_budget;
  struct allocation* p = malloc(sizeof(*p) + bytes);
  assert(p);
  p->bytes = bytes;
  live_bytes += bytes;
  ++live_allocations;
  if (live_bytes > peak_bytes)
    peak_bytes = live_bytes;
  return p + 1;
}
static ax_status mock_free(void* context, void* p) {
  (void)context;
  assert(p);
  struct allocation* a = (struct allocation*)p - 1;
  assert(live_bytes >= a->bytes && live_allocations);
  live_bytes -= a->bytes;
  --live_allocations;
  free(a);
  return AX_OK;
}
static unsigned free_handle(void) {
  for (unsigned i = 1; i < 32; ++i)
    if (!handles[i].file && !handles[i].directory)
      return i;
  assert(0);
  return 0;
}
static ax_i32 mock_open(void* context, const char* path, ax_u32 flags) {
  (void)context;
  if (flags & AX_PATH_WRITE)
    assert(!handoff_shell || !handoff_shell->page_cache);
  char host[4096];
  full_path(host, path);
  int mode = flags & AX_PATH_WRITE ? O_WRONLY : O_RDONLY;
  if (flags & AX_PATH_CREATE)
    mode |= O_CREAT;
  if (flags & AX_PATH_EXCLUSIVE)
    mode |= O_EXCL;
  if (flags & AX_PATH_TRUNCATE)
    mode |= O_TRUNC;
  int fd = open(host, mode, 0600);
  if (fd < 0)
    return error_status();
  unsigned h = free_handle();
  handles[h].file = fdopen(fd, flags & AX_PATH_WRITE ? "wb" : "rb");
  assert(handles[h].file);
  ++opened;
  ++live_handles;
  return (ax_i32)h;
}
static ax_i32 mock_read(void* context, ax_i32 fd, void* data, ax_u32 count) {
  (void)context;
  assert(fd > 0 && fd < 32 && handles[fd].file);
  if (read_limit > 0 && count > (ax_u32)read_limit)
    count = (ax_u32)read_limit;
  size_t n = fread(data, 1, count, handles[fd].file);
  return ferror(handles[fd].file) ? AX_E_IO : (ax_i32)n;
}
static ax_i32 mock_write(void* context, ax_i32 fd, const void* data, ax_u32 count) {
  (void)context;
  assert(fd > 0 && fd < 32 && handles[fd].file);
  if (write_limit > 0 && count > (ax_u32)write_limit)
    count = (ax_u32)write_limit;
  if (write_budget >= 0 && count > (ax_u32)write_budget)
    count = (ax_u32)write_budget;
  size_t n = fwrite(data, 1, count, handles[fd].file);
  if (write_budget >= 0)
    write_budget -= (int)n;
  return ferror(handles[fd].file) ? AX_E_IO : (ax_i32)n;
}
static ax_status mock_close(void* context, ax_i32 fd) {
  (void)context;
  assert(fd > 0 && fd < 32 && handles[fd].file && live_handles);
  int status = fclose(handles[fd].file);
  handles[fd].file = 0;
  --live_handles;
  ++closed;
  return status ? AX_E_IO : AX_OK;
}
static ax_i32 mock_seek(void* context, ax_i32 fd, ax_i32 offset, ax_u32 origin) {
  (void)context;
  assert(origin == AX_SEEK_SET);
  return fseek(handles[fd].file, offset, SEEK_SET) ? AX_E_IO : offset;
}
static ax_i32 mock_size(void* context, ax_i32 fd) {
  (void)context;
  assert(fd > 0 && fd < 32 && handles[fd].file);
  struct stat st;
  int file_fd = fileno(handles[fd].file);
  assert(file_fd >= 0);
  return fstat(file_fd, &st) ? AX_E_IO : (ax_i32)st.st_size;
}
static void path_info(struct ax_path_info* out, const struct stat* st) {
  *out = (struct ax_path_info){.bytes = (ax_u32)st->st_size,
                               .attributes = S_ISDIR(st->st_mode) ? AX_PATH_DIRECTORY : 0,
                               .modified_date = (46u << 9) | (12u << 5) | 6u,
                               .modified_time = 9u << 11};
}
static ax_status mock_stat(void* context, const char* path, struct ax_path_info* out) {
  (void)context;
  char host[4096];
  full_path(host, path);
  struct stat st;
  if (stat(host, &st))
    return error_status();
  path_info(out, &st);
  return AX_OK;
}
static ax_i32 mock_dir_open(void* context, const char* path) {
  (void)context;
  char host[4096];
  full_path(host, path);
  DIR* d = opendir(host);
  if (!d)
    return error_status();
  unsigned h = free_handle();
  handles[h].directory = d;
  ++live_handles;
  ++opened;
  ++directory_opens;
  return (ax_i32)h;
}
static ax_i32 mock_dir_read(void* context, ax_i32 fd, struct ax_directory_entry* out) {
  (void)context;
  assert(fd > 0 && fd < 32 && handles[fd].directory);
  ++directory_reads;
  if (!directory_budget)
    return AX_E_IO;
  if (directory_budget > 0)
    --directory_budget;
  struct dirent* e = readdir(handles[fd].directory);
  if (!e)
    return 0;
  struct stat st;
  int directory_fd = dirfd(handles[fd].directory);
  assert(directory_fd >= 0);
  assert(!fstatat(directory_fd, e->d_name, &st, 0));
  path_info(&out->info, &st);
  fixture_copy(out->name, sizeof(out->name), e->d_name);
  return 1;
}
static ax_status mock_dir_close(void* context, ax_i32 fd) {
  (void)context;
  assert(fd > 0 && fd < 32 && handles[fd].directory && live_handles);
  int status = closedir(handles[fd].directory);
  handles[fd].directory = 0;
  --live_handles;
  ++closed;
  return status ? AX_E_IO : directory_close_status;
}
static ax_status mock_mkdir(void* context, const char* path) {
  (void)context;
  char host[4096];
  full_path(host, path);
  return mkdir(host, 0700) ? error_status() : AX_OK;
}
static ax_status mock_unlink(void* context, const char* path) {
  (void)context;
  assert(!live_handles);
  char host[4096];
  full_path(host, path);
  return remove(host) ? error_status() : AX_OK;
}
static ax_status mock_rename(void* context, const char* source, const char* target) {
  (void)context;
  assert(!live_handles);
  assert(!handoff_shell || !handoff_shell->page_cache);
  char from[4096], to[4096];
  full_path(from, source);
  full_path(to, target);
  struct stat st;
  if (!stat(to, &st))
    return AX_E_EXISTS;
  return rename(from, to) ? error_status() : AX_OK;
}
static void* mock_surface(void* context) {
  (void)context;
  ++surface_calls;
  surface_acquired = 1;
  return screens[screen_index];
}
static ax_status mock_present(void* context) {
  (void)context;
  ++present_count;
  if (!present_result) {
    display_pending = 0;
  }
  return present_result;
}
static ax_status mock_redraw(void* context) {
  (void)context;
  /* The original restore operation must never be used to present a frame. */
  assert(!display_pending);
  surface_acquired = 0;
  return AX_OK;
}
static const struct ax_display_api display_service = {sizeof(display_service), mock_present};
static ax_status mock_query(void* context, ax_u32 id, ax_u32 version, struct ax_service* result) {
  assert(context == &surface_acquired);
  if (id != AX_SERVICE_DISPLAY)
    return AX_E_UNAVAILABLE;
  if (version != AX_DISPLAY_VERSION)
    return AX_E_ABI;
  *result = (struct ax_service){
      sizeof(*result),  id,     version, AX_SERVICE_UI_THREAD, sizeof(display_service),
      &display_service, context};
  return AX_OK;
}
static void mock_pixel(void* surface, ax_i32 x, ax_i32 y, ax_u32 shade) {
  assert(x >= 0 && x < 256 && y >= 0 && y < 127 && shade <= 7);
  assert(shade == 0 || shade == 2 || shade == 4 || shade == 7);
  assert(surface_acquired); /* Present retains this invocation-owned lease. */
  unsigned char (*pixels)[256] = surface;
  pixels[y][x] = (unsigned char)shade;
  ++pixel_count;
  display_pending = 1;
}
static void mock_line(void* surface, ax_i32 x1, ax_i32 y1, ax_i32 x2, ax_i32 y2, ax_u32 shade) {
  assert(x1 == x2 || y1 == y2);
  while (1) {
    mock_pixel(surface, x1, y1, shade);
    if (x1 == x2 && y1 == y2)
      break;
    x1 += (x2 > x1) - (x2 < x1);
    y1 += (y2 > y1) - (y2 < y1);
  }
}
static ax_u32 mock_key(ax_u32 timeout) {
  assert(timeout == 100);
  assert(!display_pending && surface_acquired); /* Input must see a submitted frame. */
  if (check_after_launch && launch_count) {
    assert(screens[screen_index][46][100] == AX_LCD_DARK); /* selected second row */
    assert(screens[screen_index][37][100] == 0);
    check_after_launch = 0;
  }
  assert(key_index < key_count);
  return keys[key_index++];
}
static ax_status mock_status(void* context, struct ax_storage_status* out) {
  (void)context;
  ++status_count;
  if (disk_result)
    return disk_result;
  *out = (struct ax_storage_status){65536, 48000, 0, 0};
  return AX_OK;
}
static ax_status mock_create(void* context, ax_u32 sectors) {
  (void)context;
  assert(!live_handles && !display_pending);
  ++create_count;
  create_sectors = sectors;
  if (!create_result) {
    disk_result = AX_OK;
    migration_result = AX_OK;
  }
  return create_result;
}
static ax_status mock_transfer(void* context) {
  (void)context;
  assert(!live_handles);
  assert(!handoff_shell || !handoff_shell->page_cache);
  ++transfer_count;
  screen_index ^= 1u;
  return AX_OK;
}
static ax_status mock_inspect(void* context, const char* path, struct ax_install_info* out) {
  (void)context;
  (void)path;
  assert(!live_handles);
  *out = (struct ax_install_info){
      .kind = installed_kind, .app_id = inspected_app_id, .version = 0x30000};
  return inspect_status;
}
static ax_status mock_install(void* context, const char* path, struct ax_install_info* out) {
  (void)context;
  (void)path;
  (void)out;
  assert(!live_handles);
  ++install_count;
  return AX_OK;
}
static void mock_metadata(struct ax_package_info* out) {
  assert(!live_handles && out->size == sizeof(*out));
  out->package.kind = installed_kind;
  out->package.app_id = inspected_app_id;
  out->package.version = 0x30000;
  fixture_copy(out->name, sizeof(out->name), "Test application");
  out->icon_width = out->icon_height = 16;
  fixture_fill(out->icon, sizeof(out->icon), 255);
}
static ax_status mock_describe(void* context, const char* path, struct ax_package_info* out) {
  (void)context;
  (void)path;
  ++describe_count;
  if (checking_after_surface)
    assert(surface_calls > checking_after_surface);
  mock_metadata(out);
  return AX_OK;
}
static ax_status mock_preview(void* context, const char* path, struct ax_package_info* out) {
  (void)context;
  assert(type_is(path, "AXF"));
  ++preview_count;
  mock_metadata(out);
  return preview_result;
}
static ax_status mock_install_progress(void* context, const char* path, struct ax_install_info* out,
                                       ax_install_progress progress, void* progress_context) {
  progress(progress_context, AX_INSTALL_COPYING, 1, 2);
  assert(!display_pending && surface_acquired);
  progress(progress_context, AX_INSTALL_COMMITTING, 0, 0);
  assert(!display_pending && surface_acquired);
  return mock_install(context, path, out);
}
static ax_status mock_resize(void* context, ax_u32 sectors) {
  (void)context;
  assert(!live_handles && sectors == 131072u);
  ++resize_count;
  return AX_OK;
}
static ax_status mock_space(void* context, struct ax_storage_space* out) {
  (void)context;
  ++space_count;
  *out = (struct ax_storage_space){128u << 20, 60u << 20, 4096};
  return AX_OK;
}
static ax_status mock_launch(void* context, const char* path, ax_i32* result) {
  (void)context;
  assert(!live_handles);
  fixture_copy(launched, sizeof(launched), path);
  ++launch_count;
  screen_index ^= 1u;
  fixture_fill(screens[screen_index], sizeof(screens[screen_index]), 4);
  *result = 0;
  return AX_OK;
}
static ax_status mock_migrate(void* context) {
  (void)context;
  assert(!live_handles && !display_pending);
  ++migration_count;
  if (migration_failures) {
    --migration_failures;
    return AX_E_NO_SPACE;
  }
  return migration_result;
}
static ax_status mock_arm_diagnostic(void* context, const char* path) {
  (void)context;
  assert(!live_handles && live_allocations && live_bytes);
  fixture_copy(prepared, sizeof(prepared), path);
  ++prepare_count;
  return prepare_status;
}
static const struct ax_path_api paths = {sizeof(paths), mock_open,     mock_stat,
                                         mock_dir_open, mock_dir_read, mock_dir_close,
                                         mock_mkdir,    mock_unlink,   mock_rename};
static const struct ax_storage_api storage = {
    sizeof(storage), mock_status,   mock_create,           mock_transfer, mock_inspect,
    mock_install,    mock_describe, mock_install_progress, mock_resize,   mock_space};
static const struct ax_api api = {.magic = AX_API_MAGIC,
                                  .major = AX_ABI_MAJOR,
                                  .capabilities = AX_CAP_SYSTEM_SERVICES,
                                  .context = &surface_acquired,
                                  .query_service = mock_query,
                                  .minor = AX_ABI_MINOR,
                                  .size = sizeof(api),
                                  .key_wait = mock_key,
                                  .pixel = mock_pixel,
                                  .line = mock_line,
                                  .file_read = mock_read,
                                  .file_write = mock_write,
                                  .file_close = mock_close,
                                  .mem_alloc = mock_alloc,
                                  .mem_free = mock_free,
                                  .managed_surface = mock_surface,
                                  .managed_redraw = mock_redraw,
                                  .file_seek = mock_seek,
                                  .file_size = mock_size,
                                  .paths = &paths,
                                  .storage = &storage};
static const struct ax_shell_ops ops = {
    .size = sizeof(ops), .context = 0, .launch = mock_launch, .preview = mock_preview};

static void key_sequence(const ax_u32* sequence, size_t n) {
  keys = sequence;
  key_count = n;
  key_index = 0;
}
#define KEYS(...)                                                                                  \
  do {                                                                                             \
    const ax_u32 sequence[] = {__VA_ARGS__};                                                       \
    key_sequence(sequence, sizeof(sequence) / sizeof(sequence[0]));
#define END_KEYS                                                                                   \
  assert(key_index == key_count);                                                                  \
  }                                                                                                \
  while (0)

static void setup(const char* parent, const char* name) {
  assert(!live_handles && !live_allocations && !live_bytes);
  fixture_format(root, sizeof(root), "%s/%s", parent, name);
  assert(!mkdir(root, 0700));
  assert(!mock_mkdir(0, "/Apps"));
  peak_bytes = 0;
  launch_count = install_count = describe_count = 0;
  preview_count = checking_after_surface = 0;
  transfer_count = resize_count = 0;
  preview_result = AX_OK;
  present_result = AX_OK;
  present_count = 0;
  display_pending = 0;
  surface_acquired = 0;
  read_limit = 83;
  write_limit = 17;
  write_budget = -1;
  directory_budget = -1;
  directory_close_status = AX_OK;
  prepare_count = migration_count = migration_failures = 0;
  create_count = create_sectors = space_count = status_count = 0;
  disk_result = migration_result = AX_OK;
  create_result = AX_E_EXISTS;
  inspect_status = prepare_status = AX_OK;
  installed_kind = AX_INSTALL_AXF;
  inspected_app_id = 7;
  prepared[0] = 0;
}
static void file_data(const char* path, const void* data, size_t size) {
  char host[4096];
  full_path(host, path);
  FILE* file = fopen(host, "wb");
  assert(file && fwrite(data, 1, size, file) == size && !fclose(file));
}
static int exists(const char* path) {
  struct ax_path_info info;
  return mock_stat(0, path, &info) == AX_OK;
}
static struct shell* shell_new(void) {
  struct shell* s = mock_alloc(0, sizeof(*s));
  *s = (struct shell){0};
  s->api = &api;
  s->ops = &ops;
  ax_shell_settings_defaults(&s->settings);
  s->preferences = s->settings.values;
  presentation(s);
  s->path = duplicate(s, "/Apps");
  assert(s->path);
  refresh(s, 0, 0);
  return s;
}
static void shell_free(struct shell* s) {
  free_names(s, &s->marks);
  free_names(s, &s->clipboard);
  release(s, s->icon_path);
  release(s, s->path);
  invalidate_pages(s);
  release(s, s);
  assert(!live_handles && !live_allocations && !live_bytes && opened == closed);
}
static void paging_test(const char* directory) {
  setup(directory, "paging");
  char name[64], bytes[160];
  fixture_fill(bytes, sizeof(bytes), 'x');
  for (unsigned i = 0; i < 113; ++i) {
    unsigned n = i * 47u % 113u;
    fixture_format(name, sizeof(name), "/Apps/ITEM%03u.TXT", n);
    file_data(name, bytes, 113u - n);
  }
  assert(!mock_mkdir(0, "/Apps/ZZZ"));
  assert(!mock_mkdir(0, "/Apps/AAA"));
  struct shell* s = shell_new();
  assert(s->count == 115 && s->rows == ROWS && !strcmp(s->entries[0].name, "AAA"));
  assert(!strcmp(s->entries[1].name, "ZZZ"));
  unsigned seen = 0;
  char previous[AX_PATH_NAME_BYTES] = "";
  while (1) {
    assert(!live_handles);
    for (unsigned i = 0; i < s->rows; ++i) {
      if (seen >= 2) {
        fixture_format(name, sizeof(name), "ITEM%03u.TXT", seen - 2u);
        assert(!strcmp(s->entries[i].name, name));
        assert(!previous[0] || compare_text(previous, name) < 0);
        fixture_copy(previous, sizeof(previous), name);
      }
      ++seen;
    }
    if (s->first + s->rows == s->count)
      break;
    page(s, 1, 0);
  }
  assert(seen == 115);
  while (s->first)
    page(s, 0, 0);
  assert(!strcmp(s->entries[0].name, "AAA"));
  s->sort = 2;
  refresh(s, 0, 0);
  assert(!strcmp(s->entries[2].name, "ITEM112.TXT"));
  /* Removing every entry from the last viewed page still restores a valid
   * previous page, instead of leaving a stale selection/empty screen. */
  while (s->first + s->rows < s->count)
    page(s, 1, 0);
  for (unsigned i = 0; i < s->rows; ++i) {
    fixture_format(name, sizeof(name), "/Apps/%s", s->entries[i].name);
    assert(!mock_unlink(0, name));
  }
  refresh(s, 1, 0);
  assert(s->rows && s->selected < s->rows && s->first + s->rows == s->count);
  assert(peak_bytes < 12288 + sizeof(struct shell_page_cache));
  shell_free(s);
}
static void page_reuse_test(const char* directory) {
  setup(directory, "page-reuse");
  char path[64];
  for (unsigned i = 0; i < 44; ++i) {
    fixture_format(path, sizeof(path), "/Apps/F%02u.TXT", i * 17u % 44u);
    file_data(path, "x", 1);
  }
  struct shell* s = shell_new();
  static const struct ax_text_service native_rows;
  /* This traversal does not draw: only the native font's five-row geometry
   * is needed to reproduce 41 Down presses in the observed 44-entry list. */
  s->text_service = &native_rows;
  s->font_height = 12;
  directory_opens = directory_reads = 0;
  refresh(s, 0, 0);
  size_t initial_bytes = live_bytes;
  assert(!s->page_cache && s->rows == 5 && directory_opens == 1);
  for (unsigned i = 0; i < 41; ++i) {
    navigate(s, AX_KEY_DOWN, 0);
    assert(!live_handles);
  }
  assert(s->first == 40 && s->rows == 4 && s->selected == 1 && s->count == 44);
  assert(!strcmp(s->entries[s->selected].name, "F41.TXT"));
  assert(directory_opens == 5 && directory_reads == 5 * 47);
  assert(live_bytes == initial_bytes + sizeof(struct shell_page_cache));
  printf("Shell 44-entry/41-Down: scans=%u, reads=%u, initial=%zu, optional=%zu, peak=%zu\n",
         directory_opens, directory_reads, initial_bytes, sizeof(struct shell_page_cache),
         peak_bytes);
  /* The cached partial last page must round-trip with its full predecessor. */
  for (unsigned i = 0; i < 8; ++i) {
    page(s, 0, 0);
    assert(s->first == 35 && s->rows == 5 && !strcmp(s->entries[4].name, "F39.TXT"));
    page(s, 1, 0);
    assert(s->first == 40 && s->rows == 4 && !strcmp(s->entries[3].name, "F43.TXT"));
  }
  assert(directory_opens == 5);
  while (s->first) {
    page(s, 0, 0);
    for (unsigned i = 0; i < s->rows; ++i) {
      fixture_format(path, sizeof(path), "F%02u.TXT", s->first + i);
      assert(!strcmp(s->entries[i].name, path));
    }
  }
  /* A refresh drops both the old page and its allocation before enumeration.
   * A renamed entry in a formerly cached page cannot remain visible. */
  assert(!mock_rename(0, "/Apps/F08.TXT", "/Apps/ZZ.TXT"));
  refresh(s, 0, 0);
  assert(!s->page_cache && live_bytes == initial_bytes);
  page(s, 1, 0);
  assert(!strcmp(s->entries[3].name, "F09.TXT"));
  /* Partial reads and close errors publish no cached entries. */
  directory_budget = 3;
  page(s, 1, 0); /* Cached page succeeds without consulting the directory. */
  assert(s->directory_status == AX_OK && s->rows);
  page(s, 1, 0); /* A cache miss exercises the failing read. */
  assert(s->directory_status == AX_E_IO && !s->rows && !s->page_cache);
  directory_budget = -1;
  refresh(s, 0, 0);
  directory_close_status = AX_E_IO;
  page(s, 1, 0);
  assert(s->directory_status == AX_E_IO && !s->rows && !s->page_cache);
  directory_close_status = AX_OK;
  refresh(s, 0, 0);
  directory_opens = directory_reads = 0;
  allocation_budget = 0;
  for (unsigned i = 0; i < 41; ++i)
    navigate(s, AX_KEY_DOWN, 0);
  allocation_budget = -1;
  assert(s->first == 40 && s->selected == 1 && !s->page_cache);
  assert(directory_opens == 8 && directory_reads == 8 * 47 && live_bytes == initial_bytes);
  /* The UI ownership path releases the optional buffer before USB takes over,
   * and application return invalidates it before the next directory scan. */
  s->text_service = 0;
  refresh(s, 0, 0);
  page(s, 1, 0);
  assert(s->page_cache);
  handoff_shell = s;
  KEYS(AX_KEY_F1);
  disk_menu(s);
  END_KEYS;
  handoff_shell = 0;
  assert(!s->page_cache);
  page(s, 1, 0);
  assert(s->page_cache);
  application_returned(s, AX_OK, 0);
  assert(!s->page_cache);
  page(s, 1, 0);
  assert(s->page_cache);
  KEYS(AX_KEY_F6);
  settings_page(s);
  END_KEYS;
  assert(!s->page_cache);
  page(s, 1, 0);
  assert(s->page_cache);
  KEYS(AX_KEY_F6);
  disk_information(s);
  END_KEYS;
  assert(!s->page_cache);
  page(s, 1, 0);
  assert(s->page_cache);
  KEYS(AX_KEY_F6);
  disk_menu(s);
  END_KEYS;
  assert(!s->page_cache);
  /* A path switch and both copy/move transactions invalidate before a write,
   * even when their target folder already has an adjacent page cached. */
  assert(!mock_mkdir(0, "/Apps/Target"));
  for (unsigned i = 0; i < 20; ++i) {
    fixture_format(path, sizeof(path), "/Apps/Target/T%02u.TXT", i);
    file_data(path, "t", 1);
  }
  for (int moving = 0; moving < 2; ++moving) {
    change_path(s, duplicate(s, "/Apps"), 0);
    s->selected = (ax_u32)moving + 1u; /* Target folder sorts before F00/F01. */
    capture(s, moving);
    page(s, 1, 0);
    assert(s->page_cache);
    change_path(s, duplicate(s, "/Apps/Target"), 0);
    assert(!s->page_cache);
    page(s, 1, 0);
    assert(s->page_cache);
    handoff_shell = s;
    paste(s);
    handoff_shell = 0;
    assert(!s->page_cache);
  }
  assert(exists("/Apps/F00.TXT") && exists("/Apps/Target/F00.TXT"));
  assert(!exists("/Apps/F01.TXT") && exists("/Apps/Target/F01.TXT"));
  shell_free(s);
}
static void file_operations_test(const char* directory) {
  setup(directory, "operations");
  assert(!mock_mkdir(0, "/Apps/SOURCE"));
  assert(!mock_mkdir(0, "/Apps/SOURCE/DEEP"));
  unsigned char data[3073];
  for (unsigned i = 0; i < sizeof(data); ++i)
    data[i] = (unsigned char)(i * 29u);
  file_data("/Apps/SOURCE/DEEP/DATA.BIN", data, sizeof(data));
  struct shell* s = shell_new();
  assert(!walk(s, "/Apps/SOURCE", "/Apps/TARGET"));
  char host[4096];
  full_path(host, "/Apps/TARGET/DEEP/DATA.BIN");
  FILE* check = fopen(host, "rb");
  unsigned char readback[sizeof(data)];
  assert(check && fread(readback, 1, sizeof(readback), check) == sizeof(readback));
  assert(!memcmp(data, readback, sizeof(data)) && !fclose(check));
  assert(walk(s, "/Apps/SOURCE", "/Apps/TARGET") == AX_E_EXISTS);
  assert(walk(s, "/Apps/SOURCE", "/Apps/SOURCE/LOOP") == AX_E_ARGUMENT);
  assert(!exists("/Apps/SOURCE/LOOP"));
  write_budget = 101;
  assert(walk(s, "/Apps/SOURCE/DEEP/DATA.BIN", "/Apps/PARTIAL.BIN") == AX_E_NO_SPACE);
  assert(!exists("/Apps/PARTIAL.BIN") && exists("/Apps/SOURCE/DEEP/DATA.BIN"));
  write_budget = -1;
  assert(!mock_rename(0, "/Apps/TARGET", "/Apps/MOVED"));
  assert(!walk(s, "/Apps/MOVED", 0));
  assert(!exists("/Apps/MOVED") && exists("/Apps/SOURCE/DEEP/DATA.BIN"));
  /* No C recursion: a deep path allocates one frame per level then releases
   * everything, including on allocation failure. */
  allocation_budget = 0;
  assert(walk(s, "/Apps/SOURCE", "/Apps/NO-MEMORY") == AX_E_RESOURCE);
  allocation_budget = -1;
  assert(!exists("/Apps/NO-MEMORY"));
  shell_free(s);
}
static void ui_test(const char* directory) {
  setup(directory, "ui");
  file_data("/Apps/ALPHA.AXF", "a", 1);
  file_data("/Apps/BETA.AXF", "b", 1);
  check_after_launch = 1;
  KEYS(AX_KEY_DOWN, AX_KEY_F1, AX_KEY_ON_C);
  assert(ax_shell_run(&api, &ops) == AX_OK);
  END_KEYS;
  assert(launch_count == 1 && !strcmp(launched, "/Apps/BETA.AXF"));
  assert(!check_after_launch && !live_allocations && !live_handles);
  /* Real ALPHA+letter input makes a directory, then softkey rename edits
   * its name. Every interaction is driven by the actual production loop. */
  KEYS(KEY_SHIFT, AX_KEY_F4, KEY_ALPHA, 16, KEY_ALPHA, 17, 42, KEY_ENTER, AX_KEY_F2, AX_KEY_F4,
       KEY_ALPHA, 18, KEY_ENTER, AX_KEY_ON_C);
  assert(ax_shell_run(&api, &ops) == AX_OK);
  END_KEYS;
  assert(exists("/Apps/C") && !exists("/Apps/AB1"));
  assert(!live_allocations && !live_handles);
  /* Multiselect captures only marked paths. Navigate to a target through
   * the tree, paste, move one item back, and recursively delete the target. */
  struct shell* s = shell_new();
  s->selected = 1; /* ALPHA.AXF after C directory */
  mark(s);
  ++s->selected;
  mark(s);
  assert(s->marked == 2);
  capture(s, 0);
  change_path(s, duplicate(s, "/Apps/C"), 0);
  paste(s);
  assert(exists("/Apps/C/ALPHA.AXF") && exists("/Apps/C/BETA.AXF"));
  assert(s->count == 2);
  /* Existing destination is reported, never truncated. */
  KEYS(AX_KEY_F6);
  paste(s);
  END_KEYS;
  assert(exists("/Apps/ALPHA.AXF") && exists("/Apps/C/ALPHA.AXF"));
  KEYS(AX_KEY_F2, AX_KEY_F6);
  directory_tree(s);
  END_KEYS;
  assert(!strcmp(s->path, "/Apps"));
  shell_free(s);
}
static void update_and_disk_test(const char* directory) {
  setup(directory, "update");
  installed_kind = AX_INSTALL_AXRT;
  file_data("/Apps/UPDATE.AXRT", "runtime", 7);
  struct shell* s = shell_new();
  KEYS(AX_KEY_F6);
  update_runtime(s, "/Apps/UPDATE.AXRT");
  END_KEYS;
  assert(!install_count);
  KEYS(AX_KEY_F1, AX_KEY_F6);
  update_runtime(s, "/Apps/UPDATE.AXRT");
  END_KEYS;
  assert(install_count == 1);
  installed_kind = AX_INSTALL_AXF;
  KEYS(AX_KEY_F6);
  update_runtime(s, "/Apps/UPDATE.AXRT");
  END_KEYS;
  assert(install_count == 1);
  installed_kind = AX_INSTALL_AXRT;
  KEYS(AX_KEY_F1);
  disk_menu(s);
  END_KEYS;
  assert(transfer_count == 1);
  KEYS(AX_KEY_DOWN, AX_KEY_DOWN, AX_KEY_DOWN, AX_KEY_F1, AX_KEY_DOWN, AX_KEY_DOWN, AX_KEY_F1,
       AX_KEY_F1);
  disk_menu(s);
  END_KEYS;
  assert(resize_count == 1);
  shell_free(s);
}
static void preview_test(const char* directory) {
  setup(directory, "preview");
  char data[2000];
  for (unsigned i = 0; i < sizeof(data); ++i)
    data[i] = i % 11 == 10 ? '\n' : (char)('A' + i % 26);
  file_data("/Apps/TEXT.TXT", data, sizeof(data));
  struct shell* s = shell_new();
  KEYS(AX_KEY_F2, AX_KEY_F2, AX_KEY_F1, AX_KEY_F3, AX_KEY_F6);
  preview(s, "/Apps/TEXT.TXT");
  END_KEYS;
  assert(!live_handles);
  shell_free(s);
}
static void metadata_preview_test(const char* directory) {
  setup(directory, "metadata-preview");
  file_data("/Apps/ALPHA.AXF", "a", 1);
  file_data("/Apps/BETA.AXF", "b", 1);
  file_data("/Apps/TEXT.TXT", "text", 4);
  struct shell* s = shell_new();
  draw(s, 0);
  assert(preview_count == 1 && !describe_count && s->icon_info.icon_width == 16);
  draw(s, 0);
  assert(preview_count == 1 && !describe_count); /* Cached only for this path. */
  navigate(s, AX_KEY_DOWN, 0);
  draw(s, 0);
  assert(preview_count == 2 && !describe_count);
  navigate(s, AX_KEY_DOWN, 0);
  draw(s, 0);
  assert(preview_count == 2 && !describe_count && !s->icon_info.icon_width);
  navigate(s, AX_KEY_UP, 0);
  draw(s, 0);
  assert(preview_count == 3 && !describe_count && s->icon_info.icon_width == 16);
  navigate(s, AX_KEY_UP, 0);
  preview_result = AX_E_TYPE;
  draw(s, 0);
  assert(preview_count == 4 && !describe_count && !s->icon_info.icon_width);
  draw(s, 0);
  assert(preview_count == 4); /* Repaint does not retry a failed preview. */
  preview_result = AX_OK;
  navigate(s, AX_KEY_DOWN, 0);
  allocation_budget = 0;
  draw(s, 0);
  assert(preview_count == 4 && !describe_count && !s->icon_info.icon_width && !s->icon_path);
  allocation_budget = -1;
  draw(s, 0);
  assert(preview_count == 5 && !describe_count && s->icon_info.icon_width == 16);
  struct ax_shell_ops no_preview = ops;
  no_preview.preview = 0;
  s->ops = &no_preview;
  draw(s, 0);
  assert(preview_count == 5 && !describe_count && !s->icon_info.icon_width);
  s->ops = &ops;
  checking_after_surface = surface_calls;
  KEYS(AX_KEY_F6);
  details(s, "/Apps/BETA.AXF");
  END_KEYS;
  assert(describe_count == 1 && preview_count == 5);
  checking_after_surface = 0;
  shell_free(s);

  /* The old internal prefix is still usable and has no preview tail at all.
   * ASan catches any attempt to read the callback beyond this allocation. */
  size_t prefix = offsetof(struct ax_shell_ops, preview);
  struct ax_shell_ops* old = malloc(prefix);
  assert(old);
  for (size_t i = 0; i < prefix; ++i)
    ((unsigned char*)old)[i] = ((const unsigned char*)&ops)[i];
  ax_u32 prefix_bytes = (ax_u32)prefix;
  copy_bytes(old, &prefix_bytes, sizeof(prefix_bytes));
  KEYS(AX_KEY_DOWN, AX_KEY_ON_C);
  assert(ax_shell_run(&api, old) == AX_OK);
  END_KEYS;
  free(old);
  assert(preview_count == 5 && describe_count == 1 && !live_allocations && !live_handles);
}
static void migration_gate_test(const char* directory) {
  setup(directory, "migration");
  file_data("/Apps/ALPHA.AXF", "a", 1);
  struct ax_shell_ops migrating = {
      .size = sizeof(migrating), .launch = mock_launch, .migrate = mock_migrate};
  migration_failures = 1;
  migration_count = 0;
  /* Startup failure is visible. RUN remains blocked until the user reaches
   * DISK / RETRY DATA MIGRATION and that callback succeeds. */
  KEYS(AX_KEY_F6, AX_KEY_F1, AX_KEY_F6, AX_KEY_F6, AX_KEY_F6, AX_KEY_F4, AX_KEY_DOWN, AX_KEY_DOWN,
       AX_KEY_DOWN, AX_KEY_DOWN, AX_KEY_F1, AX_KEY_F6, AX_KEY_F1, AX_KEY_ON_C);
  assert(ax_shell_run(&api, &migrating) == AX_OK);
  END_KEYS;
  assert(migration_count == 2 && launch_count == 1);
  assert(!live_allocations && !live_handles);
  struct shell* s = shell_new();
  s->ops = &migrating;
  s->migration_status = AX_E_NO_SPACE;
  unsigned previous = migration_count;
  KEYS(AX_KEY_DOWN, AX_KEY_DOWN, AX_KEY_DOWN, AX_KEY_F1, AX_KEY_DOWN, AX_KEY_DOWN, AX_KEY_F1,
       AX_KEY_F1);
  disk_menu(s);
  END_KEYS;
  assert(migration_count == previous + 1 && s->migration_status == AX_OK);
  shell_free(s);
}
static void first_capacity_test(const char* directory) {
  struct ax_shell_ops migrating = {
      .size = sizeof(migrating), .launch = mock_launch, .migrate = mock_migrate};
  static const ax_u32 capacities[] = {32, 16, 64, 20};
  for (unsigned i = 0; i < 4; ++i) {
    char fixture[32];
    fixture_format(fixture, sizeof(fixture), "first-capacity-%u", i);
    setup(directory, fixture);
    file_data("/Apps/ALPHA.AXF", "a", 1);
    disk_result = AX_E_NOT_FOUND;
    migration_result = AX_MIGRATION_NEEDS_VOLUME;
    create_result = AX_OK;
    ax_u32 sequence[20];
    unsigned n = 0;
    for (unsigned j = 0; j < i; ++j)
      sequence[n++] = AX_KEY_DOWN;
    sequence[n++] = AX_KEY_F1;
    if (i == 3) {
      sequence[n++] = AX_KEY_F4; /* Clear the custom default "32". */
      sequence[n++] = 43;        /* Physical digit 2. */
      sequence[n++] = 47;        /* Physical digit 0. */
      sequence[n++] = KEY_ENTER;
    }
    sequence[n++] = AX_KEY_F1; /* Confirm explicit creation. */
    sequence[n++] = AX_KEY_F1; /* RUN only after the second migration succeeds. */
    sequence[n++] = AX_KEY_ON_C;
    key_sequence(sequence, n);
    assert(ax_shell_run(&api, &migrating) == AX_OK);
    assert(key_index == key_count && create_count == 1 && migration_count == 2);
    assert(create_sectors == capacities[i] * 2048u && launch_count == 1 && space_count == 1);
    assert(!live_allocations && !live_handles);
  }
  setup(directory, "first-cancel");
  file_data("/Apps/ALPHA.AXF", "a", 1);
  disk_result = AX_E_NOT_FOUND;
  migration_result = AX_MIGRATION_NEEDS_VOLUME;
  create_result = AX_OK;
  KEYS(AX_KEY_F6, AX_KEY_F1, AX_KEY_F6, AX_KEY_ON_C);
  assert(ax_shell_run(&api, &migrating) == AX_OK);
  END_KEYS;
  assert(!create_count && !launch_count && migration_count == 1);
  struct shell* s = shell_new();
  s->ops = &migrating;
  s->migration_status = AX_MIGRATION_NEEDS_VOLUME;
  /* Cancelling the confirmation also preserves the first-volume gate. */
  KEYS(AX_KEY_F1, AX_KEY_F6);
  migrate_data(s, 0);
  END_KEYS;
  assert(s->migration_status == AX_MIGRATION_NEEDS_VOLUME && !create_count);
  /* File/disk tools remain available; explicit CREATE retries the selection. */
  KEYS(AX_KEY_DOWN, AX_KEY_DOWN, AX_KEY_F1, AX_KEY_DOWN, AX_KEY_F1, AX_KEY_F1);
  disk_menu(s);
  END_KEYS;
  assert(s->migration_status == AX_OK && create_count == 1 && create_sectors == 32768);
  shell_free(s);
  setup(directory, "first-recovery");
  disk_result = AX_E_NOT_FOUND;
  migration_result = AX_E_DIRTY;
  create_result = AX_OK;
  KEYS(AX_KEY_F6, AX_KEY_ON_C);
  assert(ax_shell_run(&api, &migrating) == AX_OK);
  END_KEYS;
  assert(!create_count && !space_count && migration_count == 1);
  s = shell_new();
  s->ops = &migrating;
  s->migration_status = AX_E_DIRTY;
  KEYS(AX_KEY_DOWN, AX_KEY_DOWN, AX_KEY_F1, AX_KEY_F6);
  disk_menu(s);
  END_KEYS;
  assert(!create_count && !space_count); /* Lost-volume recovery cannot use CREATE. */
  /* An unknown read error remains retryable without becoming fresh by default. */
  migration_result = AX_E_IO;
  KEYS(AX_KEY_F6);
  migrate_data(s, 0);
  END_KEYS;
  assert(s->migration_status == AX_E_IO && !create_count);
  migration_result = AX_MIGRATION_NEEDS_VOLUME;
  create_result = AX_E_NO_SPACE;
  KEYS(AX_KEY_F1, AX_KEY_F1, AX_KEY_F6);
  migrate_data(s, 0);
  END_KEYS;
  assert(s->migration_status == AX_E_NO_SPACE && create_count == 1 && !launch_count);
  create_result = AX_OK;
  KEYS(AX_KEY_DOWN, AX_KEY_F1, AX_KEY_F1);
  migrate_data(s, 0);
  END_KEYS;
  assert(s->migration_status == AX_OK && create_count == 2 && create_sectors == 32768);
  /* An existing volume never opens the capacity selector during migration. */
  unsigned previous_space = space_count;
  migrate_data(s, 0);
  assert(space_count == previous_space && create_count == 2);
  shell_free(s);
}
static void directory_failure_test(const char* directory) {
  setup(directory, "directory-errors");
  file_data("/Apps/A.TXT", "a", 1);
  file_data("/Apps/B.TXT", "b", 1);
  struct shell* s = shell_new();
  assert(s->rows == 2);
  s->selected = 1;
  directory_budget = 3;
  refresh(s, 1, 0);
  assert(s->directory_status == AX_E_IO);
  assert(!s->rows && !s->count && !s->first && !s->selected && !live_handles);
  directory_budget = -1;
  refresh(s, 0, 0);
  assert(s->directory_status == AX_OK && s->rows == 2 && !s->selected);
  shell_free(s);
}
static void maintenance_test(const char* directory) {
  setup(directory, "maintenance");
  file_data("/Apps/MAINTENANCE.AXF", "a", 1);
  inspected_app_id = AX_DIAGNOSTIC_APP_ID;
  struct ax_shell_ops maintenance = {.size = sizeof(maintenance),
                                     .launch = mock_launch,
                                     .migrate = mock_migrate,
                                     .arm_diagnostic = mock_arm_diagnostic};
  migration_failures = 1;
  /* Close the startup failure dialog, RUN, then confirm. Maintenance remains
   * accessible when ordinary app launches are blocked by failed migration. */
  KEYS(AX_KEY_F6, AX_KEY_F1, AX_KEY_F1, AX_KEY_F6);
  assert(ax_shell_run(&api, &maintenance) == AX_SHELL_RESTART);
  END_KEYS;
  assert(migration_count == 1 && prepare_count == 1 && !launch_count);
  assert(!strcmp(prepared, "/Apps/MAINTENANCE.AXF"));
  assert(!live_allocations && !live_handles && !live_bytes);

  prepare_count = 0;
  KEYS(AX_KEY_F1, AX_KEY_F6, AX_KEY_ON_C);
  assert(ax_shell_run(&api, &maintenance) == AX_OK);
  END_KEYS;
  assert(!prepare_count && !launch_count && !live_allocations && !live_handles);

  prepare_status = AX_E_IO;
  KEYS(AX_KEY_F1, AX_KEY_F1, AX_KEY_F6, AX_KEY_ON_C);
  assert(ax_shell_run(&api, &maintenance) == AX_OK);
  END_KEYS;
  assert(prepare_count == 1 && !launch_count && !live_allocations && !live_handles);
  prepare_status = AX_OK;

  prepare_count = 0;
  maintenance.arm_diagnostic = 0;
  KEYS(AX_KEY_F1, AX_KEY_F6, AX_KEY_ON_C);
  assert(ax_shell_run(&api, &maintenance) == AX_OK);
  END_KEYS;
  assert(!prepare_count && !launch_count && !live_allocations && !live_handles);
  maintenance.arm_diagnostic = mock_arm_diagnostic;

  inspect_status = AX_E_IO;
  KEYS(AX_KEY_F1, AX_KEY_F6, AX_KEY_ON_C);
  assert(ax_shell_run(&api, &maintenance) == AX_OK);
  END_KEYS;
  assert(!prepare_count && !launch_count && !live_allocations && !live_handles);
  inspect_status = AX_OK;

  installed_kind = AX_INSTALL_AXRT;
  KEYS(AX_KEY_F1, AX_KEY_F6, AX_KEY_ON_C);
  assert(ax_shell_run(&api, &maintenance) == AX_OK);
  END_KEYS;
  assert(!prepare_count && !launch_count && !live_allocations && !live_handles);
  installed_kind = AX_INSTALL_AXF;

  /* Details / RUN must return directly through the same handoff. Mark and
   * copy first so scope exit also proves ownership of clipboard allocations. */
  KEYS(AX_KEY_F2, AX_KEY_F3, AX_KEY_F6, AX_KEY_F6, AX_KEY_F2, AX_KEY_F1, AX_KEY_F1, AX_KEY_F6);
  assert(ax_shell_run(&api, &maintenance) == AX_SHELL_RESTART);
  END_KEYS;
  assert(prepare_count == 1 && !launch_count && !live_allocations && !live_handles && !live_bytes);
  /* A historical AXUN binary has no archive-only guarantee. It must not be
   * launched or handed to the old maintenance path, even after migration. */
  prepare_count = 0;
  inspected_app_id = AX_MAINTENANCE_APP_ID;
  KEYS(AX_KEY_F1, AX_KEY_F6, AX_KEY_ON_C);
  assert(ax_shell_run(&api, &maintenance) == AX_OK);
  END_KEYS;
  assert(!prepare_count && !launch_count && !live_allocations && !live_handles);
}
static void* deferred_snapshot;
static ax_u32 deferred_bytes;
static ax_status deferred_status;
static ax_status mock_defer(void* context, const char* path, const void* snapshot, ax_u32 bytes) {
  (void)context;
  assert(!live_handles && live_allocations);
  assert(!handoff_shell || !handoff_shell->page_cache);
  if (deferred_status)
    return deferred_status;
  void* copy = malloc(bytes);
  assert(copy);
  copy_bytes(copy, snapshot, bytes);
  free(deferred_snapshot);
  deferred_snapshot = copy;
  deferred_bytes = bytes;
  fixture_copy(launched, sizeof(launched), path);
  return AX_OK;
}
static struct ax_shell_storage_plan plan_fixture;
static ax_status plan_result;
static unsigned plan_calls;
static int planned_grow;
static ax_status mock_storage_plan(void* context, ax_u32 sectors, int grow,
                                   struct ax_shell_storage_plan* out) {
  (void)context;
  assert(out->size == sizeof(*out) && out->requested_sectors == sectors && !live_handles);
  ++plan_calls;
  planned_grow = grow;
  *out = plan_fixture;
  return plan_result;
}
static void storage_plan_test(const char* directory) {
  setup(directory, "storage-plan");
  unsigned before_resize = resize_count;
  struct shell* s = shell_new();
  struct ax_shell_ops providers = ops;
  providers.storage_plan = mock_storage_plan;
  s->ops = &providers;
  plan_fixture = (struct ax_shell_storage_plan){
      sizeof(plan_fixture), 15u,     65536u, (32u << 20) + 4096u, (32u << 20) + 4096u,
      (28u << 20) - 4096u,  4u << 20};
  KEYS(AX_KEY_F6);
  assert(confirm_storage_plan(s, 65536u, 0) == AX_E_CANCELLED);
  END_KEYS;
  assert(plan_calls == 1 && !planned_grow && !create_count && resize_count == before_resize);
  KEYS(AX_KEY_F1);
  assert(confirm_storage_plan(s, 65536u, 1) == AX_OK);
  END_KEYS;
  assert(planned_grow && !create_count && resize_count == before_resize); /* Read-only. */
  plan_fixture.original_free_after = plan_fixture.reserve_bytes - 1u;
  assert(confirm_storage_plan(s, 65536u, 1) == AX_E_NO_SPACE);
  plan_fixture.requested_sectors = 32768u;
  assert(confirm_storage_plan(s, 65536u, 1) == AX_E_TYPE);
  plan_result = AX_E_IO;
  assert(confirm_storage_plan(s, 65536u, 1) == AX_E_IO);
  plan_result = AX_E_UNAVAILABLE;
  KEYS(AX_KEY_F1);
  assert(confirm_storage_plan(s, 65536u, 0) == AX_OK);
  END_KEYS;
  plan_result = AX_OK;
  plan_fixture.requested_sectors = 65536u;
  plan_fixture.original_free_after = 8u << 20;
  create_result = AX_OK;
  KEYS(AX_KEY_F1, AX_KEY_F1);
  assert(create_volume(s) == AX_OK);
  END_KEYS;
  assert(create_count == 1 && create_sectors == 65536u && !planned_grow);
  shell_free(s);
}
static void deferred_launch_test(const char* directory) {
  setup(directory, "deferred-launch");
  file_data("/Apps/ALPHA.AXF", "a", 1);
  file_data("/Apps/BETA.AXF", "b", 1);
  for (unsigned i = 0; i < 15; ++i) {
    char path[64];
    fixture_format(path, sizeof(path), "/Apps/Z%02u.TXT", i);
    file_data(path, "z", 1);
  }
  struct ax_shell_ops dispatch = {
      .size = sizeof(dispatch), .migrate = mock_migrate, .defer_launch = mock_defer};
  struct shell* s = shell_new();
  s->ops = &dispatch;
  mark(s);
  s->selected = 1;
  mark(s);
  capture(s, 1);
  s->menu = 2;
  s->preferences.status = AX_SHELL_STATUS_DUAL_BARS;
  size_t retained = live_bytes;
  page(s, 1, 0);
  page(s, 0, 0);
  s->selected = 1;
  assert(s->page_cache && live_bytes == retained + sizeof(struct shell_page_cache));
  handoff_shell = s;
  deferred_status = AX_E_RESOURCE;
  KEYS(AX_KEY_F6);
  run_application(s, "/Apps/BETA.AXF");
  END_KEYS;
  assert(!s->maintenance && s->marked == 2 && live_bytes == retained && !deferred_snapshot);
  assert(!s->page_cache);
  deferred_status = AX_OK;
  run_application(s, "/Apps/BETA.AXF");
  assert(s->maintenance == AX_SHELL_LAUNCH && !launch_count && !live_handles);
  handoff_shell = 0;
  shell_free(s);
  printf("Shell deferred: host struct=%zu, state_before=%zu, snapshot=%u, state_after=%zu\n",
         sizeof(struct shell), retained, deferred_bytes, live_bytes);
  /* The resident-owned copy is the only surviving state while the app runs. */
  assert(!live_bytes && !live_allocations && !strcmp(launched, "/Apps/BETA.AXF"));
  s = shell_new();
  retained = live_bytes;
  for (int budget = 0; budget < 5; ++budget) {
    allocation_budget = budget;
    assert(restore_snapshot(s, deferred_snapshot, deferred_bytes) == AX_E_RESOURCE);
    assert(live_bytes == retained && !s->marks && !s->clipboard);
  }
  allocation_budget = -1;
  for (ax_u32 bytes = 0; bytes < deferred_bytes; ++bytes)
    assert(restore_snapshot(s, deferred_snapshot, bytes) == AX_E_TYPE);
  directory_opens = directory_reads = 0;
  assert(restore_snapshot(s, deferred_snapshot, deferred_bytes) == AX_OK);
  assert(directory_opens == 1);
  assert(s->selected == 1 && !strcmp(s->entries[s->selected].name, "BETA.AXF"));
  assert(s->marked == 2 && is_marked(s, "ALPHA.AXF") && is_marked(s, "BETA.AXF"));
  assert(s->menu == 2 && s->moving && s->preferences.status == AX_SHELL_STATUS_DUAL_BARS);
  assert(!strcmp(s->clipboard->text, "/Apps/ALPHA.AXF"));
  assert(!strcmp(s->clipboard->next->text, "/Apps/BETA.AXF"));
  /* An application may move the old page anchor. Resume must enumerate the
   * current directory once and retain the surviving focus, without reusing a
   * cached page from before the application ran. */
  assert(mock_rename(0, "/Apps/ALPHA.AXF", "/ALPHA.SAVED") == AX_OK);
  directory_opens = directory_reads = 0;
  assert(restore_snapshot(s, deferred_snapshot, deferred_bytes) == AX_OK);
  assert(directory_opens == 1 && !s->directory_status && !s->page_cache);
  assert(!strcmp(s->entries[s->selected].name, "BETA.AXF"));
  assert(mock_rename(0, "/ALPHA.SAVED", "/Apps/ALPHA.AXF") == AX_OK);
  shell_free(s);
  dispatch.resume = deferred_snapshot;
  dispatch.resume_bytes = deferred_bytes;
  dispatch.launch_result = -3;
  KEYS(AX_KEY_ON_C);
  assert(ax_shell_run(&api, &dispatch) == AX_OK);
  END_KEYS;
  assert(!migration_count && !launch_count && !live_allocations && !live_handles);
  /* A missing terminator cannot cause a partial restore or startup writes. */
  ((char*)deferred_snapshot)[deferred_bytes - 1u] = 'x';
  assert(ax_shell_run(&api, &dispatch) == AX_E_TYPE);
  assert(!migration_count && !live_allocations && !live_handles);
  free(deferred_snapshot);
  deferred_snapshot = 0;
  /* The production loop leaves directly after RUN, with every Shell object
   * released before the dispatcher receives the launch request. */
  dispatch.resume = 0;
  dispatch.resume_bytes = 0;
  KEYS(AX_KEY_F2, AX_KEY_F3, AX_KEY_F1);
  assert(ax_shell_run(&api, &dispatch) == AX_SHELL_LAUNCH);
  END_KEYS;
  assert(migration_count == 1 && !live_allocations && !live_handles && !launch_count);
  free(deferred_snapshot);
  deferred_snapshot = 0;
}
static void bounded_utf8_test(void) {
  /* Deliberately omit terminators: the span helper must obey its byte extent. */
  const char one[] = {(char)0xF0};
  const char two[] = {(char)0xE4, (char)0xB8};
  const char three[] = {(char)0xF0, (char)0x9F, (char)0x98};
  const char four[] = {(char)0xF0, (char)0x9F, (char)0x98, (char)0x80};
  assert(!utf8_character(0, 0));
  assert(utf8_character(one, sizeof(one)) == 1);
  assert(utf8_character(two, sizeof(two)) == 1);
  assert(utf8_character(three, sizeof(three)) == 1);
  assert(utf8_character(four, sizeof(four)) == 4);
  assert(utf8_character("\xED\xA0\x80", 3) == 1);     /* UTF-16 surrogate. */
  assert(utf8_character("\xF4\x90\x80\x80", 4) == 1); /* Beyond U+10FFFF. */
  ax_u32 characters = 0;
  assert(display_bytes("a\xE4\xB8\xAD"
                       "b",
                       &characters) == 5 &&
         characters == 3);
  assert(display_bytes("\xE4"
                       "A",
                       &characters) == 2 &&
         characters == 2);
  static const char* const expected[] = {"",
                                         "a",
                                         "a",
                                         "a",
                                         "a..",
                                         ("a\xE4\xB8\xAD"
                                          "b")};
  for (ax_u32 capacity = 0; capacity < 6; ++capacity) {
    char output[7] = {'#', '#', '#', '#', '#', '#', '#'};
    shorten(output,
            "a\xE4\xB8\xAD"
            "b",
            capacity, 0);
    assert(!strcmp(output, expected[capacity]));
    assert(output[capacity + 1u] == '#');
  }
}

static ax_status mock_storage_session(void* context, ax_u32 sectors,
                                      const struct ax_storage_presenter* presenter) {
  assert(!context && presenter && presenter->size == sizeof(*presenter) && presenter->draw);
  struct shell* s = presenter->context;
  assert(s && s->api == &api && !live_handles && !s->page_cache);
  if (!sectors) {
    /* The preparation frame is already published before the backend can load
     * its image. It must not leave the previous menu's active softkeys behind. */
    assert(!display_pending && surface_acquired && present_count);
    for (ax_u32 y = 118; y < 127; ++y)
      for (ax_u32 x = 0; x < 256; ++x)
        assert(!screens[0][y][x]);
  }
  struct ax_storage_view view = {sizeof(view),
                                 sectors ? AX_STORAGE_VIEW_CREATE : AX_STORAGE_VIEW_USB,
                                 AX_STORAGE_VIEW_FULL, sectors / 2u, 0};
  presenter->draw(s, &view);
  assert(!display_pending && surface_acquired);
  if (sectors) {
    ++create_count;
    create_sectors = sectors;
  } else {
    ++transfer_count;
  }
  return AX_E_DIRTY;
}

static void storage_presentation_test(const char* directory) {
  setup(directory, "storage-presentation");
  screen_index = 0;
  struct shell* s = shell_new();
  invalidate_pages(s);
  struct ax_shell_ops rendered = ops;
  rendered.storage_session = mock_storage_session;
  s->ops = &rendered;
  assert(storage_session(s, 0) == AX_E_DIRTY && transfer_count == 1);
  assert(storage_session(s, 65536) == AX_E_DIRTY && create_count == 1 && create_sectors == 65536);
  /* A legacy shorter table cannot accidentally call the new tail member. */
  rendered.size = offsetof(struct ax_shell_ops, storage_session);
  assert(storage_session(s, 0) == AX_OK && transfer_count == 2);
  s->ops = &ops;
  screen_index = 0;

  const ax_u32 values[] = {0, 1, 9, 10, 99, 100, 0xffffffffu, 0};
  struct ax_storage_view view = {sizeof(view), AX_STORAGE_VIEW_USB,
                                 AX_STORAGE_VIEW_FULL | AX_STORAGE_VIEW_CONNECTED, 0, 0};
  storage_draw(s, &view);
  unsigned char partial[sizeof(screens[0])];
  unsigned char before[sizeof(screens[0])];
  for (ax_u32 column = 0; column < 2u; ++column) {
    for (ax_u32 i = 0; i < sizeof(values) / sizeof(values[0]); ++i) {
      for (size_t n = 0; n < sizeof(before); ++n)
        before[n] = ((unsigned char*)screens[0])[n];
      view.flags =
          AX_STORAGE_VIEW_CONNECTED | (column ? AX_STORAGE_VIEW_WRITTEN : AX_STORAGE_VIEW_READ);
      if (column)
        view.written_kib = values[i];
      else
        view.read_kib = values[i];
      pixel_count = 0;
      storage_draw(s, &view);
      unsigned partial_pixels = pixel_count;
      assert(!display_pending && partial_pixels < 4096);
      for (size_t n = 0; n < sizeof(partial); ++n) {
        partial[n] = ((unsigned char*)screens[0])[n];
        size_t x = n % 256, y = n / 256;
        size_t left = column ? 140u : 12u, right = column ? 244u : 124u;
        if (x < left || x >= right || y < 86u || y >= 100u)
          assert(partial[n] == before[n]);
      }
      view.flags |= AX_STORAGE_VIEW_FULL;
      pixel_count = 0;
      storage_draw(s, &view);
      assert(pixel_count > 8u * partial_pixels);
      for (size_t n = 0; n < sizeof(partial); ++n)
        assert(((unsigned char*)screens[0])[n] == partial[n]);
    }
  }
  /* Dialogs and progress stay inside G0; a busy page offers no false exit. */
  for (view.phase = AX_STORAGE_VIEW_CONFIRM; view.phase <= AX_STORAGE_VIEW_CREATE; ++view.phase) {
    view.flags = AX_STORAGE_VIEW_FULL | AX_STORAGE_VIEW_DISCONNECTED;
    storage_draw(s, &view);
    assert(!display_pending);
    if (view.phase != AX_STORAGE_VIEW_CONFIRM)
      for (ax_u32 y = 118; y < 127; ++y)
        for (ax_u32 x = 0; x < 256; ++x)
          assert(!screens[0][y][x]);
  }
  shell_free(s);
}
int main(int argc, char** argv) {
  assert(argc == 2);
  bounded_utf8_test();
  paging_test(argv[1]);
  page_reuse_test(argv[1]);
  file_operations_test(argv[1]);
  ui_test(argv[1]);
  update_and_disk_test(argv[1]);
  preview_test(argv[1]);
  metadata_preview_test(argv[1]);
  migration_gate_test(argv[1]);
  first_capacity_test(argv[1]);
  directory_failure_test(argv[1]);
  maintenance_test(argv[1]);
  deferred_launch_test(argv[1]);
  storage_plan_test(argv[1]);
  storage_presentation_test(argv[1]);
  assert(opened == closed && !live_handles && !live_allocations);
  printf("Shell paging, file operations, physical keys, resident return, maintenance, update and "
         "USB: PASS\n");
  return 0;
}
