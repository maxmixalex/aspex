/* Exercise the public C adapters through Runtime ownership and real FatFs.
 * Only the original-OS backing file is replaced by a bounded memory medium. */
#include "aspex_sdk.h"
#include "stock_services.h"
#include "ax_exchange.h"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>

extern int _open(const char*, int, ...);
extern int _close(int);
extern ssize_t _read(int, void*, size_t);
extern ssize_t _write(int, const void*, size_t);
extern off_t _lseek(int, off_t, int);
extern int _fstat(int, struct stat*);
extern int _stat(const char*, struct stat*);
extern int _unlink(const char*);
extern int axc_mkdir(const char*, mode_t);
extern int axc_rename(const char*, const char*);
extern void axc__exit(int) __attribute__((noreturn));
extern ax_status axf_app_entry(const struct ax_api*, const struct ax_call*, struct ax_result*);

static unsigned live, phase;
static unsigned char* medium;
static const ax_u32 medium_bytes = AX_EXCHANGE_HEADER_BYTES + 8192u * 512u;
static void* allocate(ax_u32 count) {
  void* result = malloc(count);
  if (result)
    ++live;
  return result;
}
static void release(void* pointer) {
  if (pointer) {
    assert(live);
    --live;
  }
  free(pointer);
}
static ax_status read_at(void* context, ax_u32 offset, void* data, ax_u32 count) {
  (void)context;
  if (offset > medium_bytes || count > medium_bytes - offset)
    return AX_E_IO;
  /* The exact medium extent is checked before copying. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(data, medium + offset, count);
  return AX_OK;
}
static ax_status write_at(void* context, ax_u32 offset, const void* data, ax_u32 count) {
  (void)context;
  if (offset > medium_bytes || count > medium_bytes - offset)
    return AX_E_IO;
  /* The exact medium extent is checked before copying. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(medium + offset, data, count);
  return AX_OK;
}
static ax_status sync_medium(void* context) {
  (void)context;
  return AX_OK;
}
static ax_u32 size_medium(void* context) {
  (void)context;
  return medium_bytes;
}
static const struct ax_exchange_backend disk = {0,           read_at,  write_at, sync_medium,
                                                size_medium, allocate, release};
ax_status ax_exchange_stock_open(ax_u32 sectors, struct ax_exchange** out) {
  assert(!sectors);
  return ax_exchange_open(&disk, out);
}
ax_status ax_exchange_stock_close(struct ax_exchange* volume) {
  return ax_exchange_close(volume);
}
static const struct ax_resource_backend backend = {.allocate = allocate, .release = release};
void __libc_init_array(void) {}
void axc_exit(int code) {
  axc__exit(code);
}
int axc_main(void) {
  struct stat status;
  char buffer[32] = {0};
  if (!phase) {
    assert(axc_mkdir("ASPEX:/Resources", 0777) == 0);
    assert(axc_mkdir("ASPEX:/Resources", 0777) == -1 && errno == EEXIST);
    assert(_open("ASPEX:/Resources/missing", O_RDONLY) == -1 && errno == ENOENT);
    assert(_open("ASPEX:/../stock", O_WRONLY | O_CREAT | O_TRUNC) == -1 && errno == EINVAL);
    int fd = _open("ASPEX:/Resources/阅读.txt", O_RDWR | O_CREAT | O_EXCL);
    assert(fd >= 4);
    assert(_write(fd, "abcdef", 6) == 6);
    assert(_lseek(fd, -4, SEEK_END) == 2);
    assert(_write(fd, "XY", 2) == 2);
    assert(_lseek(fd, 0, SEEK_SET) == 0);
    assert(_read(fd, buffer, sizeof(buffer)) == 6 && !memcmp(buffer, "abXYef", 6));
    assert(_lseek(fd, 8, SEEK_SET) == 8);
    assert(_write(fd, "Z", 1) == 1);
    assert(_fstat(fd, &status) == 0 && status.st_size == 9);
    assert(_close(fd) == 0);
    assert(_open("ASPEX:/Resources/阅读.txt", O_WRONLY | O_CREAT | O_EXCL) == -1 &&
           errno == EEXIST);
    assert(axc_rename("ASPEX:/Resources/阅读.txt", "ASPEX:/Resources/note.txt") == 0);
    assert(axc_rename("ASPEX:/Resources/note.txt", "note.txt") == -1 && errno == EXDEV);
    fd = _open("aspex:/Resources/note.txt", O_RDWR | O_CREAT | O_APPEND);
    assert(fd > 0 && _lseek(fd, 0, SEEK_SET) == 0 && _write(fd, "!", 1) == 1);
    assert(_close(fd) == 0);
    struct aspex_directory* directory = aspex_opendir("/Resources");
    assert(directory);
    struct ax_directory_entry entry;
    assert(aspex_readdir(directory, &entry) == 1 && !strcmp(entry.name, "note.txt") &&
           entry.info.bytes == 10);
    assert(aspex_readdir(directory, &entry) == 0);
    assert(aspex_closedir(directory) == 0);
    assert(_stat("ASPEX:/Resources", &status) == 0 && S_ISDIR(status.st_mode));
    assert(_stat("/Resources/note.txt", &status) == 0 && status.st_size == 10);
    assert(_stat("exchange:/Resources/note.txt", &status) == 0 && status.st_size == 10);
    assert(_stat("ASPEX:", &status) == 0 && S_ISDIR(status.st_mode));
    /* A 1 MiB external resource exceeds every example image. Write, close,
     * remount via the normal resource API, and verify it in constant memory. */
    int large = _open("ASPEX:/Resources/large.bin", O_WRONLY | O_CREAT | O_EXCL);
    assert(large > 0);
    unsigned char payload[1024];
    for (unsigned chunk = 0; chunk < 1024; ++chunk) {
      for (unsigned i = 0; i < sizeof(payload); ++i)
        payload[i] = (unsigned char)(chunk * 13u + i * 17u);
      assert(_write(large, payload, sizeof(payload)) == sizeof(payload));
    }
    assert(_close(large) == 0);
    large = _open("/Resources/large.bin", O_RDONLY);
    assert(large > 0 && _fstat(large, &status) == 0 && status.st_size == 1024 * 1024);
    for (unsigned chunk = 0; chunk < 1024; ++chunk) {
      assert(_read(large, payload, sizeof(payload)) == sizeof(payload));
      for (unsigned i = 0; i < sizeof(payload); ++i)
        assert(payload[i] == (unsigned char)(chunk * 13u + i * 17u));
    }
    assert(_read(large, payload, 1) == 0 && _close(large) == 0);
    assert(_unlink("aspex:/Resources/large.bin") == 0);
    /* Exercise newlib's syscall boundary against real FAT exhaustion. A short
     * write must report its committed byte count; only the next zero-progress
     * write reports ENOSPC. Existing resource contents survive both calls. */
    int full = _open("ASPEX:/full.bin", O_WRONLY | O_CREAT | O_TRUNC);
    assert(full > 0);
    unsigned char block[8192] = {0};
    size_t written = 0;
    ssize_t count;
    do {
      count = _write(full, block, sizeof(block));
      if (count > 0)
        written += (size_t)count;
    } while (count == (ssize_t)sizeof(block));
    assert(count > 0 && count < (ssize_t)sizeof(block));
    assert(_write(full, block, sizeof(block)) == -1 && errno == ENOSPC);
    /* Seeking alone allocates nothing. Exhaustion while filling the gap
     * must retain ENOSPC, without counting zeros as caller payload bytes. */
    assert(_lseek(full, 1, SEEK_END) == (off_t)(written + 1));
    assert(_write(full, "Z", 1) == -1 && errno == ENOSPC);
    assert(_fstat(full, &status) == 0 && (size_t)status.st_size == written);
    assert(_close(full) == 0);
    assert(_unlink("ASPEX:/full.bin") == 0);
    /* Scope cleanup must close both handle classes before the volume. */
    assert(aspex_opendir("/Resources"));
    assert(_open("ASPEX:/Resources/note.txt", O_RDONLY) > 0);
  } else {
    int fd = _open("exchange:/Resources/note.txt", O_RDONLY);
    assert(fd > 0 && _read(fd, buffer, sizeof(buffer)) == 10);
    assert(!memcmp(buffer, "abXYef\0\0Z!", 10));
    assert(_close(fd) == 0);
    assert(_unlink("ASPEX:/Resources/note.txt") == 0);
    assert(_unlink("ASPEX:/Resources") == 0);
    assert(_stat("ASPEX:/Resources/note.txt", &status) == -1 && errno == ENOENT);
  }
  return 23;
}
int main(void) {
  medium = calloc(1, medium_bytes);
  assert(medium && ax_exchange_format(&disk, 8192) == AX_OK && !live);
  for (phase = 0; phase < 2; ++phase) {
    struct ax_service_scope scope;
    ax_resource_scope_begin(&scope, 7, &backend);
    scope.paths = &ax_exchange_resources;
    struct ax_api api = {.magic = AX_API_MAGIC,
                         .major = 1,
                         .minor = 6,
                         .size = sizeof(api),
                         .context = &scope,
                         .capabilities = AX_CAP_MEMORY | AX_CAP_REALLOC | AX_CAP_APP_FILES |
                                         AX_CAP_NAMED_FILES | AX_CAP_FILE_SEEK | AX_CAP_PATH_FILES,
                         .mem_alloc = ax_app_mem_alloc,
                         .mem_realloc = ax_app_mem_realloc,
                         .mem_free = ax_app_mem_free,
                         .file_open_named = ax_app_file_open_named,
                         .file_read = ax_app_file_read,
                         .file_write = ax_app_file_write,
                         .file_close = ax_app_file_close,
                         .file_seek = ax_app_file_seek,
                         .file_size = ax_app_file_size,
                         .paths = &ax_path_services};
    struct ax_call call = {0};
    struct ax_result result;
    assert(axf_app_entry(&api, &call, &result) == AX_OK && result.value.number == 23);
    assert(!scope.files);
    assert(ax_services_end(&scope) == AX_OK);
    assert(!scope.path_volume && !scope.directories && !scope.blocks && !live);
  }
  free(medium);
  puts("PASS: ABI1.7 ASPEX/absolute paths and legacy alias, 1 MiB resource, random access, sparse "
       "writes, append, Unicode, directories, cold "
       "remount and cleanup");
  return 0;
}
