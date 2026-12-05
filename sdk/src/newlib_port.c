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

static const struct ax_api *current_api;
static aspex_output output_sink;
static jmp_buf exit_target;
static int exit_status;
static int running;
struct descriptor
{
    struct descriptor *next;
    int fd;
};
static struct descriptor *descriptors;
static struct descriptor *descriptor(int fd)
{
    for (struct descriptor *d = descriptors; d; d = d->next)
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
_Unwind_Reason_Code __aeabi_unwind_cpp_pr0(_Unwind_State state, _Unwind_Control_Block *exception,
                                           struct _Unwind_Context *context)
{
    (void)state;
    (void)exception;
    (void)context;
    return _URC_FAILURE;
}
#endif

const struct ax_api *aspex_api(void)
{
    return current_api;
}
void aspex_set_output(aspex_output sink)
{
    output_sink = sink;
}
struct c_allocation
{
    void *raw;
    size_t size, alignment;
};
static void *allocation_aligned(size_t alignment, size_t n)
{
    const size_t fundamental = _Alignof(max_align_t);
    if (!alignment || (alignment & (alignment - 1)) || alignment > UINT32_MAX)
    {
        errno = EINVAL;
        return NULL;
    }
    if (alignment < fundamental)
        alignment = fundamental;
    size_t overhead = sizeof(struct c_allocation) + alignment - 1;
    if (!current_api || overhead > UINT32_MAX || n > UINT32_MAX - overhead)
    {
        errno = ENOMEM;
        return NULL;
    }
    if (!n)
        n = 1;
    void *raw = current_api->mem_alloc(current_api->context, (ax_u32)(n + overhead));
    if (!raw)
    {
        errno = ENOMEM;
        return NULL;
    }
    uintptr_t address = ((uintptr_t)raw + sizeof(struct c_allocation) + alignment - 1) &
                        ~(uintptr_t)(alignment - 1);
    struct c_allocation *header = (struct c_allocation *)address - 1;
    header->raw = raw;
    header->size = n;
    header->alignment = alignment;
    return (void *)address;
}
void *malloc(size_t n)
{
    return allocation_aligned(_Alignof(max_align_t), n);
}
void free(void *p)
{
    if (p && current_api)
    {
        struct c_allocation *header = (struct c_allocation *)p - 1;
        current_api->mem_free(current_api->context, header->raw);
    }
}
void *calloc(size_t n, size_t size)
{
    if (size && n > SIZE_MAX / size)
    {
        errno = ENOMEM;
        return NULL;
    }
    return malloc(n * size); /* ABI allocations, including user bytes, are zeroed. */
}
void *realloc(void *p, size_t n)
{
    if (!p)
        return malloc(n);
    if (!n)
    {
        free(p);
        return NULL;
    }
    struct c_allocation *old = (struct c_allocation *)p - 1;
    size_t alignment = old->alignment, bytes = old->size;
    size_t overhead = sizeof(*old) + alignment - 1, old_offset = (uintptr_t)p - (uintptr_t)old->raw;
    if (!current_api || overhead > UINT32_MAX || n > UINT32_MAX - overhead)
    {
        errno = ENOMEM;
        return NULL;
    }
    void *raw = current_api->mem_realloc(current_api->context, old->raw, (ax_u32)(n + overhead));
    if (!raw)
    {
        errno = ENOMEM;
        return NULL;
    }
    uintptr_t address =
        ((uintptr_t)raw + sizeof(*old) + alignment - 1) & ~(uintptr_t)(alignment - 1);
    size_t copied = bytes < n ? bytes : n;
    memmove((void *)address, (unsigned char *)raw + old_offset, copied);
    if (n > copied)
        memset((unsigned char *)address + copied, 0, n - copied);
    struct c_allocation *header = (struct c_allocation *)address - 1;
    header->raw = raw;
    header->size = n;
    header->alignment = alignment;
    return (void *)address;
}
void *aligned_alloc(size_t alignment, size_t n)
{
    if (!alignment || n % alignment)
    {
        errno = EINVAL;
        return NULL;
    }
    return allocation_aligned(alignment, n);
}
void *memalign(size_t alignment, size_t n)
{
    return allocation_aligned(alignment, n);
}
int posix_memalign(void **out, size_t alignment, size_t n)
{
    if (!alignment || (alignment & (alignment - 1)) || alignment % sizeof(void *))
        return EINVAL;
    int saved = errno;
    void *p = allocation_aligned(alignment, n);
    int error = p ? 0 : errno;
    errno = saved;
    if (p)
        *out = p;
    return error;
}
void *_malloc_r(struct _reent *r, size_t n)
{
    void *p = malloc(n);
    if (!p)
        r->_errno = errno;
    return p;
}
void *_calloc_r(struct _reent *r, size_t n, size_t size)
{
    void *p = calloc(n, size);
    if (!p)
        r->_errno = errno;
    return p;
}
void *_realloc_r(struct _reent *r, void *p, size_t n)
{
    void *q = realloc(p, n);
    if (!q && n)
        r->_errno = errno;
    return q;
}
void *_memalign_r(struct _reent *r, size_t alignment, size_t n)
{
    void *p = memalign(alignment, n);
    if (!p)
        r->_errno = errno;
    return p;
}
void _free_r(struct _reent *r, void *p)
{
    (void)r;
    free(p);
}

int _open(const char *name, int flags, ...)
{
    ax_u32 mode;
    ax_i32 token;
    if (!current_api)
    {
        errno = EBADF;
        return -1;
    }
    /* Only these two flag sets match the verified stock r/w operations.
     * In particular, silently accepting O_EXCL would truncate an existing
     * file opened by C11 fopen("wx"), instead of preserving its contents. */
    if (flags == O_RDONLY)
        mode = AX_FILE_READ;
    else if (flags == (O_WRONLY | O_CREAT | O_TRUNC))
        mode = AX_FILE_WRITE;
    else
    {
        errno = ENOTSUP;
        return -1;
    }
    struct descriptor *d = malloc(sizeof(*d));
    if (!d)
        return -1;
    token = current_api->file_open_named(current_api->context, name, mode);
    if (token < 0)
    {
        free(d);
        errno = token == AX_E_ARGUMENT ? EINVAL : token == AX_E_RESOURCE ? ENOMEM : EIO;
        return -1;
    }
    if (token > INT_MAX - 3)
    {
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
int _close(int fd)
{
    ax_status status;
    if (!current_api || !descriptor(fd))
    {
        errno = EBADF;
        return -1;
    }
    struct descriptor **link = &descriptors;
    while ((*link)->fd != fd)
        link = &(*link)->next;
    struct descriptor *d = *link;
    *link = d->next;
    status = current_api->file_close(current_api->context, fd - 3);
    free(d);
    if (status)
    {
        errno = status == AX_E_HANDLE ? EBADF : EIO;
        return -1;
    }
    return 0;
}
ssize_t _read(int fd, void *data, size_t count)
{
    ax_i32 n;
    if (!current_api || !descriptor(fd))
    {
        errno = EBADF;
        return -1;
    }
    if (count > INT_MAX)
    {
        errno = EINVAL;
        return -1;
    }
    n = current_api->file_read(current_api->context, fd - 3, data, (ax_u32)count);
    if (n < 0)
    {
        errno = n == AX_E_HANDLE ? EBADF : EIO;
        return -1;
    }
    return n;
}
ssize_t _write(int fd, const void *data, size_t count)
{
    ax_i32 n;
    if (count > INT_MAX)
    {
        errno = EINVAL;
        return -1;
    }
    if (fd == 1 || fd == 2)
    {
        if (!output_sink)
        {
            errno = ENOSYS;
            return -1;
        }
        int accepted = output_sink(fd, data, count);
        if (accepted < 0 || (size_t)accepted > count)
        {
            errno = EIO;
            return -1;
        }
        return accepted;
    }
    if (!current_api || !descriptor(fd))
    {
        errno = EBADF;
        return -1;
    }
    if (count > INT_MAX)
    {
        errno = EINVAL;
        return -1;
    }
    n = current_api->file_write(current_api->context, fd - 3, data, (ax_u32)count);
    if (n < 0)
    {
        errno = n == AX_E_HANDLE ? EBADF : EIO;
        return -1;
    }
    return n;
}
off_t _lseek(int fd, off_t offset, int whence)
{
    (void)offset;
    (void)whence;
    errno = descriptor(fd) ? ESPIPE : EBADF;
    return -1;
}
int _fstat(int fd, struct stat *st)
{
    if (!st || (fd != 0 && fd != 1 && fd != 2 && !descriptor(fd)))
    {
        errno = EBADF;
        return -1;
    }
    memset(st, 0, sizeof(*st));
    st->st_mode = fd < 3 ? S_IFCHR : S_IFREG;
    return 0;
}
int _isatty(int fd)
{
    if (fd == 1 || fd == 2)
        return output_sink != NULL;
    errno = descriptor(fd) ? ENOTTY : EBADF;
    return 0;
}
int _getpid(void)
{
    return 1;
}
int _kill(int pid, int sig)
{
    (void)pid;
    (void)sig;
    errno = ENOSYS;
    return -1;
}
void *_sbrk(ptrdiff_t increment)
{
    (void)increment;
    errno = ENOMEM;
    return (void *)-1;
}
int _gettimeofday(struct timeval *tv, void *tz)
{
    (void)tv;
    (void)tz;
    errno = ENOSYS;
    return -1;
}
int _unlink(const char *name)
{
    (void)name;
    errno = ENOTSUP;
    return -1;
}
int _link(const char *old, const char *name)
{
    (void)old;
    (void)name;
    errno = ENOTSUP;
    return -1;
}
int _stat(const char *name, struct stat *st)
{
    (void)name;
    (void)st;
    errno = ENOTSUP;
    return -1;
}
void _exit(int status)
{
    exit_status = status;
    if (running)
        longjmp(exit_target, 1);
    /* No OS process exists to terminate. Only a caller that bypasses the
     * CRT and calls _exit outside its entry can reach this invalid state. */
    for (;;)
    {
    }
}
ax_status axf_app_entry(const struct ax_api *api, const struct ax_call *call, struct ax_result *out)
{
    (void)call;
    const ax_u32 caps = AX_CAP_MEMORY | AX_CAP_APP_FILES | AX_CAP_NAMED_FILES | AX_CAP_REALLOC;
    if (!api || !out || api->magic != AX_API_MAGIC || api->major != 1 || api->minor < 4 ||
        api->size < sizeof(*api) || !api->context || (api->capabilities & caps) != caps ||
        !api->mem_alloc || !api->mem_realloc || !api->mem_free || !api->file_open_named ||
        !api->file_read || !api->file_write || !api->file_close)
        return AX_E_ABI;
    current_api = api;
    running = 1;
    if (!setjmp(exit_target))
    {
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
