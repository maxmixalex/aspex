#include "ax_exchange.h"

#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct medium {
  ax_u8* bytes;
  ax_u32 size;
  ax_u32 syncs;
  ax_u32 fail_sync;
  ax_u32 fail_write;
};
static ax_status read_at(void* opaque, ax_u32 offset, void* output, ax_u32 length) {
  struct medium* medium = opaque;
  if (offset > medium->size || length > medium->size - offset)
    return AX_E_IO;
  /* Both spans follow the disk callback contract; medium bounds are checked above. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(output, medium->bytes + offset, length);
  return AX_OK;
}
static ax_status write_at(void* opaque, ax_u32 offset, const void* input, ax_u32 length) {
  struct medium* medium = opaque;
  if (medium->fail_write || offset > medium->size || length > medium->size - offset)
    return AX_E_IO;
  /* Both spans follow the disk callback contract; medium bounds are checked above. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(medium->bytes + offset, input, length);
  return AX_OK;
}
static ax_status sync_medium(void* opaque) {
  struct medium* medium = opaque;
  medium->syncs++;
  return medium->fail_sync == medium->syncs ? AX_E_IO : AX_OK;
}
static ax_u32 size_medium(void* opaque) {
  return ((struct medium*)opaque)->size;
}
static ax_u32 live_allocations;
static void* allocate(ax_u32 bytes) {
  void* allocation = malloc(bytes);
  if (allocation)
    live_allocations++;
  return allocation;
}
static void release(void* allocation) {
  if (allocation) {
    assert(live_allocations);
    live_allocations--;
  }
  free(allocation);
}
static void check_status(struct ax_exchange* volume, enum ax_exchange_owner owner, ax_u32 dirty) {
  struct ax_exchange_status status;
  assert(ax_exchange_get_status(volume, &status) == AX_OK);
  assert(status.owner == owner);
  assert(status.dirty == dirty);
}
int main(void) {
  struct medium medium = {0};
  medium.size = AX_EXCHANGE_HEADER_BYTES + 8192u * 512u;
  medium.bytes = calloc(1, medium.size);
  assert(medium.bytes);
  struct ax_exchange_backend backend = {&medium,     read_at,  write_at, sync_medium,
                                        size_medium, allocate, release};
  struct ax_exchange* volume;
  assert(ax_exchange_open(&backend, &volume) == AX_E_IO);
  assert(ax_exchange_format(&backend, 8192) == AX_OK);
  assert(ax_exchange_open(&backend, &volume) == AX_OK);
  check_status(volume, AX_EXCHANGE_OWNER_DEVICE, 0);
  assert(ax_exchange_mkdir(volume, "/Resources") == AX_OK);
  assert(ax_exchange_mkdir(volume, "/Resources") == AX_EXCHANGE_E_EXISTS);
  check_status(volume, AX_EXCHANGE_OWNER_DEVICE, 0);
  assert(ax_exchange_mkdir(volume, "/../Forbidden") == AX_E_ARGUMENT);

  struct ax_exchange_file* file;
  ax_u32 flags = AX_EXCHANGE_OPEN_READ | AX_EXCHANGE_OPEN_WRITE | AX_EXCHANGE_OPEN_CREATE;
  assert(ax_exchange_file_open(volume, "/Resources/绘图 data.txt", flags, &file) == AX_OK);
  struct ax_exchange_file* duplicate;
  assert(ax_exchange_file_open(volume, "/RESOURCES/绘图 DATA.TXT", AX_EXCHANGE_OPEN_READ,
                               &duplicate) == AX_EXCHANGE_E_BUSY);
  assert(ax_exchange_host_begin(volume) == AX_EXCHANGE_E_BUSY);
  assert(ax_exchange_close(volume) == AX_EXCHANGE_E_BUSY);
  const char original[] = "Stock OS exchange preserves this file across host ownership.";
  ax_u32 count;
  assert(ax_exchange_file_write(file, original, sizeof original, &count) == AX_OK);
  assert(count == sizeof original);
  ax_u32 position;
  assert(ax_exchange_file_seek(file, -5, 2, &position) == AX_OK);
  assert(position == sizeof original - 5);
  assert(ax_exchange_file_seek(file, (ax_i32)0x80000000u, 1, &position) == AX_EXCHANGE_E_RANGE);
  assert(ax_exchange_file_seek(file, 1, 2, &position) == AX_EXCHANGE_E_RANGE);
  assert(ax_exchange_file_close(file) == AX_OK);
  assert(ax_exchange_rename(volume, "/Resources/绘图 data.txt", "/Resources/测试 file.txt") ==
         AX_OK);
  struct ax_exchange_dir* directory;
  assert(ax_exchange_dir_open(volume, "/Resources", &directory) == AX_OK);
  struct ax_exchange_entry entry;
  assert(ax_exchange_dir_read(directory, &entry) == AX_OK);
  assert(strcmp(entry.name, "测试 file.txt") == 0);
  assert(entry.info.size == sizeof original);
  assert(ax_exchange_host_begin(volume) == AX_EXCHANGE_E_BUSY);
  assert(ax_exchange_dir_read(directory, &entry) == AX_OK && !entry.name[0]);
  assert(ax_exchange_dir_close(directory) == AX_OK);

  /* Host sector access uses the same persistent bytes and invalidates the
   * calculator's FAT cache on ownership transfer, without exposing headers. */
  ax_u32 offset = AX_EXCHANGE_HEADER_BYTES;
  while (offset + sizeof original <= medium.size &&
         memcmp(medium.bytes + offset, original, sizeof original))
    offset++;
  assert(offset + sizeof original <= medium.size);
  ax_u32 sector = (offset - AX_EXCHANGE_HEADER_BYTES) / 512u;
  ax_u32 in_sector = (offset - AX_EXCHANGE_HEADER_BYTES) % 512u;
  assert(ax_exchange_host_begin(volume) == AX_OK);
  check_status(volume, AX_EXCHANGE_OWNER_HOST, 1);
  assert(ax_exchange_file_open(volume, "/Resources/测试 file.txt", AX_EXCHANGE_OPEN_READ, &file) ==
         AX_EXCHANGE_E_BUSY);
  ax_u8 block[512];
  assert(ax_exchange_host_read(volume, 0, block, 1) == AX_OK);
  assert(block[510] == 0x55 && block[511] == 0xaa);
  assert(ax_exchange_host_read(volume, 8192, block, 1) == AX_EXCHANGE_E_RANGE);
  assert(ax_exchange_host_write(volume, 0xffffffffu, block, 1) == AX_EXCHANGE_E_RANGE);
  assert(ax_exchange_host_read(volume, sector, block, 1) == AX_OK);
  block[in_sector] = 'H';
  assert(ax_exchange_host_write(volume, sector, block, 1) == AX_OK);
  assert(ax_exchange_sync(volume) == AX_OK);
  assert(ax_exchange_host_eject(volume) == AX_OK);
  assert(ax_exchange_close(volume) == AX_EXCHANGE_E_BUSY);
  assert(ax_exchange_host_begin(volume) == AX_EXCHANGE_E_BUSY);
  assert(ax_exchange_host_read(volume, sector, block, 1) == AX_EXCHANGE_E_BUSY);
  assert(ax_exchange_host_end(volume) == AX_OK);
  assert(ax_exchange_close(volume) == AX_OK);
  assert(ax_exchange_open(&backend, &volume) == AX_OK);
  assert(ax_exchange_file_open(volume, "/Resources/测试 file.txt", AX_EXCHANGE_OPEN_READ, &file) ==
         AX_OK);
  assert(ax_exchange_file_read(file, block, sizeof original, &count) == AX_OK);
  assert(count == sizeof original && block[0] == 'H');
  assert(memcmp(block + 1, original + 1, sizeof original - 1) == 0);
  assert(ax_exchange_file_close(file) == AX_OK);

  /* Cable removal without eject keeps the durable dirty marker across cold
   * reopen. Existing files are readable; new writes require host recovery. */
  assert(ax_exchange_host_begin(volume) == AX_OK);
  assert(ax_exchange_host_end(volume) == AX_OK);
  assert(ax_exchange_close(volume) == AX_OK);
  assert(ax_exchange_open(&backend, &volume) == AX_OK);
  check_status(volume, AX_EXCHANGE_OWNER_RECOVERY, 1);
  assert(ax_exchange_file_open(volume, "/Resources/测试 file.txt", flags, &file) ==
         AX_EXCHANGE_E_DIRTY);
  assert(ax_exchange_file_open(volume, "/Resources/测试 file.txt", AX_EXCHANGE_OPEN_READ, &file) ==
         AX_OK);
  assert(ax_exchange_file_close(file) == AX_OK);
  assert(ax_exchange_host_begin(volume) == AX_OK);
  assert(ax_exchange_host_eject(volume) == AX_OK);
  assert(ax_exchange_host_end(volume) == AX_OK);

  /* A failed dirty-marker flush must reject the write before FAT data changes. */
  medium.fail_sync = medium.syncs + 1;
  assert(ax_exchange_file_open(volume, "/NeverCreated.bin", flags, &file) == AX_E_IO);
  assert(ax_exchange_close(volume) == AX_OK);
  assert(ax_exchange_open(&backend, &volume) == AX_OK);
  check_status(volume, AX_EXCHANGE_OWNER_RECOVERY, 1);
  struct ax_exchange_info info;
  assert(ax_exchange_stat(volume, "/NeverCreated.bin", &info) == AX_EXCHANGE_E_NOT_FOUND);
  assert(ax_exchange_host_begin(volume) == AX_OK);
  assert(ax_exchange_host_eject(volume) == AX_OK);
  assert(ax_exchange_host_end(volume) == AX_OK);

  /* A failed close still releases the stream and keeps the durable volume
   * dirty; the Runtime can unwind its scope without leaking an opaque FIL. */
  assert(ax_exchange_file_open(volume, "/CloseFailure.bin", flags, &file) == AX_OK);
  medium.fail_sync = medium.syncs + 1;
  assert(ax_exchange_file_close(file) == AX_E_IO);
  struct ax_exchange_status status;
  assert(ax_exchange_get_status(volume, &status) == AX_OK && !status.open_files);
  check_status(volume, AX_EXCHANGE_OWNER_RECOVERY, 1);
  assert(ax_exchange_close(volume) == AX_OK);
  assert(ax_exchange_open(&backend, &volume) == AX_OK);
  check_status(volume, AX_EXCHANGE_OWNER_RECOVERY, 1);
  assert(ax_exchange_host_begin(volume) == AX_OK);
  assert(ax_exchange_host_eject(volume) == AX_OK);
  assert(ax_exchange_host_end(volume) == AX_OK);

  /* A host can safely eject structurally invalid FAT data. Failed immediate
   * mounts must keep recovery export available and unregister FatFs before
   * the owning Runtime context is freed. */
  ax_u8 valid_boot[512];
  assert(ax_exchange_host_begin(volume) == AX_OK);
  assert(ax_exchange_host_read(volume, 0, valid_boot, 1) == AX_OK);
  ax_u8 invalid_boot[512] = {0};
  assert(ax_exchange_host_write(volume, 0, invalid_boot, 1) == AX_OK);
  assert(ax_exchange_host_eject(volume) == AX_OK);
  assert(ax_exchange_host_end(volume) == AX_OK);
  check_status(volume, AX_EXCHANGE_OWNER_RECOVERY, 1);
  assert(ax_exchange_stat(volume, "/Resources/测试 file.txt", &info) == AX_E_IO);
  assert(ax_exchange_close(volume) == AX_OK);
  assert(ax_exchange_open(&backend, &volume) == AX_OK);
  assert(ax_exchange_host_begin(volume) == AX_OK);
  assert(ax_exchange_host_write(volume, 0, valid_boot, 1) == AX_OK);
  assert(ax_exchange_host_eject(volume) == AX_OK);
  assert(ax_exchange_host_end(volume) == AX_OK);
  assert(ax_exchange_stat(volume, "/", &info) == AX_OK);
  assert(info.attributes == AX_EXCHANGE_ATTRIBUTE_DIRECTORY);

  /* Exhaust physical allocation rather than a per-file or resource quota. */
  assert(ax_exchange_file_open(volume, "/Full.bin", flags, &file) == AX_OK);
  ax_u8 payload[8192];
  for (ax_u32 i = 0; i < sizeof payload; ++i)
    payload[i] = (ax_u8)(i * 29u + 7u);
  ax_status result = AX_OK;
  ax_u32 total = 0;
  ax_u32 partial = 0;
  while (result == AX_OK && total < medium.size) {
    result = ax_exchange_file_write(file, payload, sizeof payload, &count);
    if (result == AX_OK && count < sizeof payload) {
      assert(count);
      partial++;
    }
    total += count;
  }
  assert(result == AX_EXCHANGE_E_NO_SPACE && !count && partial == 1 && total > 3u * 1024u * 1024u);
  ax_u32 full_size = 0;
  assert(ax_exchange_file_size(file, &full_size) == AX_OK && full_size == total);
  assert(ax_exchange_file_write(file, payload, 1, &count) == AX_EXCHANGE_E_NO_SPACE && !count);
  assert(ax_exchange_file_close(file) == AX_OK);
  check_status(volume, AX_EXCHANGE_OWNER_DEVICE, 0);
  assert(ax_exchange_file_open(volume, "/Full.bin", AX_EXCHANGE_OPEN_READ, &file) == AX_OK);
  ax_u32 verified = 0;
  while (verified < total) {
    assert(ax_exchange_file_read(file, block, sizeof block, &count) == AX_OK && count);
    for (ax_u32 i = 0; i < count; ++i)
      assert(block[i] == payload[(verified + i) % sizeof payload]);
    verified += count;
  }
  assert(ax_exchange_file_read(file, block, sizeof block, &count) == AX_OK && !count);
  assert(ax_exchange_file_close(file) == AX_OK);
  assert(ax_exchange_file_open(volume, "/Resources/测试 file.txt", AX_EXCHANGE_OPEN_READ, &file) ==
         AX_OK);
  assert(ax_exchange_file_read(file, block, sizeof original, &count) == AX_OK &&
         count == sizeof original && block[0] == 'H');
  assert(memcmp(block + 1, original + 1, sizeof original - 1) == 0);
  assert(ax_exchange_file_close(file) == AX_OK);
  assert(ax_exchange_unlink(volume, "/Full.bin") == AX_OK);
  assert(ax_exchange_close(volume) == AX_OK);
  assert(live_allocations == 0);
  free(medium.bytes);
  printf("exchange: UTF-8, ownership, cold persistence, failed flush, bounds and full-volume "
         "checks passed\n");
  return 0;
}
