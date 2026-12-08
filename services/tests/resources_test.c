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
static unsigned fail_at_allocation;
static unsigned restore_allocation_bytes;
static int volume_end_busy;
static unsigned directory_closes;
static ax_u16 opened_name[512];
static unsigned char data[32];
static unsigned pos, length;
union allocation_header {
  size_t bytes;
  long double alignment;
};
static void* allocate(ax_u32 bytes) {
  if (fail_alloc || allocations + 1 == fail_at_allocation || bytes > budget - live_bytes)
    return NULL;
  union allocation_header* p = malloc(sizeof(*p) + bytes);
  assert(p);
  p->bytes = bytes;
  live_bytes += bytes;
  ++allocations;
  return p + 1;
}
static void release(void* pointer) {
  union allocation_header* p = (union allocation_header*)pointer - 1;
  assert(live_bytes >= p->bytes);
  live_bytes -= p->bytes;
  ++releases;
  free(p);
}
static ax_i32 open_file(const ax_u16* name, const char* mode) {
  if (fail_open)
    return -1;
  unsigned i = 0;
  do {
    assert(i < 512);
    opened_name[i] = name[i];
  } while (name[i++]);
  ++opens;
  pos = 0;
  if (mode[0] == 'w')
    length = 0;
  return (ax_i32)opens;
}
static ax_i32 read_file(ax_i32 h, void* out, ax_u32 count) {
  (void)h;
  if (bad_count)
    return (ax_i32)(count + 1);
  if (count > length - pos)
    count = length - pos;
  /* count is bounded by both the request and the remaining fixture data. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(out, data + pos, count);
  pos += count;
  return (ax_i32)count;
}
static ax_i32 write_file(ax_i32 h, const void* in, ax_u32 count) {
  (void)h;
  if (count > sizeof(data) - pos)
    count = sizeof(data) - pos;
  /* The preceding capacity check bounds this fixture write. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(data + pos, in, count);
  pos += count;
  if (pos > length)
    length = pos;
  return (ax_i32)count;
}
static ax_i32 close_file(ax_i32 h) {
  (void)h;
  ++closes;
  last_close_order = ++order;
  return fail_close ? -1 : 0;
}
static ax_i32 sync_storage(void) {
  assert(last_close_order > last_sync_order);
  last_sync_order = ++order;
  ++syncs;
  return fail_sync ? -1 : 0;
}
static void* surface(void) {
  return data;
}
static void redraw(void* p) {
  assert(p == data);
  if (restore_allocation_bytes) {
    /* Restoring stock UI may need memory after the application exhausted its
     * budget. Only resources that have actually been freed make this work. */
    void* scratch = allocate(restore_allocation_bytes);
    assert(scratch);
    release(scratch);
  }
  ++redraws;
}
static const struct ax_resource_backend backend = {allocate,     release,    open_file, read_file,
                                                   write_file,   close_file, surface,   redraw,
                                                   sync_storage, 0,          0};
static ax_i32 seek_file(ax_i32 handle, ax_i32 offset, ax_u32 origin) {
  (void)handle;
  ax_i32 target = offset + (origin == AX_SEEK_CUR   ? (ax_i32)pos
                            : origin == AX_SEEK_END ? (ax_i32)length
                                                    : 0);
  if (target < 0)
    target = 0;
  if ((ax_u32)target > length)
    target = (ax_i32)length;
  pos = (ax_u32)target;
  return 0;
}
static ax_i32 size_file(ax_i32 handle) {
  (void)handle;
  return (ax_i32)length;
}

static void check_random_access(void) {
  struct ax_resource_backend random = backend;
  random.seek = seek_file;
  random.size = size_file;
  struct ax_service_scope s;
  ax_resource_scope_begin(&s, 8, &random);
  ax_i32 handle = ax_app_file_open_named(&s, "seek.dat", AX_FILE_REPLACE);
  assert(handle > 0);
  assert(ax_app_file_write(&s, handle, "abcdef", 6) == 6);
  assert(ax_app_file_seek(&s, handle, -4, AX_SEEK_CUR) == 2);
  assert(ax_app_file_write(&s, handle, "XY", 2) == 2);
  assert(ax_app_file_size(&s, handle) == 6 && !memcmp(data, "abXYef", 6));
  assert(ax_app_file_seek(&s, handle, 10, AX_SEEK_SET) == 10);
  assert(ax_app_file_size(&s, handle) == 6);
  assert(ax_app_file_write(&s, handle, "Z", 1) == 1);
  assert(length == 11 && !memcmp(data, "abXYef\0\0\0\0Z", 11));
  assert(ax_app_file_seek(&s, handle, -2, AX_SEEK_END) == 9);
  unsigned char out[4] = {1, 1, 1, 1};
  assert(ax_app_file_read(&s, handle, out, 4) == 2 && out[0] == 0 && out[1] == 'Z');
  assert(ax_app_file_seek(&s, handle, (ax_i32)0x80000000u, AX_SEEK_CUR) == AX_E_ARGUMENT);
  assert(ax_app_file_seek(&s, handle, 0x7FFFFFFF, AX_SEEK_SET) == 0x7FFFFFFF);
  assert(ax_app_file_read(&s, handle, out, 1) == 0);
  assert(ax_app_file_write(&s, handle, "no", 2) == AX_E_RESOURCE && length == 11);
  assert(ax_app_file_seek(&s, handle, 1, AX_SEEK_CUR) == AX_E_ARGUMENT);
  assert(ax_app_file_close(&s, handle) == AX_OK);
  handle = ax_app_file_open_named(&s, "seek.dat", AX_FILE_APPEND_READ);
  assert(handle > 0 && ax_app_file_seek(&s, handle, 0, AX_SEEK_SET) == 0);
  assert(ax_app_file_write(&s, handle, "+", 1) == 1 && length == 12 && data[11] == '+');
  assert(ax_app_file_close(&s, handle) == AX_OK);
  handle = ax_app_file_open_named(&s, "seek.dat", AX_FILE_UPDATE);
  assert(handle > 0 && ax_app_file_seek(&s, handle, 34, AX_SEEK_SET) == 34);
  /* This original-file fixture can report a positive short write followed
   * by zero progress, but has no typed ENOSPC result. Gap filling must stop
   * with E_IO and must not report the zero-filled bytes as payload progress. */
  assert(ax_app_file_write(&s, handle, "Z", 1) == AX_E_IO && length == sizeof(data));
  for (unsigned i = 12; i < sizeof(data); ++i)
    assert(!data[i]);
  assert(ax_services_end(&s) == AX_OK);
  assert(allocations == releases && !live_bytes && opens == closes);
}

struct workspace_fixture {
  ax_u8* data;
  ax_u32 bytes;
  unsigned commits;
  int fail_replace;
};
static ax_status workspace_read(void* owner, const char* name, const void** out, ax_u32* bytes) {
  struct workspace_fixture* workspace = owner;
  assert(!strcmp(name, "note.dat"));
  if (!workspace->commits)
    return AX_E_IO;
  *out = workspace->data;
  *bytes = workspace->bytes;
  return AX_OK;
}
static ax_status workspace_replace(void* owner, const char* name, const void* in, ax_u32 bytes) {
  struct workspace_fixture* workspace = owner;
  assert(!strcmp(name, "note.dat"));
  if (workspace->fail_replace)
    return AX_E_IO;
  ax_u8* next = bytes ? allocate(bytes) : NULL;
  if (bytes && !next)
    return AX_E_RESOURCE;
  for (ax_u32 i = 0; i < bytes; ++i)
    next[i] = ((const ax_u8*)in)[i];
  if (workspace->data)
    release(workspace->data);
  workspace->data = next;
  workspace->bytes = bytes;
  ++workspace->commits;
  return AX_OK;
}
static const struct ax_workspace_backend workspace_backend = {workspace_read, workspace_replace};

static void check_workspaces(void) {
  struct ax_service_scope first, second;
  struct workspace_fixture original = {0}, copy = {0};
  ax_resource_scope_begin(&first, 8, &backend);
  ax_resource_scope_begin(&second, 8, &backend);
  struct ax_api api = {.context = &first};
  assert(ax_app_file_open_workspace(&first, "note.dat", AX_FILE_WRITE) == AX_E_UNAVAILABLE);
  ax_services_workspace(&second, &api, &copy, &workspace_backend);
  assert(!(api.capabilities & AX_CAP_WORKSPACE_FILES));
  ax_services_workspace(&first, &api, &original, &workspace_backend);
  assert(api.capabilities & AX_CAP_WORKSPACE_FILES);
  api.context = &second;
  ax_services_workspace(&second, &api, &copy, &workspace_backend);
  assert(ax_app_file_open_workspace(&first, "../note.dat", AX_FILE_WRITE) == AX_E_ARGUMENT);
  assert(ax_app_file_open_workspace(&first, "note.dat", 0) == AX_E_ARGUMENT);
  assert(ax_app_file_open_workspace(&first, "note.dat", AX_FILE_READ) == AX_E_IO);

  ax_i32 writer = ax_app_file_open_workspace(&first, "note.dat", AX_FILE_WRITE);
  assert(writer > 0 && ax_app_file_write(&first, writer, "old", 3) == 3);
  assert(!original.commits);
  assert(ax_app_file_close(&first, writer) == AX_OK);
  assert(original.commits == 1 && original.bytes == 3 && !memcmp(original.data, "old", 3));
  ax_i32 reader = ax_app_file_open_workspace(&first, "note.dat", AX_FILE_READ);
  writer = ax_app_file_open_workspace(&first, "note.dat", AX_FILE_WRITE);
  assert(reader > 0 && writer > reader);
  assert(ax_app_file_write(&first, writer, "replacement", 11) == 11);
  assert(ax_app_file_close(&first, writer) == AX_OK);
  char buffer[16] = {0};
  assert(ax_app_file_read(&first, reader, buffer, sizeof(buffer)) == 3);
  assert(!memcmp(buffer, "old", 3));
  assert(ax_app_file_read(&first, reader, buffer, 1) == 0);
  assert(ax_app_file_close(&first, reader) == AX_OK);

  /* A stock SAVE clone starts with the same serialized bytes. Later commits
   * replace one owner's body; they never mutate the clone or an open reader. */
  assert(workspace_replace(&copy, "note.dat", original.data, original.bytes) == AX_OK);
  writer = ax_app_file_open_workspace(&first, "note.dat", AX_FILE_WRITE);
  assert(writer > 0 && ax_app_file_write(&first, writer, "A", 1) == 1);
  assert(ax_app_file_close(&first, writer) == AX_OK);
  assert(copy.bytes == 11 && !memcmp(copy.data, "replacement", 11));
  assert(original.bytes == 1 && original.data[0] == 'A');

  unsigned commits = original.commits;
  writer = ax_app_file_open_workspace(&first, "note.dat", AX_FILE_WRITE);
  assert(writer > 0 && ax_app_file_write(&first, writer, "prefix", 6) == 6);
  fail_alloc = 1;
  assert(ax_app_file_write(&first, writer, "cannot allocate", 15) == AX_E_RESOURCE);
  fail_alloc = 0;
  assert(ax_app_file_close(&first, writer) == AX_E_RESOURCE);
  assert(original.commits == commits && original.bytes == 1 && original.data[0] == 'A');
  writer = ax_app_file_open_workspace(&first, "note.dat", AX_FILE_WRITE);
  assert(writer > 0 && ax_app_file_write(&first, writer, "prefix", 6) == 6);
  assert(ax_app_file_write(&first, writer, NULL, 1) == AX_E_ARGUMENT);
  assert(ax_app_file_close(&first, writer) == AX_E_ARGUMENT);
  assert(original.commits == commits && original.data[0] == 'A');

  writer = ax_app_file_open_workspace(&first, "note.dat", AX_FILE_WRITE);
  assert(writer > 0 && ax_app_file_write(&first, writer, "draft", 5) == 5);
  original.fail_replace = 1;
  assert(ax_app_file_close(&first, writer) == AX_E_IO);
  original.fail_replace = 0;
  assert(original.commits == commits && original.bytes == 1 && original.data[0] == 'A');
  size_t before = live_bytes;
  fail_at_allocation = allocations + 3;
  assert(ax_app_file_open_workspace(&first, "note.dat", AX_FILE_READ) == AX_E_RESOURCE);
  fail_at_allocation = 0;
  assert(live_bytes == before && !first.files);

  /* Empty replacement is intentional and survives a subsequent read. */
  writer = ax_app_file_open_workspace(&first, "note.dat", AX_FILE_WRITE);
  assert(writer > 0 && ax_app_file_close(&first, writer) == AX_OK);
  reader = ax_app_file_open_workspace(&first, "note.dat", AX_FILE_READ);
  assert(reader > 0 && ax_app_file_read(&first, reader, buffer, sizeof(buffer)) == 0);
  assert(ax_app_file_close(&first, reader) == AX_OK);
  assert(!original.bytes && !original.data);
  for (unsigned i = 0; i < 40; ++i)
    assert(ax_app_file_open_workspace(&second, "note.dat", AX_FILE_READ) > 0);
  writer = ax_app_file_open_workspace(&first, "note.dat", AX_FILE_WRITE);
  assert(writer > 0 && ax_app_file_write(&first, writer, "cleanup", 7) == 7);
  assert(ax_services_end(&first) == AX_OK);
  assert(original.bytes == 7 && !memcmp(original.data, "cleanup", 7));
  writer = ax_app_file_open_workspace(&second, "note.dat", AX_FILE_WRITE);
  assert(writer > 0 && ax_app_file_write(&second, writer, "failed cleanup", 14) == 14);
  copy.fail_replace = 1;
  assert(ax_services_end(&second) == AX_E_IO);
  assert(copy.bytes == 11 && !memcmp(copy.data, "replacement", 11));
  assert(!first.files && !second.files && !first.blocks && !second.blocks);
  assert(ax_services_end(&second) == AX_OK);
  release(original.data);
  release(copy.data);
  assert(allocations == releases && !live_bytes);
}

static void check_storage_failures(void) {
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

static ax_status end_volume(void* context) {
  assert(ax_resource_scope(context));
  return volume_end_busy ? AX_E_BUSY : AX_OK;
}
static void check_restore_after_release(void) {
  const struct ax_path_backend paths = {.end = end_volume};
  struct ax_service_scope s;
  ax_resource_scope_begin(&s, 3, &backend);
  s.paths = &paths;
  unsigned char* held = ax_app_mem_alloc(&s, 256);
  assert(held);
  held[0] = 0xA5;
  assert(ax_app_managed_surface(&s) == data);
  unsigned before = redraws;
  size_t retained = live_bytes;
  budget = retained;
  restore_allocation_bytes = 128;

  /* Neither explicit restoration nor cleanup may take the display away
   * from a live child, or consume its parent's resource ownership. */
  s.child_scopes = 1;
  assert(ax_app_managed_redraw(&s) == AX_E_BUSY);
  assert(ax_services_end(&s) == AX_E_BUSY);
  assert(redraws == before && s.surface == data && live_bytes == retained && held[0] == 0xA5);
  s.child_scopes = 0;

  /* A retained volume owner also postpones the final stock UI restoration. */
  volume_end_busy = 1;
  assert(ax_services_end(&s) == AX_E_BUSY);
  assert(redraws == before && s.surface == data && live_bytes == retained && held[0] == 0xA5);
  volume_end_busy = 0;
  assert(ax_services_end(&s) == AX_OK);
  assert(redraws == before + 1 && !s.magic && !s.surface && !s.blocks && !live_bytes);
  assert(allocations == releases);
  assert(ax_services_end(&s) == AX_OK && redraws == before + 1);
  restore_allocation_bytes = 0;
  budget = 1024 * 1024;
}

static void check_restore_after_image_release(void) {
  const struct ax_path_backend paths = {.end = end_volume};
  struct ax_service_scope s;
  struct ax_display_restore restore = {0};
  void* image = allocate(8192);
  assert(image);
  ax_resource_scope_begin(&s, 4, &backend);
  s.paths = &paths;
  assert(ax_app_mem_alloc(&s, 256));
  assert(ax_app_managed_surface(&s) == data);
  unsigned before = redraws;
  size_t retained = live_bytes;
  budget = retained;
  restore_allocation_bytes = 512;

  assert(ax_services_end_deferred(&s, NULL) == AX_E_ARGUMENT);
  s.child_scopes = 1;
  assert(ax_services_end_deferred(&s, &restore) == AX_E_BUSY);
  s.child_scopes = 0;
  volume_end_busy = 1;
  assert(ax_services_end_deferred(&s, &restore) == AX_E_BUSY);
  assert(!restore.surface && !restore.redraw && s.surface == data && live_bytes == retained);
  volume_end_busy = 0;
  assert(ax_services_end_deferred(&s, &restore) == AX_OK);
  assert(!s.magic && !s.surface && !s.blocks && redraws == before);
  assert(restore.surface == data && restore.redraw == redraw);
  assert(ax_services_end_deferred(&s, &restore) == AX_OK);
  /* Scope cleanup alone is insufficient while the loaded AXF is still held. */
  assert(!allocate(restore_allocation_bytes) && live_bytes == 8192);

  struct ax_service_scope other;
  ax_resource_scope_begin(&other, 5, &backend);
  assert(ax_app_managed_surface(&other) == data);
  assert(ax_services_end_deferred(&other, &restore) == AX_E_BUSY);
  assert(other.magic && other.surface == data && redraws == before);
  release(image);
  ax_services_restore_display(&restore);
  assert(redraws == before + 1 && !restore.surface && !restore.redraw && !live_bytes);
  ax_services_restore_display(&restore);
  ax_services_restore_display(NULL);
  assert(redraws == before + 1);
  assert(ax_services_end_deferred(&other, &restore) == AX_OK);
  ax_services_restore_display(&restore);
  assert(redraws == before + 2 && !live_bytes);

  /* A consumed close error still transfers a display needing restoration. */
  budget = 1024 * 1024;
  ax_resource_scope_begin(&s, 6, &backend);
  assert(ax_app_file_open(&s, 0, AX_FILE_READ) > 0);
  assert(ax_app_managed_surface(&s) == data);
  fail_close = 1;
  assert(ax_services_end_deferred(&s, &restore) == AX_E_IO);
  fail_close = 0;
  assert(!s.magic && !s.files && !live_bytes && restore.surface == data);
  ax_services_restore_display(&restore);
  assert(redraws == before + 3 && allocations == releases && opens == closes);
  ax_resource_scope_begin(&s, 7, &backend);
  assert(ax_services_end_deferred(&s, &restore) == AX_OK);
  ax_services_restore_display(&restore);
  assert(redraws == before + 3);
  restore_allocation_bytes = 0;
}

static ax_status cleanup_directory_open(void* context, const char* path, void** output) {
  assert(ax_resource_scope(context) && !strcmp(path, "/"));
  *output = data;
  return AX_OK;
}
static ax_status cleanup_directory_close(void* handle) {
  assert(handle == data);
  ++directory_closes;
  return AX_E_IO; /* The backend consumes this directory even on error. */
}
static void check_cleanup_error_across_busy(void) {
  const struct ax_path_backend paths = {
      .dir_open = cleanup_directory_open, .dir_close = cleanup_directory_close, .end = end_volume};
  for (int deferred = 0; deferred < 2; ++deferred) {
    for (int directory = 0; directory < 2; ++directory) {
      struct ax_service_scope s;
      struct ax_display_restore restore = {0};
      ax_resource_scope_begin(&s, 8, &backend);
      if (!directory)
        assert(ax_app_file_open(&s, 0, AX_FILE_READ) > 0);
      s.paths = &paths;
      if (directory)
        assert(ax_path_services.dir_open(&s, "/") > 0);
      unsigned char* held = ax_app_mem_alloc(&s, 256);
      assert(held && ax_app_managed_surface(&s) == data);
      held[0] = 0xA5;
      unsigned before = redraws;
      unsigned closed_before = directory ? directory_closes : closes;
      fail_close = 1;
      volume_end_busy = 1;
      for (int retry = 0; retry < 3; ++retry) {
        ax_status status = deferred ? ax_services_end_deferred(&s, &restore) : ax_services_end(&s);
        assert(status == AX_E_BUSY);
        assert(s.magic && s.surface == data && held[0] == 0xA5 && s.blocks);
        assert(!s.files && !s.directories && !restore.surface && !restore.redraw);
        assert(redraws == before);
        assert((directory ? directory_closes : closes) == closed_before + 1);
        fail_close = 0; /* The consumed close cannot be retried to recreate its error. */
      }
      volume_end_busy = 0;
      ax_status status = deferred ? ax_services_end_deferred(&s, &restore) : ax_services_end(&s);
      assert(status == AX_E_IO);
      assert(!s.magic && !live_bytes && allocations == releases);
      if (deferred) {
        assert(restore.surface == data && redraws == before);
        ax_services_restore_display(&restore);
      }
      assert(redraws == before + 1 && ax_services_end(&s) == AX_OK);
      ax_resource_scope_begin(&s, 9, &backend);
      assert(ax_services_end(&s) == AX_OK); /* No stale error in a new invocation. */
    }
  }
}

int main(void) {
  struct ax_service_scope s;
  ax_resource_scope_begin(&s, 0x1234ABCD, &backend);
  assert(!ax_app_mem_alloc(&s, 0));
  assert(!ax_app_mem_alloc(&s, UINT32_MAX));
  unsigned char* p = ax_app_mem_alloc(&s, 16);
  assert(ax_resource_owned_memory(&s, p, 16) == AX_OK);
  assert(ax_resource_owned_memory(&s, p + 3, 13) == AX_OK);
  assert(ax_resource_owned_memory(&s, p + 3, 14) == AX_E_HANDLE);
  assert(ax_resource_owned_memory(&s, p + 16, 1) == AX_E_HANDLE);
  assert(ax_resource_owned_memory(&s, p, 0) == AX_E_ARGUMENT);
  assert(ax_resource_owned_memory(&s, NULL, 1) == AX_E_ARGUMENT);
  /* Deliberately invalid sentinel verifies rejection before dereference. */
  // NOLINTNEXTLINE(performance-no-int-to-ptr)
  assert(ax_resource_owned_memory(&s, (void*)UINTPTR_MAX, 2) == AX_E_ARGUMENT);
  struct ax_service_scope foreign;
  ax_resource_scope_begin(&foreign, s.app_id, &backend);
  assert(ax_resource_owned_memory(&foreign, p, 16) == AX_E_HANDLE);
  assert(ax_services_end(&foreign) == AX_OK);
  assert(ax_resource_owned_memory(&foreign, p, 1) == AX_E_HANDLE);
  assert(p && (uintptr_t)p % 8 == 0);
  assert(!memcmp(p, (char[16]){0}, 16));
  /* Exactly the 16 bytes successfully allocated above are initialized. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(p, 0xA5, 16);
  fail_alloc = 1;
  assert(!ax_app_mem_realloc(&s, p, 128));
  assert(s.bytes == 16 && p[0] == 0xA5);
  fail_alloc = 0;
  p = ax_app_mem_realloc(&s, p, 128);
  assert(p && p[15] == 0xA5 && p[16] == 0 && s.bytes == 128);
  p = ax_app_mem_realloc(&s, p, 8);
  assert(p && p[7] == 0xA5 && s.bytes == 8);
  assert(ax_app_mem_free(&s, (void*)1) == AX_E_HANDLE);
  assert(ax_app_mem_free(&s, p) == 0);
  assert(ax_resource_owned_memory(&s, p, 1) == AX_E_HANDLE);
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
  assert(ax_app_file_open(&s, 0, 7) == AX_E_ARGUMENT);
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
  const char* invalid[] = {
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
  check_workspaces();
  check_random_access();
  check_restore_after_release();
  check_restore_after_image_release();
  check_cleanup_error_across_busy();
  puts("PASS: dynamic allocation/handles, OS exhaustion, realloc, UTF-8 namespaces, stale "
       "tokens, failure cleanup, writable-close durability errors, workspace snapshots and aborts");
  return 0;
}
