#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "stock_services.h"

/* Host ownership tests. Original firmware execution is covered separately. */
static unsigned allocations, releases, opens, closes, redraws, syncs;
static unsigned order, last_close_order, last_sync_order;
static size_t live_bytes, budget = 1024 * 1024;
static int fail_close, fail_alloc, fail_open, bad_count, fail_sync;
static ax_u16 opened_name[512];
static unsigned char data[32];
static unsigned pos, length;
union allocation_header
{
    size_t bytes;
    long double alignment;
};
static void *allocate(ax_u32 bytes)
{
    if (fail_alloc || bytes > budget - live_bytes)
        return NULL;
    union allocation_header *p = malloc(sizeof(*p) + bytes);
    assert(p);
    p->bytes = bytes;
    live_bytes += bytes;
    ++allocations;
    return p + 1;
}
static void release(void *pointer)
{
    union allocation_header *p = (union allocation_header *)pointer - 1;
    assert(live_bytes >= p->bytes);
    live_bytes -= p->bytes;
    ++releases;
    free(p);
}
static ax_i32 open_file(const ax_u16 *name, const char *mode)
{
    if (fail_open)
        return -1;
    unsigned i = 0;
    do
    {
        assert(i < 512);
        opened_name[i] = name[i];
    } while (name[i++]);
    ++opens;
    pos = 0;
    if (mode[0] == 'w')
        length = 0;
    return (ax_i32)opens;
}
static ax_i32 read_file(ax_i32 h, void *out, ax_u32 count)
{
    (void)h;
    if (bad_count)
        return (ax_i32)(count + 1);
    if (count > length - pos)
        count = length - pos;
    memcpy(out, data + pos, count);
    pos += count;
    return (ax_i32)count;
}
static ax_i32 write_file(ax_i32 h, const void *in, ax_u32 count)
{
    (void)h;
    if (count > sizeof(data) - pos)
        count = sizeof(data) - pos;
    memcpy(data + pos, in, count);
    pos += count;
    if (pos > length)
        length = pos;
    return (ax_i32)count;
}
static ax_i32 close_file(ax_i32 h)
{
    (void)h;
    ++closes;
    last_close_order = ++order;
    return fail_close ? -1 : 0;
}
static ax_i32 sync_storage(void)
{
    assert(last_close_order > last_sync_order);
    last_sync_order = ++order;
    ++syncs;
    return fail_sync ? -1 : 0;
}
static void *surface(void)
{
    return data;
}
static void redraw(void *p)
{
    assert(p == data);
    ++redraws;
}
static const struct ax_resource_backend backend = {
    allocate, release, open_file, read_file, write_file, close_file, surface, redraw, sync_storage};

static void check_storage_failures(void)
{
    struct ax_service_scope s;
    ax_resource_scope_begin(&s, 7, &backend);
    unsigned before = syncs;
    fail_sync = 1;
    ax_i32 read_only = ax_app_file_open(&s, 0, AX_FILE_READ);
    assert(read_only > 0 && ax_app_file_close(&s, read_only) == AX_OK);
    assert(syncs == before);
    /* An empty writable open still truncates its file. */
    ax_i32 writable = ax_app_file_open(&s, 0, AX_FILE_WRITE);
    assert(writable > 0 && ax_app_file_close(&s, writable) == AX_E_IO);
    assert(syncs == before + 1 && !s.files);
    assert(ax_app_file_close(&s, writable) == AX_E_HANDLE);
    assert(ax_app_file_open(&s, 1, AX_FILE_WRITE) > 0);
    assert(ax_app_file_open(&s, 2, AX_FILE_READ) > 0);
    assert(ax_app_mem_alloc(&s, 32));
    assert(ax_services_end(&s) == AX_E_IO);
    assert(syncs == before + 2 && !s.files && !s.blocks && !s.bytes);
    assert(ax_services_end(&s) == AX_OK && syncs == before + 2);
    assert(allocations == releases && opens == closes && !live_bytes);
    fail_sync = 0;

    /* Private host backends may omit durability support without extending
     * the public app ABI. A null callback must never be invoked. */
    struct ax_resource_backend without_sync = backend;
    without_sync.sync = 0;
    ax_resource_scope_begin(&s, 7, &without_sync);
    writable = ax_app_file_open(&s, 0, AX_FILE_WRITE);
    assert(writable > 0 && ax_app_file_close(&s, writable) == AX_OK);
    assert(ax_services_end(&s) == AX_OK && syncs == before + 2);
}

int main(void)
{
    struct ax_service_scope s;
    ax_resource_scope_begin(&s, 0x1234ABCD, &backend);
    assert(!ax_app_mem_alloc(&s, 0));
    assert(!ax_app_mem_alloc(&s, UINT32_MAX));
    unsigned char *p = ax_app_mem_alloc(&s, 16);
    assert(p && (uintptr_t)p % 8 == 0);
    assert(!memcmp(p, (char[16]){0}, 16));
    memset(p, 0xA5, 16);
    fail_alloc = 1;
    assert(!ax_app_mem_realloc(&s, p, 128));
    assert(s.bytes == 16 && p[0] == 0xA5);
    fail_alloc = 0;
    p = ax_app_mem_realloc(&s, p, 128);
    assert(p && p[15] == 0xA5 && p[16] == 0 && s.bytes == 128);
    p = ax_app_mem_realloc(&s, p, 8);
    assert(p && p[7] == 0xA5 && s.bytes == 8);
    assert(ax_app_mem_free(&s, (void *)1) == AX_E_HANDLE);
    assert(ax_app_mem_free(&s, p) == 0);
    assert(ax_app_mem_free(&s, p) == AX_E_HANDLE);
    p = ax_app_mem_alloc(&s, 128 * 1024);
    assert(p);
    assert(ax_app_mem_free(&s, p) == 0);
    for (unsigned i = 0; i < 40; ++i)
        assert(ax_app_mem_alloc(&s, 17 + i));
    size_t before = live_bytes;
    budget = before;
    assert(!ax_app_mem_alloc(&s, 1));
    assert(live_bytes == before);
    budget = 1024 * 1024;

    ax_i32 h = ax_app_file_open(&s, 10, AX_FILE_WRITE);
    assert(h > 0);
    const ax_u16 expected[] = {'D', '1', '2', '3', '4', 'A', 'B', 'C',
                               'D', '0', 'A', '.', 'd', 'a', 't', 0};
    assert(!memcmp(opened_name, expected, sizeof(expected)));
    assert(ax_app_file_open(&s, 0, 3) == AX_E_ARGUMENT);
    assert(ax_app_file_read(&s, h, data, 1) == AX_E_HANDLE);
    assert(ax_app_file_write(&s, h, "abcd", 4) == 4);
    assert(ax_app_file_close(&s, h) == 0);
    assert(syncs == 1);
    assert(ax_app_file_close(&s, h) == AX_E_HANDLE);
    ax_i32 h2 = ax_app_file_open(&s, 10, AX_FILE_READ);
    assert(h2 > h);
    assert(ax_app_file_write(&s, h2, "e", 1) == AX_E_HANDLE);
    assert(ax_app_file_read(&s, h, data, 1) == AX_E_HANDLE);
    char out[8] = {0};
    assert(ax_app_file_read(&s, h2, out, 8) == 4);
    assert(!memcmp(out, "abcd", 4));
    assert(ax_app_file_read(&s, h2, out, 1) == 0);
    bad_count = 1;
    assert(ax_app_file_read(&s, h2, out, 1) == AX_E_IO);
    bad_count = 0;
    for (unsigned i = 0; i < 12; ++i)
        assert(ax_app_file_open(&s, 256 + i, AX_FILE_READ) > 0);
    const ax_u16 expanded[] = {'D', '1', '2', '3', '4', 'A', 'B', 'C', 'D', '_', '0', '0',
                               '0', '0', '0', '1', '0', 'B', '.', 'd', 'a', 't', 0};
    assert(!memcmp(opened_name, expanded, sizeof(expanded)));
    before = live_bytes;
    fail_open = 1;
    assert(ax_app_file_open(&s, UINT32_MAX, AX_FILE_READ) == AX_E_IO);
    assert(live_bytes == before);
    fail_open = 0;
    const char *invalid[] = {
        "", ".", "..", "../x", "a\\b", "a:b", "\xC0\x80", "\xED\xA0\x80", "\xF4\x90\x80\x80"};
    for (unsigned i = 0; i < sizeof(invalid) / sizeof(*invalid); ++i)
        assert(ax_app_file_open_named(&s, invalid[i], AX_FILE_WRITE) == AX_E_ARGUMENT);
    assert(ax_app_file_open_named(&s, "note-\xF0\x9F\x93\x9D.txt", AX_FILE_WRITE) > 0);
    assert(opened_name[0] == 'U' && opened_name[9] == '_' && opened_name[15] == 0xD83D &&
           opened_name[16] == 0xDCDD);
    assert(ax_app_managed_surface(&s) == data);
    assert(ax_app_managed_surface(&s) == data);
    fail_close = 1;
    assert(ax_services_end(&s) == AX_E_IO);
    assert(syncs == 2); /* The failed writable close still attempted sync. */
    assert(allocations == releases && opens == closes && redraws == 1 && !s.bytes && !live_bytes);
    assert(ax_services_end(&s) == 0);
    assert(redraws == 1);
    assert(ax_app_file_open(&s, 0, AX_FILE_READ) == AX_E_UNAVAILABLE);
    assert(!ax_app_mem_alloc(&s, 1));
    fail_close = 0;
    ax_resource_scope_begin(&s, 2, &backend);
    assert(ax_app_managed_surface(&s) == data);
    assert(ax_app_managed_redraw(&s) == 0 && redraws == 2);
    assert(ax_services_end(&s) == 0 && redraws == 2);
    check_storage_failures();
    puts("PASS: dynamic allocation/handles, OS exhaustion, realloc, UTF-8 namespaces, stale "
         "tokens, failure cleanup, writable-close durability errors");
    return 0;
}
