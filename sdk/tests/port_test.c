/* Tests SDK syscall/ownership adapters on the host, not target newlib stdio.
 * The target example and original-OS acceptance cover the latter separately. */
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include "stock_services.h"
#include "aspex_sdk.h"
#include "include/reent.h"
extern void* axc_malloc(size_t);
extern void* axc_calloc(size_t, size_t);
extern void* axc_realloc(void*, size_t);
extern void axc_free(void*);
extern void* axc_aligned_alloc(size_t, size_t);
extern int axc_posix_memalign(void**, size_t, size_t);
extern void* _malloc_r(struct _reent*, size_t);
extern void* _calloc_r(struct _reent*, size_t, size_t);
extern void* _realloc_r(struct _reent*, void*, size_t);
extern void* _memalign_r(struct _reent*, size_t, size_t);
extern void _free_r(struct _reent*, void*);
extern void axc__exit(int) __attribute__((noreturn));
extern int _open(const char*, int, ...);
extern int _close(int);
extern ssize_t _read(int, void*, size_t);
extern ssize_t _write(int, const void*, size_t);
extern off_t _lseek(int, off_t, int);
extern int _fstat(int, struct stat*);
extern ax_status axf_app_entry(const struct ax_api*, const struct ax_call*, struct ax_result*);
static unsigned allocations, releases, opens, closes;
static int fail_alloc, fail_close;
static char stored[64];
static size_t length, position;
static void* allocate(ax_u32 n) {
  if (fail_alloc)
    return NULL;
  void* p = malloc(n);
  if (p)
    ++allocations;
  return p;
}
static void release(void* p) {
  ++releases;
  free(p);
}
static ax_i32 open_file(const ax_u16* name, const char* mode) {
  assert(name[0] == 'U');
  ++opens;
  position = 0;
  if (*mode == 'w')
    length = 0;
  return (ax_i32)opens;
}
static ax_i32 close_file(ax_i32 fd) {
  (void)fd;
  ++closes;
  return fail_close ? -1 : 0;
}
static ax_i32 read_file(ax_i32 fd, void* p, ax_u32 n) {
  (void)fd;
  if (n > length - position)
    n = (ax_u32)(length - position);
  /* Clamped to the live stored prefix and caller's requested capacity. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(p, stored + position, n);
  position += n;
  return (ax_i32)n;
}
static ax_i32 write_file(ax_i32 fd, const void* p, ax_u32 n) {
  (void)fd;
  if (n > sizeof(stored) - position)
    n = (ax_u32)(sizeof(stored) - position);
  /* The fixture bounds the destination before copying; Annex K is absent. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(stored + position, p, n);
  position += n;
  if (position > length)
    length = position;
  return (ax_i32)n;
}
static void* surface(void) {
  return NULL;
}
static void redraw(void* p) {
  (void)p;
}
static const struct ax_resource_backend backend = {
    allocate, release, open_file, read_file, write_file, close_file, surface, redraw, 0, 0, 0};
void __libc_init_array(void) {}
void axc_exit(int status) {
  axc__exit(status);
}
static int output(int stream, const void* data, size_t n) {
  assert(stream == 1 && !memcmp(data, "ok", n));
  return (int)n;
}
int axc_main(void) {
  assert(aspex_api() && aspex_api()->context);
  unsigned char* p = axc_calloc(4, 8);
  assert(p && p[31] == 0);
  p[0] = 19;
  fail_alloc = 1;
  assert(!axc_realloc(p, 100) && p[0] == 19 && errno == ENOMEM);
  fail_alloc = 0;
  p = axc_realloc(p, 100);
  assert(p && p[0] == 19 && p[99] == 0);
  axc_free(p);
  p = axc_aligned_alloc(64, 128);
  assert(p && !((uintptr_t)p & 63));
  p[5] = 44;
  p = axc_realloc(p, 200);
  assert(p && !((uintptr_t)p & 63) && p[5] == 44);
  axc_free(p);
  /* Exercise alignment changes after realloc moves, preserves or shrinks the
   * raw allocation. Payload bytes and zero-filled growth must both survive. */
  const size_t alignments[] = {8, 16, 32, 64, 256, 4096};
  for (size_t i = 0; i < sizeof(alignments) / sizeof(alignments[0]); ++i) {
    size_t alignment = alignments[i];
    p = axc_aligned_alloc(alignment, alignment * 2);
    assert(p && !((uintptr_t)p & (alignment - 1)));
    p[0] = 0x31;
    p[15] = 0x72;
    p = axc_realloc(p, alignment * 3);
    assert(p && !((uintptr_t)p & (alignment - 1)) && p[0] == 0x31 && p[15] == 0x72);
    assert(p[alignment * 2] == 0 && p[alignment * 3 - 1] == 0);
    p = axc_realloc(p, 16);
    assert(p && !((uintptr_t)p & (alignment - 1)) && p[0] == 0x31 && p[15] == 0x72);
    axc_free(p);
  }
  p = axc_calloc(0, 32);
  assert(p && p[0] == 0);
  axc_free(p);
  assert(!axc_aligned_alloc(24, 48) && errno == EINVAL);
  void* aligned = (void*)1;
  errno = 19;
  assert(axc_posix_memalign(&aligned, 3, 32) == EINVAL && aligned == (void*)1 && errno == 19);
  assert(axc_posix_memalign(&aligned, 32, 37) == 0 && !((uintptr_t)aligned & 31) && errno == 19);
  axc_free(aligned);
  /* The explicit newlib context owns errors even when the foreground Runtime
   * rejects an allocation. None of these paths may overwrite another errno. */
  struct _reent local = {0};
  errno = 73;
  fail_alloc = 1;
  assert(!_malloc_r(&local, 12) && local._errno == ENOMEM && errno == 73);
  local._errno = 0;
  assert(!_calloc_r(&local, 2, 8) && local._errno == ENOMEM && errno == 73);
  local._errno = 0;
  assert(!_realloc_r(&local, NULL, 24) && local._errno == ENOMEM && errno == 73);
  local._errno = 0;
  assert(!_memalign_r(&local, 32, 12) && local._errno == ENOMEM && errno == 73);
  local._errno = 0;
  assert(!_calloc_r(&local, SIZE_MAX, 2) && local._errno == ENOMEM && errno == 73);
  local._errno = 0;
  assert(!_memalign_r(&local, 3, 12) && local._errno == EINVAL && errno == 73);
  fail_alloc = 0;
  local._errno = 37;
  p = _malloc_r(&local, 12);
  assert(p && local._errno == 37 && errno == 73);
  p[0] = 91;
  fail_alloc = 1;
  assert(!_realloc_r(&local, p, 30) && p[0] == 91 && local._errno == ENOMEM && errno == 73);
  fail_alloc = 0;
  _free_r(&local, p);
  assert(errno == 73);
  assert(!axc_calloc((size_t)-1, 2) && errno == ENOMEM);
  assert(_open("x", O_RDWR) == -1 && errno == ENOTSUP);
  assert(_open("x", O_WRONLY | O_APPEND) == -1 && errno == ENOTSUP);
  assert(_open("../x", O_RDONLY) == -1 && errno == EINVAL);
  int fd = _open("note", O_WRONLY | O_CREAT | O_TRUNC);
  assert(fd >= 4);
  assert(_write(fd, "value", 5) == 5);
  assert(_close(fd) == 0);
  assert(_close(fd) == -1 && errno == EBADF);
  unsigned before_open = opens;
  assert(_open("note", O_WRONLY | O_CREAT | O_TRUNC | O_EXCL) == -1 && errno == ENOTSUP);
  assert(_open("note", O_WRONLY | O_TRUNC) == -1 && errno == ENOTSUP);
  assert(opens == before_open && length == 5 && !memcmp(stored, "value", 5));
  fd = _open("note", O_RDONLY);
  assert(fd >= 4);
  char data[8] = {0};
  assert(_read(fd, data, sizeof(data)) == 5 && !strcmp(data, "value"));
  assert(_read(fd, data, 1) == 0);
  assert(_lseek(fd, 0, SEEK_SET) == -1 && errno == ESPIPE);
  struct stat st;
  assert(_fstat(fd, &st) == 0 && S_ISREG(st.st_mode));
  assert(_fstat(99999, &st) == -1 && errno == EBADF);
  assert(_write(1, "ok", 2) == -1 && errno == ENOSYS);
  aspex_set_output(output);
  assert(_write(1, "ok", 2) == 2);
  /* Leave this valid descriptor to CRT finalization. */
  axc_exit(21);
  return 0;
}
int main(void) {
  struct ax_service_scope scope;
  struct ax_result result;
  struct ax_call call = {0};
  struct ax_api api = {.magic = AX_API_MAGIC, .major = 1, .minor = 4, .size = sizeof(api)};
  api.capabilities = AX_CAP_MEMORY | AX_CAP_REALLOC | AX_CAP_APP_FILES | AX_CAP_NAMED_FILES;
  ax_resource_scope_begin(&scope, 6, &backend);
  api.context = &scope;
  api.mem_alloc = ax_app_mem_alloc;
  api.mem_realloc = ax_app_mem_realloc;
  api.mem_free = ax_app_mem_free;
  api.file_open_named = ax_app_file_open_named;
  api.file_read = ax_app_file_read;
  api.file_write = ax_app_file_write;
  api.file_close = ax_app_file_close;
  assert(axf_app_entry(&api, &call, &result) == 0 && result.kind == AX_RESULT_U32 &&
         result.value.number == 21);
  assert(!scope.files);
  assert(ax_services_end(&scope) == 0);
  assert(allocations == releases && opens == closes);
  assert(!aspex_api());
  puts("PASS: C allocation/syscall adapters, named-file ownership, errno, exit and finalization");
  return 0;
}
