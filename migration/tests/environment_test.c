#include "ax_exchange.h"
#include "ax_environment.h"
#include "stock_services.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static ax_u8* data;
static ax_u32 live, mounts, closes, allocation_calls, fail_allocation_at;
static const ax_u32 size = AX_EXCHANGE_HEADER_BYTES + 8192u * 512u;
static void* allocate(ax_u32 bytes) {
  if (++allocation_calls == fail_allocation_at)
    return 0;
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
  /* Both ranges are bounded by the in-memory test disk; Annex K is unavailable. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(bytes, data + offset, length);
  return AX_OK;
}
static ax_status write_at(void* context, ax_u32 offset, const void* bytes, ax_u32 length) {
  (void)context;
  if (offset > size || length > size - offset)
    return AX_E_IO;
  /* Both ranges are bounded by the in-memory test disk; Annex K is unavailable. */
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

struct extra_source {
  struct ax_environment_item items[2];
  ax_u32 count, finished;
  int fail_finish;
};
static ax_i32 extra_next(void* context, ax_u32 index, struct ax_environment_item* item) {
  struct extra_source* extra = context;
  if (index >= extra->count)
    return 0;
  *item = extra->items[index];
  return 1;
}
static ax_status extra_read(void* context, ax_u32 id, ax_u32 offset, void* output, ax_u32 bytes,
                            ax_u32* count) {
  struct extra_source* extra = context;
  ax_u32 length = 0;
  int found = 0;
  for (ax_u32 i = 0; i < extra->count; ++i)
    if (extra->items[i].source_id == id) {
      length = extra->items[i].bytes;
      found = 1;
      break;
    }
  assert(found && offset <= length);
  if (bytes > length - offset)
    bytes = length - offset;
  for (ax_u32 i = 0; i < bytes; ++i)
    ((ax_u8*)output)[i] = (ax_u8)((offset + i) * 17u + 41u);
  *count = bytes;
  return AX_OK;
}
static ax_status extra_finish(void* context, ax_u32 id) {
  struct extra_source* extra = context;
  assert(id & 0x80000000u);
  extra->finished++;
  if (extra->fail_finish) {
    extra->fail_finish = 0;
    return AX_E_IO;
  }
  return AX_OK;
}
static void small_file(struct ax_exchange* volume, const char* path, const char* value) {
  struct ax_exchange_file* file;
  ax_u32 bytes = (ax_u32)strlen(value), count = 0;
  assert(ax_exchange_file_open(volume, path,
                               AX_EXCHANGE_OPEN_CREATE | AX_EXCHANGE_OPEN_WRITE |
                                   AX_EXCHANGE_OPEN_TRUNCATE,
                               &file) == AX_OK);
  assert(ax_exchange_file_write(file, value, bytes, &count) == AX_OK && count == bytes);
  assert(ax_exchange_file_close(file) == AX_OK);
}
static void custom_receipts(struct ax_service_scope* scope, struct ax_exchange* volume,
                            ax_u32 base_receipt) {
  const char* first = "/System/Migration/Receipts/first.bin";
  const char* second = "/System/Migration/Receipts/second.bin";
  const char* first_pending = "/System/Migration/Receipts/first.bin.pending";
  const char* second_pending = "/System/Migration/Receipts/second.bin.pending";
  struct extra_source extra = {
      .items = {{0x80000002u, 37, "/System/Migration/Final/first.hpappprgm"}},
      .count = 1,
      .fail_finish = 1};
  const struct ax_environment_source source = {&extra, extra_next, extra_read, extra_finish};
  struct ax_environment_report report;
  struct ax_exchange_info info;
  assert(ax_exchange_mkdir(volume, "/System/Migration/Receipts") == AX_OK);
  small_file(volume, first_pending, "interrupted first transaction");
  small_file(volume, second_pending, "leave the other transaction untouched");
  assert(ax_environment_migrate_to(scope, &source, first, &report) == AX_E_IO);
  assert(extra.finished == 1 && ax_exchange_stat(volume, first, &info) == AX_E_NOT_FOUND);
  assert(ax_environment_verify_receipt(scope, &report) == AX_OK &&
         report.receipt_crc == base_receipt);
  assert(ax_environment_migrate_to(scope, &source, first, &report) == AX_OK && report.matched == 1);
  ax_u32 first_crc = report.receipt_crc;
  assert(ax_exchange_stat(volume, first_pending, &info) == AX_E_NOT_FOUND);
  struct ax_exchange_file* file;
  assert(ax_exchange_file_open(volume, second_pending, AX_EXCHANGE_OPEN_READ, &file) == AX_OK);
  char sentinel[40] = {0};
  ax_u32 count = 0;
  assert(ax_exchange_file_read(file, sentinel, sizeof sentinel, &count) == AX_OK);
  assert(count == strlen("leave the other transaction untouched") &&
         !strcmp(sentinel, "leave the other transaction untouched"));
  assert(ax_exchange_file_close(file) == AX_OK);
  assert(ax_environment_verify_at(scope, &source, first, &report) == AX_OK &&
         report.receipt_crc == first_crc);
  assert(ax_environment_verify_receipt_at(scope, first, extra.items[0].path, &report) == AX_OK);
  assert(ax_environment_verify_receipt_at(scope, first, "/unrelated", &report) == AX_E_IO);
  assert(ax_environment_verify_receipt_at(scope, first, "/System/Migration/Final/FIRST.hpappprgm",
                                          &report) == AX_E_IO);
  extra.items[0] =
      (struct ax_environment_item){0x80000003u, 83, "/System/Migration/Final/第二份.hpappnote"};
  assert(ax_environment_migrate_to(scope, &source, second, &report) == AX_OK);
  ax_u32 second_crc = report.receipt_crc;
  assert(first_crc != second_crc);
  assert(ax_environment_verify_receipt_at(scope, first, 0, &report) == AX_OK &&
         report.receipt_crc == first_crc);
  assert(ax_environment_verify_receipt_at(scope, second, extra.items[0].path, &report) == AX_OK &&
         report.receipt_crc == second_crc);
  assert(ax_environment_verify_receipt(scope, &report) == AX_OK &&
         report.receipt_crc == base_receipt);

  ax_u32 baseline = live;
  unsigned boundary;
  for (boundary = 1; boundary < 100; ++boundary) {
    allocation_calls = 0;
    fail_allocation_at = boundary;
    ax_status status =
        ax_environment_verify_receipt_at(scope, second, extra.items[0].path, &report);
    fail_allocation_at = 0;
    assert(live == baseline);
    if (!status)
      break;
    assert(status < 0);
    assert(ax_environment_verify_receipt_at(scope, second, extra.items[0].path, &report) == AX_OK &&
           report.receipt_crc == second_crc);
  }
  assert(boundary < 100);

  const char* invalid_receipts[] = {
      "/System/Migration/Claims/x.bin", "/system/migration/STAGING/x.bin",
      "/System/Migration/manifest",     "/System/Migration/manifest.pending",
      "/System/Migration/MANIFE~1.PEN", "/System/Migration/../result.bin",
      "/System//Migration/result.bin",  "/System/Migration/result.bin ",
      "/System/Migration/result.bin.",  "relative.bin"};
  for (unsigned i = 0; i < sizeof invalid_receipts / sizeof invalid_receipts[0]; ++i)
    assert(ax_environment_migrate_to(scope, &source, invalid_receipts[i], &report) ==
           AX_E_ARGUMENT);
  const char* invalid_targets[] = {"/System/Migration/Receipts/collision.bin",
                                   "/system/migration/receipts/COLLISION.BIN",
                                   "/System/Migration/Receipts/collision.bin.pending",
                                   "/System/Migration/Claims/x.bin",
                                   "/SYSTEM/migration/staging/x.bin",
                                   AX_ENVIRONMENT_RECEIPT,
                                   "/System/MIGRAT~1/Claims/x.bin"};
  for (unsigned i = 0; i < sizeof invalid_targets / sizeof invalid_targets[0]; ++i) {
    extra.items[0].path = invalid_targets[i];
    ax_status status = ax_environment_migrate_to(
        scope, &source, "/System/Migration/Receipts/collision.bin", &report);
    assert(status == AX_E_ARGUMENT);
  }
  assert(ax_exchange_stat(volume, "/System/Migration/Receipts/collision.bin", &info) ==
         AX_E_NOT_FOUND);
  extra.items[0].path = "/System/Migration/Receipts/Δ.BIN";
  assert(ax_environment_migrate_to(scope, &source, "/System/Migration/Receipts/δ.bin", &report) ==
         AX_E_ARGUMENT);
  assert(ax_environment_verify_receipt(scope, &report) == AX_OK &&
         report.receipt_crc == base_receipt);
  extra.items[0] =
      (struct ax_environment_item){0x80000004u, 19, "/System/Migration/Final/duplicate.hpappprgm"};
  extra.items[1] = extra.items[0];
  extra.items[1].source_id++;
  extra.count = 2;
  const char* duplicate = "/System/Migration/Receipts/duplicate.bin";
  assert(ax_environment_migrate_to(scope, &source, duplicate, &report) == AX_OK);
  assert(ax_environment_verify_receipt_at(scope, duplicate, 0, &report) == AX_OK);
  assert(ax_environment_verify_receipt_at(scope, duplicate, extra.items[0].path, &report) ==
         AX_E_IO);
  assert(ax_exchange_file_open(volume, "/System/Migration/Final/first.hpappprgm",
                               AX_EXCHANGE_OPEN_WRITE, &file) == AX_OK);
  assert(ax_exchange_file_write(file, "X", 1, &count) == AX_OK && count == 1);
  assert(ax_exchange_file_close(file) == AX_OK);
  assert(ax_environment_verify_receipt_at(scope, first, 0, &report) == AX_E_IO);
  assert(ax_environment_verify_receipt_at(scope, second, 0, &report) == AX_OK);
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
  custom_receipts(&scope, volume, receipt);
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
  puts("environment migration: bounded streaming, full-volume pause/retry, empty and UTF-8 files, "
       "idempotence, source+target revalidation, independent receipts, required-path membership, "
       "metadata collision refusal and allocation cleanup passed");
  return 0;
}
