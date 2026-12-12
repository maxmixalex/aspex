#include "ax_exchange.h"

#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct medium {
  ax_u8* data;
  ax_u32 size, capacity, writes, syncs, fail_write, fail_sync;
};
static ax_u32 live, largest;
static void* allocate(ax_u32 bytes) {
  void* result = malloc(bytes);
  if (result)
    live++;
  if (bytes > largest)
    largest = bytes;
  return result;
}
static void release(void* data) {
  if (data) {
    assert(live);
    live--;
    free(data);
  }
}
static ax_status read_at(void* opaque, ax_u32 offset, void* output, ax_u32 bytes) {
  struct medium* medium = opaque;
  if (offset > medium->size || bytes > medium->size - offset)
    return AX_E_IO;
  // Bounds are asserted above; C11 Annex K is unavailable on the host test libc.
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(output, medium->data + offset, bytes);
  return AX_OK;
}
static ax_status write_at(void* opaque, ax_u32 offset, const void* data, ax_u32 bytes) {
  struct medium* medium = opaque;
  if (offset > medium->size || bytes > medium->size - offset)
    return AX_E_IO;
  medium->writes++;
  if (medium->fail_write == medium->writes) {
    // Bounds are asserted above; C11 Annex K is unavailable on the host test libc.
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    memcpy(medium->data + offset, data, bytes / 2);
    return AX_E_IO;
  }
  // Bounds are asserted above; C11 Annex K is unavailable on the host test libc.
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(medium->data + offset, data, bytes);
  return AX_OK;
}
static ax_status sync_at(void* opaque) {
  struct medium* medium = opaque;
  medium->syncs++;
  return medium->syncs == medium->fail_sync ? AX_E_IO : AX_OK;
}
static ax_u32 size_at(void* opaque) {
  return ((struct medium*)opaque)->size;
}
static struct ax_exchange_backend backend(struct medium* medium) {
  return (struct ax_exchange_backend){medium,  read_at,  write_at, sync_at,
                                      size_at, allocate, release};
}
static void init(struct medium* medium, ax_u32 sectors, ax_u32 maximum) {
  *medium = (struct medium){.size = AX_EXCHANGE_HEADER_BYTES + sectors * 512u,
                            .capacity = AX_EXCHANGE_HEADER_BYTES + maximum * 512u};
  medium->data = calloc(1, medium->capacity);
  assert(medium->data);
}
static void seed(struct ax_exchange* volume) {
  ax_status prepared = ax_exchange_prepare_primary(volume);
  assert(prepared == AX_OK);
  assert(ax_exchange_prepare_primary(volume) == AX_OK);
  assert(ax_exchange_mkdir(volume, "/Documents/测试") == AX_OK);
  struct ax_exchange_file* file;
  assert(ax_exchange_file_open(volume, "/Documents/测试/retained.bin",
                               AX_EXCHANGE_OPEN_WRITE | AX_EXCHANGE_OPEN_CREATE, &file) == AX_OK);
  ax_u8 chunk[1024];
  for (ax_u32 i = 0; i < sizeof chunk; ++i)
    chunk[i] = (ax_u8)(i * 31u + 11u);
  for (ax_u32 i = 0; i < 7; ++i) {
    ax_u32 written;
    assert(ax_exchange_file_write(file, chunk, sizeof chunk, &written) == AX_OK);
    assert(written == sizeof chunk);
  }
  assert(ax_exchange_file_close(file) == AX_OK);
}
static void verify(struct ax_exchange* volume) {
  static const char* const directories[] = {"/Apps",      "/Data",   "/Resources",
                                            "/Documents", "/System", "/System/Updates"};
  struct ax_exchange_info info;
  for (unsigned i = 0; i < sizeof directories / sizeof directories[0]; ++i)
    assert(ax_exchange_stat(volume, directories[i], &info) == AX_OK &&
           (info.attributes & AX_EXCHANGE_ATTRIBUTE_DIRECTORY));
  struct ax_exchange_file* file;
  assert(ax_exchange_file_open(volume, "/Documents/测试/retained.bin", AX_EXCHANGE_OPEN_READ,
                               &file) == AX_OK);
  ax_u8 chunk[1024];
  for (ax_u32 i = 0; i < 7; ++i) {
    ax_u32 read;
    assert(ax_exchange_file_read(file, chunk, sizeof chunk, &read) == AX_OK);
    assert(read == sizeof chunk);
    for (ax_u32 j = 0; j < sizeof chunk; ++j)
      assert(chunk[j] == (ax_u8)(j * 31u + 11u));
  }
  assert(ax_exchange_file_close(file) == AX_OK);
}
static void capacity_variants(void) {
  static const ax_u32 sizes[] = {16 * 2048, 32 * 2048, 64 * 2048, 20 * 2048};
  for (unsigned i = 0; i < sizeof sizes / sizeof sizes[0]; ++i) {
    struct medium medium;
    init(&medium, sizes[i], sizes[i]);
    struct ax_exchange_backend io = backend(&medium);
    assert(ax_exchange_format(&io, sizes[i]) == AX_OK);
    struct ax_exchange* volume;
    assert(ax_exchange_open(&io, &volume) == AX_OK);
    seed(volume);
    struct ax_exchange_status status;
    assert(ax_exchange_get_status(volume, &status) == AX_OK);
    assert(status.sector_count == sizes[i] && status.free_sectors < sizes[i] &&
           status.free_sectors > sizes[i] * 9 / 10);
    verify(volume);
    assert(ax_exchange_close(volume) == AX_OK);
    free(medium.data);
    assert(!live);
  }
}
static void interrupted_growth(void) {
  struct medium medium;
  init(&medium, 16 * 2048, 64 * 2048);
  struct ax_exchange_backend io = backend(&medium);
  assert(ax_exchange_format(&io, 16 * 2048) == AX_OK);
  struct ax_exchange* volume;
  assert(ax_exchange_open(&io, &volume) == AX_OK);
  seed(volume);
  ax_u32 writes_before_probe = medium.writes, syncs_before_probe = medium.syncs;
  assert(ax_exchange_resize_probe(volume, 32 * 2048) == AX_OK);
  assert(medium.writes == writes_before_probe && medium.syncs == syncs_before_probe);
  assert(ax_exchange_resize_prepare(volume, 32 * 2048) == AX_OK);
  assert(ax_exchange_host_begin(volume) == AX_E_BUSY);
  medium.size += 8192 + 17; /* Interrupted short allocation, including a partial sector. */
  assert(ax_exchange_close(volume) == AX_OK);
  assert(ax_exchange_open(&io, &volume) == AX_OK);
  struct ax_exchange_status state;
  assert(ax_exchange_get_status(volume, &state) == AX_OK && state.sector_count == 16 * 2048);
  verify(volume);
  assert(ax_exchange_resize_prepare(volume, 32 * 2048) == AX_OK);
  medium.size = AX_EXCHANGE_HEADER_BYTES + 32 * 2048 * 512;
  assert(ax_exchange_resize_commit(volume) == AX_OK);
  assert(ax_exchange_close(volume) == AX_OK);
  assert(ax_exchange_open(&io, &volume) == AX_OK);
  assert(ax_exchange_get_status(volume, &state) == AX_OK && state.sector_count == 32 * 2048);
  verify(volume);
  assert(ax_exchange_resize_prepare(volume, 64 * 2048) == AX_OK);
  medium.size = medium.capacity;
  assert(ax_exchange_resize_commit(volume) == AX_OK);
  assert(ax_exchange_close(volume) == AX_OK);
  assert(ax_exchange_open(&io, &volume) == AX_OK);
  assert(ax_exchange_get_status(volume, &state) == AX_OK && state.sector_count == 64 * 2048);
  verify(volume);
  assert(ax_exchange_close(volume) == AX_OK);
  free(medium.data);
  assert(!live);
}
static void growth_failures(void) {
  for (int writing = 0; writing <= 1; ++writing)
    for (ax_u32 failure = 1; failure <= (writing ? 75u : 10u); ++failure) {
      struct medium medium;
      init(&medium, 16 * 2048, 32 * 2048);
      struct ax_exchange_backend io = backend(&medium);
      assert(ax_exchange_format(&io, 16 * 2048) == AX_OK);
      struct ax_exchange* volume;
      assert(ax_exchange_open(&io, &volume) == AX_OK);
      seed(volume);
      if (writing)
        medium.fail_write = medium.writes + failure;
      else
        medium.fail_sync = medium.syncs + failure;
      ax_status result = ax_exchange_resize_prepare(volume, 32 * 2048);
      if (!result) {
        medium.size = medium.capacity;
        result = ax_exchange_resize_commit(volume);
      }
      (void)result; /* A failed flush may have durably committed either valid size. */
      medium.fail_write = medium.fail_sync = 0;
      assert(ax_exchange_close(volume) == AX_OK);
      assert(ax_exchange_open(&io, &volume) == AX_OK);
      struct ax_exchange_status state;
      assert(ax_exchange_get_status(volume, &state) == AX_OK);
      assert(state.sector_count == 16 * 2048 || state.sector_count == 32 * 2048);
      verify(volume);
      assert(ax_exchange_close(volume) == AX_OK);
      free(medium.data);
      assert(!live);
    }
}
static void copied_legacy(void) {
  struct medium old, next;
  init(&old, 8192, 8192);
  init(&next, 32 * 2048, 32 * 2048);
  struct ax_exchange_backend before = backend(&old), after = backend(&next);
  assert(ax_exchange_format(&before, 8192) == AX_OK);
  struct ax_exchange* volume;
  assert(ax_exchange_open(&before, &volume) == AX_OK);
  seed(volume);
  ax_u32 writes_before_probe = old.writes, syncs_before_probe = old.syncs;
  assert(ax_exchange_resize_probe(volume, 32 * 2048) == AX_E_UNAVAILABLE);
  assert(old.writes == writes_before_probe && old.syncs == syncs_before_probe);
  assert(ax_exchange_resize_prepare(volume, 32 * 2048) == AX_E_UNAVAILABLE);
  next.fail_write = 7;
  assert(ax_exchange_copy(volume, &after, 32 * 2048) != AX_OK);
  verify(volume);
  next.fail_write = 0;
  assert(ax_exchange_copy(volume, &after, 32 * 2048) == AX_OK);
  verify(volume);
  assert(ax_exchange_close(volume) == AX_OK);
  assert(ax_exchange_open(&after, &volume) == AX_OK);
  verify(volume);
  assert(ax_exchange_close(volume) == AX_OK);
  free(old.data);
  free(next.data);
  assert(!live);
  assert(largest < 16384); /* No volume/file-sized firmware allocation. */
}
int main(void) {
  assert(AX_EXCHANGE_DEFAULT_SECTORS == 32 * 2048);
  capacity_variants();
  interrupted_growth();
  growth_failures();
  copied_legacy();
  puts("capacity: 16/32/64/custom, reserved FAT16 growth, partial allocation rollback, torn "
       "writes/flush failures, verified legacy copy and bounded memory passed");
  return 0;
}
