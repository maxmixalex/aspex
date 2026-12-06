#include "ax_exchange.h"
#include "ax_environment.h"
#include "stock_services.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static ax_u8* data;
static ax_u32 live, mounts, closes;
static const ax_u32 size = AX_EXCHANGE_HEADER_BYTES + 8192u * 512u;
static void* allocate(ax_u32 bytes) {
  void* value = malloc(bytes);
  if (value)
    live++;
  return value;
}
static void release(void* pointer) {
  if (pointer) {
    assert(live);
    live--;
  }
  free(pointer);
}
static ax_status read_at(void* context, ax_u32 offset, void* bytes, ax_u32 length) {
  (void)context;
  if (offset > size || length > size - offset)
    return AX_E_IO;
  // Bounds are asserted above; C11 Annex K is unavailable on the host test libc.
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(bytes, data + offset, length);
  return AX_OK;
}
static ax_status write_at(void* context, ax_u32 offset, const void* bytes, ax_u32 length) {
  (void)context;
  if (offset > size || length > size - offset)
    return AX_E_IO;
  // Bounds are asserted above; C11 Annex K is unavailable on the host test libc.
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(data + offset, bytes, length);
  return AX_OK;
}
static ax_status sync_at(void* context) {
  (void)context;
  return AX_OK;
}
static ax_u32 size_at(void* context) {
  (void)context;
  return size;
}
static const struct ax_exchange_backend disk = {0,       read_at,  write_at, sync_at,
                                                size_at, allocate, release};
ax_status ax_exchange_stock_open(ax_u32 sectors, struct ax_exchange** volume) {
  assert(!sectors);
  mounts++;
  return ax_exchange_open(&disk, volume);
}
ax_status ax_exchange_stock_close(struct ax_exchange* volume) {
  closes++;
  return ax_exchange_close(volume);
}
static const struct ax_resource_backend resources = {.allocate = allocate, .release = release};

static ax_u32 finished;
static int changed_source;
static const struct ax_environment_item items[] = {
    {100, 3u * 1024u * 1024u + 17u, "/Apps/Legacy app.axf"},
    {101, 0, "/Data/0000002A/empty.bin"},
    {102, 37, "/Data/0000002A/Legacy/笔记/私有.dat"},
};
static ax_i32 next_item(void* context, ax_u32 index, struct ax_environment_item* item) {
  (void)context;
  if (index >= sizeof items / sizeof items[0])
    return 0;
  *item = items[index];
  return 1;
}
static ax_status source_read(void* context, ax_u32 id, ax_u32 offset, void* output, ax_u32 bytes,
                             ax_u32* count) {
  (void)context;
  assert(id >= 100 && id < 103);
  ax_u32 length = items[id - 100].bytes;
  assert(offset <= length);
  if (bytes > length - offset)
    bytes = length - offset;
  for (ax_u32 i = 0; i < bytes; ++i)
    ((ax_u8*)output)[i] = (ax_u8)((offset + i) * 31u + id + (changed_source ? 1u : 0u));
  *count = bytes;
  return AX_OK;
}
static ax_status finish_item(void* context, ax_u32 id) {
  (void)context;
  assert(id >= 100 && id < 103);
  finished++;
  return AX_OK;
}
int main(void) {
  data = calloc(1, size);
  assert(data);
  assert(ax_exchange_format(&disk, 8192) == AX_OK);
  struct ax_service_scope scope;
  ax_resource_scope_begin(&scope, 1, &resources);
  scope.paths = &ax_exchange_resources;
  struct ax_exchange* volume;
  assert(ax_exchange_scope_volume(&scope, &volume) == AX_OK);
  struct ax_exchange_file* filler;
  assert(ax_exchange_file_open(volume, "/filler.bin",
                               AX_EXCHANGE_OPEN_CREATE | AX_EXCHANGE_OPEN_WRITE, &filler) == AX_OK);
  ax_u8 block[4096] = {0};
  for (unsigned i = 0; i < 512; ++i) {
    ax_u32 count;
    assert(ax_exchange_file_write(filler, block, sizeof block, &count) == AX_OK &&
           count == sizeof block);
  }
  assert(ax_exchange_file_close(filler) == AX_OK);
  const struct ax_environment_source source = {0, next_item, source_read, finish_item};
  struct ax_environment_report report;
  assert(ax_environment_migrate(&scope, &source, &report) == AX_E_NO_SPACE);
  assert(report.failed_index == 0 && finished == 1);
  struct ax_exchange_info info;
  assert(ax_exchange_stat(volume, items[0].path, &info) == AX_E_NOT_FOUND);
  assert(ax_exchange_stat(volume, AX_ENVIRONMENT_RECEIPT, &info) == AX_E_NOT_FOUND);
  assert(ax_exchange_unlink(volume, "/filler.bin") == AX_OK);
  assert(ax_environment_migrate(&scope, &source, &report) == AX_OK);
  assert(report.copied == 3 && !report.matched && report.bytes == items[0].bytes + items[2].bytes);
  assert(report.failed_index == 0xffffffffu);
  ax_u32 receipt = report.receipt_crc;
  assert(ax_environment_verify(&scope, &source, &report) == AX_OK && report.receipt_crc == receipt);
  assert(ax_environment_migrate(&scope, &source, &report) == AX_OK && report.matched == 3 &&
         !report.copied);
  assert(ax_environment_verify_receipt(&scope, &report) == AX_OK && report.receipt_crc == receipt &&
         report.matched == 3);
  changed_source = 1;
  assert(ax_environment_verify_receipt(&scope, &report) == AX_OK);
  assert(ax_environment_verify(&scope, &source, &report) == AX_E_EXISTS);
  changed_source = 0;
  assert(ax_environment_verify(&scope, &source, &report) == AX_OK);
  struct ax_exchange_file* changed;
  ax_u32 count;
  assert(ax_exchange_file_open(volume, items[2].path, AX_EXCHANGE_OPEN_WRITE, &changed) == AX_OK);
  assert(ax_exchange_file_write(changed, "X", 1, &count) == AX_OK && count == 1);
  assert(ax_exchange_file_close(changed) == AX_OK);
  assert(ax_environment_migrate(&scope, &source, &report) == AX_E_EXISTS);
  assert(ax_environment_verify_receipt(&scope, &report) == AX_E_IO);
  assert(ax_exchange_stat(volume, items[2].path, &info) == AX_OK && info.size == items[2].bytes);
  assert(ax_services_end(&scope) == AX_OK && !live);
  free(data);
  puts(
      "environment migration: bounded streaming, full-volume pause/retry, empty and UTF-8 files, "
      "idempotence, source+target revalidation, durable manifest and conflict preservation passed");
  return 0;
}
