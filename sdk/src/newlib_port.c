/* A synchronous newlib port. Allocation and filesystem ownership remain in
 * the Runtime's invocation scope; no host syscalls or static RAM arena exist. */
#include "aspex_sdk.h"
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <reent.h>
#include <setjmp.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <sys/types.h>
#ifdef __arm__
#include <unwind.h>
#endif

static const struct ax_api* current_api;
static aspex_output output_sink;
static jmp_buf exit_target;
static int exit_status;
static int running;
struct descriptor {
  struct descriptor* next;
  int fd;
};
static struct descriptor* descriptors;
static struct descriptor* descriptor(int fd) {
  for (struct descriptor* d = descriptors; d; d = d->next)
    if (d->fd == fd)
      return d;
  return NULL;
}
extern int main(void);
extern void __libc_init_array(void);
void _init(void) {}
void _fini(void) {}
/* newlib register_fini tests this non-null CRT marker before registering
 * __libc_fini_array with atexit. It does not call the marker itself. */
void __libc_fini(void) {}
/* newlib setjmp carries an EHABI personality reference in its discarded
 * unwind table. This C-only port has no exception stack-unwinding service;
 * an explicit accidental personality invocation reports EHABI failure. */
#ifdef __arm__
_Unwind_Reason_Code __aeabi_unwind_cpp_pr0(_Unwind_State state, _Unwind_Control_Block* exception,
                                           struct _Unwind_Context* context) {
  (void)state;
  (void)exception;
  (void)context;
  return _URC_FAILURE;
}
#endif

const struct ax_api* aspex_api(void) {
  return current_api;
}
void aspex_set_output(aspex_output sink) {
  output_sink = sink;
}
struct c_allocation {
  void* raw;
  size_t size, alignment;
};
static unsigned char* aligned_payload(void* raw, size_t alignment) {
  unsigned char* first = (unsigned char*)raw + sizeof(struct c_allocation);
  return first + ((0u - (uintptr_t)first) & (alignment - 1));
}
static void* allocation_aligned(size_t alignment, size_t n, int* error) {
  const size_t fundamental = _Alignof(max_align_t);
  if (!alignment || (alignment & (alignment - 1)) || alignment > UINT32_MAX) {
    *error = EINVAL;
    return NULL;
  }
  if (alignment < fundamental)
    alignment = fundamental;
  size_t overhead = sizeof(struct c_allocation) + alignment - 1;
  if (!current_api || overhead > UINT32_MAX || n > UINT32_MAX - overhead) {
    *error = ENOMEM;
    return NULL;
  }
  if (!n)
    n = 1;
  void* raw = current_api->mem_alloc(current_api->context, (ax_u32)(n + overhead));
  if (!raw) {
    *error = ENOMEM;
    return NULL;
  }
  unsigned char* payload = aligned_payload(raw, alignment);
  struct c_allocation* header = (struct c_allocation*)payload - 1;
  header->raw = raw;
  header->size = n;
  header->alignment = alignment;
  return payload;
}
void* malloc(size_t n) {
  return allocation_aligned(_Alignof(max_align_t), n, &errno);
}
void free(void* p) {
  if (p && current_api) {
    struct c_allocation* header = (struct c_allocation*)p - 1;
    current_api->mem_free(current_api->context, header->raw);
  }
}
static void* allocation_zeroed(size_t n, size_t size, int* error) {
  if (size && n > SIZE_MAX / size) {
    *error = ENOMEM;
    return NULL;
  }
  /* ABI allocations, including user bytes, are zeroed. The common allocator
   * also implements this port's deliberate non-null calloc(0, size) behavior. */
  return allocation_aligned(_Alignof(max_align_t), n * size, error);
}
void* calloc(size_t n, size_t size) {
  return allocation_zeroed(n, size, &errno);
}
static void* allocation_resized(void* p, size_t n, int* error) {
  if (!p)
    return allocation_aligned(_Alignof(max_align_t), n, error);
  if (!n) {
    free(p);
    return NULL;
  }
  struct c_allocation* old = (struct c_allocation*)p - 1;
  size_t alignment = old->alignment, bytes = old->size;
  size_t overhead = sizeof(*old) + alignment - 1, old_offset = (uintptr_t)p - (uintptr_t)old->raw;
  if (!current_api || overhead > UINT32_MAX || n > UINT32_MAX - overhead) {
    *error = ENOMEM;
    return NULL;
  }
  void* raw = current_api->mem_realloc(current_api->context, old->raw, (ax_u32)(n + overhead));
  if (!raw) {
    *error = ENOMEM;
    return NULL;
  }
  unsigned char* payload = aligned_payload(raw, alignment);
  size_t copied = bytes < n ? bytes : n;
  /* Both ranges fit n + overhead; they may overlap after alignment changes.
   * newlib does not provide the optional C11 Annex K memmove_s/memset_s. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memmove(payload, (unsigned char*)raw + old_offset, copied);
  if (n > copied)
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    memset(payload + copied, 0, n - copied);
  struct c_allocation* header = (struct c_allocation*)payload - 1;
  header->raw = raw;
  header->size = n;
  header->alignment = alignment;
  return payload;
}
void* realloc(void* p, size_t n) {
  return allocation_resized(p, n, &errno);
}
void* aligned_alloc(size_t alignment, size_t n) {
  if (!alignment || n % alignment) {
    errno = EINVAL;
    return NULL;
  }
  return allocation_aligned(alignment, n, &errno);
}
void* memalign(size_t alignment, size_t n) {
  return allocation_aligned(alignment, n, &errno);
}
int posix_memalign(void** out, size_t alignment, size_t n) {
  if (!alignment || (alignment & (alignment - 1)) || alignment % sizeof(void*))
    return EINVAL;
  int error = 0;
  void* p = allocation_aligned(alignment, n, &error);
  if (p)
    *out = p;
  return error;
}
/* An explicit reentrancy object owns its failure state. Routing through the
 * plain malloc family would first overwrite the global errno. Runtime scope
 * access remains foreground-only; this does not enable worker allocation. */
void* _malloc_r(struct _reent* r, size_t n) {
  return allocation_aligned(_Alignof(max_align_t), n, &r->_errno);
}
void* _calloc_r(struct _reent* r, size_t n, size_t size) {
  return allocation_zeroed(n, size, &r->_errno);
}
void* _realloc_r(struct _reent* r, void* p, size_t n) {
  return allocation_resized(p, n, &r->_errno);
}
void* _memalign_r(struct _reent* r, size_t alignment, size_t n) {
  return allocation_aligned(alignment, n, &r->_errno);
}
void _free_r(struct _reent* r, void* p) {
  (void)r;
  free(p);
}

static int random_files(void) {
  return current_api && current_api->minor >= 6 && current_api->size >= AX_API_V1_6_FILES_BYTES &&
         (current_api->capabilities & AX_CAP_FILE_SEEK) && current_api->file_seek &&
         current_api->file_size;
}
static int file_errno(ax_i32 status) {
  switch (status) {
  case AX_E_ARGUMENT:
    return EINVAL;
  case AX_E_RESOURCE:
    return ENOMEM;
  case AX_E_HANDLE:
    return EBADF;
  case AX_E_UNAVAILABLE:
    return ENOTSUP;
  case AX_E_BUSY:
    return EBUSY;
  case AX_E_RANGE:
    return EOVERFLOW;
  case AX_E_NOT_FOUND:
    return ENOENT;
  case AX_E_EXISTS:
    return EEXIST;
  case AX_E_NOT_DIR:
    return ENOTDIR;
  case AX_E_READ_ONLY:
    return EROFS;
  case AX_E_NO_SPACE:
    return ENOSPC;
  default:
    return EIO;
  }
}
static const struct ax_path_api* paths(void) {
  if (!current_api || current_api->minor < 6 || current_api->size < AX_API_V1_6_PATH_BYTES ||
      !(current_api->capabilities & AX_CAP_PATH_FILES) || !current_api->paths ||
      current_api->paths->size < sizeof(struct ax_path_api))
    return NULL;
  return current_api->paths;
}
static const char* volume_path(const char* name) {
  if (!name)
    return NULL;
  if (*name == '/')
    return name;
  if (!strncmp(name, "ASPEX:", 6) || !strncmp(name, "aspex:", 6))
    return name[6] ? name + 6 : "/";
  /* Compatibility alias for applications built before Aspex 3.0. */
  return !strncmp(name, "exchange:", 9) ? name + 9 : NULL;
}
static ax_i32 path_open(const char* path, int flags) {
  const struct ax_path_api* p = paths();
  if (!p)
    return AX_E_UNAVAILABLE;
  if (flags & ~(O_ACCMODE | O_CREAT | O_EXCL | O_TRUNC | O_APPEND))
    return AX_E_UNAVAILABLE;
  int access = flags & O_ACCMODE;
  ax_u32 mode = access == O_RDONLY   ? AX_PATH_READ
                : access == O_WRONLY ? AX_PATH_WRITE
                : access == O_RDWR   ? AX_PATH_READ | AX_PATH_WRITE
                                     : 0;
  if (!mode || ((flags & O_EXCL) && !(flags & O_CREAT)) ||
      ((flags & (O_TRUNC | O_APPEND)) && !(mode & AX_PATH_WRITE)))
    return AX_E_ARGUMENT;
  if (flags & O_CREAT)
    mode |= AX_PATH_CREATE;
  if (flags & O_EXCL)
    mode |= AX_PATH_EXCLUSIVE;
  if (flags & O_TRUNC)
    mode |= AX_PATH_TRUNCATE;
  if (flags & O_APPEND)
    mode |= AX_PATH_APPEND;
  return p->open(current_api->context, path, mode);
}
int _open(const char* name, int flags, ...) {
  ax_u32 mode;
  ax_i32 token;
  if (!current_api || !name) {
    errno = current_api ? EINVAL : EBADF;
    return -1;
  }
#ifdef O_BINARY
  /* Every Aspex file namespace transfers bytes without text translation.
   * ARM newlib's fopen adds O_BINARY for b modes before this syscall. */
  flags &= ~O_BINARY;
#endif
  const char* external = volume_path(name);
  /* ABI 1.4/1.5 retain their sequential r/w contract. Never silently accept
   * O_EXCL: the original private-file open has no exclusive-create flag. */
  if (external)
    mode = 0; /* Absolute FAT paths support the full path flag contract. */
  else if (flags == O_RDONLY)
    mode = AX_FILE_READ;
  else if (flags == (O_WRONLY | O_CREAT | O_TRUNC))
    mode = AX_FILE_WRITE;
  else if (random_files() && flags == O_RDWR)
    mode = AX_FILE_UPDATE;
  else if (random_files() && flags == (O_RDWR | O_CREAT | O_TRUNC))
    mode = AX_FILE_REPLACE;
  else if (random_files() && flags == (O_WRONLY | O_CREAT | O_APPEND))
    mode = AX_FILE_APPEND;
  else if (random_files() && flags == (O_RDWR | O_CREAT | O_APPEND))
    mode = AX_FILE_APPEND_READ;
  else {
    errno = ENOTSUP;
    return -1;
  }
  struct descriptor* d = malloc(sizeof(*d));
  if (!d)
    return -1;
  if (external)
    token = path_open(external, flags);
  else if (!strncmp(name, "workspace:", 10)) {
    if (current_api->minor < 5 || current_api->size < AX_API_V1_5_BYTES ||
        !(current_api->capabilities & AX_CAP_WORKSPACE_FILES) || !current_api->file_open_workspace)
      token = AX_E_UNAVAILABLE;
    else
      token = current_api->file_open_workspace(current_api->context, name + 10, mode);
  } else
    token = current_api->file_open_named(current_api->context, name, mode);
  if (token < 0) {
    free(d);
    errno = file_errno(token);
    return -1;
  }
  if (token > INT_MAX - 3) {
    current_api->file_close(current_api->context, token);
    free(d);
    errno = EMFILE;
    return -1;
  }
  d->fd = token + 3;
  d->next = descriptors;
  descriptors = d;
  return d->fd; /* 0, 1, 2 remain standard stream descriptors. */
}
int _close(int fd) {
  ax_status status;
  if (!current_api || !descriptor(fd)) {
    errno = EBADF;
    return -1;
  }
  struct descriptor** link = &descriptors;
  while ((*link)->fd != fd)
    link = &(*link)->next;
  struct descriptor* d = *link;
  *link = d->next;
  status = current_api->file_close(current_api->context, fd - 3);
  free(d);
  if (status) {
    errno = file_errno(status);
    return -1;
  }
  return 0;
}
ssize_t _read(int fd, void* data, size_t count) {
  ax_i32 n;
  if (!current_api || !descriptor(fd)) {
    errno = EBADF;
    return -1;
  }
  if (count > INT_MAX) {
    errno = EINVAL;
    return -1;
  }
  n = current_api->file_read(current_api->context, fd - 3, data, (ax_u32)count);
  if (n < 0) {
    errno = file_errno(n);
    return -1;
  }
  return n;
}
ssize_t _write(int fd, const void* data, size_t count) {
  ax_i32 n;
  if (count > INT_MAX) {
    errno = EINVAL;
    return -1;
  }
  if (fd == 1 || fd == 2) {
    if (!output_sink) {
      errno = ENOSYS;
      return -1;
    }
    int accepted = output_sink(fd, data, count);
    if (accepted < 0 || (size_t)accepted > count) {
      errno = EIO;
      return -1;
    }
    return accepted;
  }
  if (!current_api || !descriptor(fd)) {
    errno = EBADF;
    return -1;
  }
  if (count > INT_MAX) {
    errno = EINVAL;
    return -1;
  }
  n = current_api->file_write(current_api->context, fd - 3, data, (ax_u32)count);
  if (n < 0) {
    errno = file_errno(n);
    return -1;
  }
  return n;
}
off_t _lseek(int fd, off_t offset, int whence) {
  if (!descriptor(fd)) {
    errno = EBADF;
    return -1;
  }
  if (!random_files()) {
    errno = ESPIPE;
    return -1;
  }
  if (offset < INT_MIN || offset > INT_MAX ||
      (whence != SEEK_SET && whence != SEEK_CUR && whence != SEEK_END)) {
    errno = EINVAL;
    return -1;
  }
  ax_u32 origin = whence == SEEK_SET ? AX_SEEK_SET : whence == SEEK_CUR ? AX_SEEK_CUR : AX_SEEK_END;
  ax_i32 position = current_api->file_seek(current_api->context, fd - 3, (ax_i32)offset, origin);
  if (position < 0) {
    errno = file_errno(position);
    return -1;
  }
  return (off_t)position;
}
int _fstat(int fd, struct stat* st) {
  if (!st || (fd != 0 && fd != 1 && fd != 2 && !descriptor(fd))) {
    errno = EBADF;
    return -1;
  }
  *st = (struct stat){0};
  st->st_mode = fd < 3 ? S_IFCHR : S_IFREG;
  if (fd >= 3 && random_files()) {
    ax_i32 size = current_api->file_size(current_api->context, fd - 3);
    if (size < 0) {
      errno = file_errno(size);
      return -1;
    }
    st->st_size = size;
  }
  return 0;
}
int _isatty(int fd) {
  if (fd == 1 || fd == 2)
    return output_sink != NULL;
  errno = descriptor(fd) ? ENOTTY : EBADF;
  return 0;
}
int _getpid(void) {
  return 1;
}
int _kill(int pid, int sig) {
  (void)pid;
  (void)sig;
  errno = ENOSYS;
  return -1;
}
void* _sbrk(ptrdiff_t increment) {
  (void)increment;
  errno = ENOMEM;
  /* newlib's syscall contract requires this sentinel on allocation failure. */
  // NOLINTNEXTLINE(performance-no-int-to-ptr)
  return (void*)-1;
}
int _gettimeofday(struct timeval* tv, void* tz) {
  (void)tv;
  (void)tz;
  errno = ENOSYS;
  return -1;
}
int _unlink(const char* name) {
  const struct ax_path_api* p = paths();
  const char* path = volume_path(name);
  ax_status status = p && path ? p->unlink(current_api->context, path) : AX_E_UNAVAILABLE;
  if (status)
    errno = file_errno(status);
  return status ? -1 : 0;
}
int _link(const char* old, const char* name) {
  (void)old;
  (void)name;
  errno = ENOTSUP;
  return -1;
}
int _stat(const char* name, struct stat* st) {
  if (!name || !st) {
    errno = EINVAL;
    return -1;
  }
  const char* path = volume_path(name);
  if (path) {
    const struct ax_path_api* p = paths();
    struct ax_path_info info;
    ax_status status = p ? p->stat(current_api->context, path, &info) : AX_E_UNAVAILABLE;
    if (status) {
      errno = file_errno(status);
      return -1;
    }
    *st = (struct stat){0};
    st->st_mode = info.attributes & AX_PATH_DIRECTORY ? S_IFDIR | 0555 : S_IFREG | 0444;
    if (!(info.attributes & AX_PATH_READ_ONLY))
      st->st_mode |= 0222;
    st->st_size = info.bytes;
    return 0;
  }
  int fd = _open(name, O_RDONLY);
  if (fd < 0)
    return -1;
  int status = _fstat(fd, st);
  int saved = errno;
  if (_close(fd) && !status)
    return -1;
  if (status)
    errno = saved;
  return status;
}
int mkdir(const char* name, mode_t mode) {
  (void)mode; /* FAT has no POSIX permission bits. */
  const struct ax_path_api* p = paths();
  const char* path = volume_path(name);
  ax_status status = p && path ? p->mkdir(current_api->context, path) : AX_E_UNAVAILABLE;
  if (status)
    errno = file_errno(status);
  return status ? -1 : 0;
}
int rename(const char* old_name, const char* new_name) {
  const char* old_path = volume_path(old_name);
  const char* new_path = volume_path(new_name);
  if (!old_path || !new_path) {
    errno = old_path || new_path ? EXDEV : ENOTSUP;
    return -1;
  }
  const struct ax_path_api* p = paths();
  ax_status status = p ? p->rename(current_api->context, old_path, new_path) : AX_E_UNAVAILABLE;
  if (status)
    errno = file_errno(status);
  return status ? -1 : 0;
}
struct aspex_directory {
  ax_i32 token;
};
struct aspex_directory* aspex_opendir(const char* name) {
  const struct ax_path_api* p = paths();
  const char* path = volume_path(name);
  if (!p || !path) {
    errno = ENOTSUP;
    return NULL;
  }
  struct aspex_directory* directory = malloc(sizeof(*directory));
  if (!directory)
    return NULL;
  directory->token = p->dir_open(current_api->context, path);
  if (directory->token < 0) {
    errno = file_errno(directory->token);
    free(directory);
    return NULL;
  }
  return directory;
}
int aspex_readdir(struct aspex_directory* directory, struct ax_directory_entry* entry) {
  const struct ax_path_api* p = paths();
  if (!p || !directory || !entry) {
    errno = EINVAL;
    return -1;
  }
  ax_i32 status = p->dir_read(current_api->context, directory->token, entry);
  if (status < 0)
    errno = file_errno(status);
  return status < 0 ? -1 : status;
}
int aspex_closedir(struct aspex_directory* directory) {
  const struct ax_path_api* p = paths();
  if (!p || !directory) {
    errno = EINVAL;
    return -1;
  }
  ax_status status = p->dir_close(current_api->context, directory->token);
  free(directory);
  if (status)
    errno = file_errno(status);
  return status ? -1 : 0;
}
void _exit(int status) {
  exit_status = status;
  if (running)
    longjmp(exit_target, 1);
  /* No OS process exists to terminate. Only a caller that bypasses the
   * CRT and calls _exit outside its entry can reach this invalid state. */
  for (;;) {
  }
}
ax_status axf_app_entry(const struct ax_api* api, const struct ax_call* call,
                        struct ax_result* out) {
  (void)call;
  const ax_u32 caps = AX_CAP_MEMORY | AX_CAP_APP_FILES | AX_CAP_NAMED_FILES | AX_CAP_REALLOC;
  if (!api || !out || api->magic != AX_API_MAGIC || api->major != 1 || api->minor < 4 ||
      api->size < AX_API_V1_4_BYTES || !api->context || (api->capabilities & caps) != caps ||
      !api->mem_alloc || !api->mem_realloc || !api->mem_free || !api->file_open_named ||
      !api->file_read || !api->file_write || !api->file_close)
    return AX_E_ABI;
  current_api = api;
  running = 1;
  if (!setjmp(exit_target)) {
    __libc_init_array();
    exit(main());
  }
  int failed = fflush(NULL) == EOF;
  while (descriptors)
    if (_close(descriptors->fd))
      failed = 1;
  /* Runtime scope cleanup frees remaining C library allocations, including
   * newlib's FILE/reentrancy buffers, after every descriptor is closed. */
  running = 0;
  output_sink = NULL;
  current_api = NULL;
  out->kind = AX_RESULT_U32;
  out->value.number = (ax_u32)exit_status;
  return failed ? AX_E_IO : AX_OK;
}
