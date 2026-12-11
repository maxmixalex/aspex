/* SPDX-License-Identifier: MIT. Real host files plus explicit fault injection.
 * This tests the SDK contract, not original firmware or physical RAM/NAND. */
#include "aspex_paged.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct fixture {
  const char* path;
  FILE* file;
  void* allocation;
  ax_u32 alloc_bytes, allocated, opened, closed, removed;
  ax_u32 read_bytes, write_bytes, max_chunk, disk_limit;
  int oom, open_error, close_error, release_error, host_owned;
  int fail_read, fail_write;
  ax_u32 read_remaining, write_remaining;
};
static void* allocate(void* context, ax_u32 bytes) {
  struct fixture* f = context;
  assert(!f->allocation);
  if (f->oom)
    return NULL;
  f->allocation = malloc(bytes);
  assert(f->allocation);
  f->alloc_bytes = bytes;
  ++f->allocated;
  return f->allocation;
}
static ax_status release(void* context, void* memory) {
  struct fixture* f = context;
  assert(f->allocation == memory);
  if (f->release_error)
    return AX_E_RESOURCE;
  free(memory);
  f->allocation = NULL;
  --f->allocated;
  return AX_OK;
}
static ax_i32 open_file(void* context) {
  struct fixture* f = context;
  assert(!f->file);
  if (f->open_error)
    return AX_E_IO;
  if (f->host_owned)
    return AX_E_BUSY;
  f->file = fopen(f->path, "w+b");
  assert(f->file);
  ++f->opened;
  return 1;
}
static ax_status close_file(void* context, ax_i32 token) {
  struct fixture* f = context;
  assert(token == 1);
  if (f->close_error || f->host_owned)
    return AX_E_BUSY;
  assert(f->file);
  assert(!fclose(f->file));
  f->file = NULL;
  ++f->closed;
  assert(!remove(f->path));
  ++f->removed;
  return AX_OK;
}
static ax_i32 read_at(void* context, ax_i32 token, ax_u32 offset, void* data, ax_u32 count) {
  struct fixture* f = context;
  assert(token == 1 && f->file);
  if (f->host_owned)
    return AX_E_BUSY;
  if (f->fail_read) {
    if (!f->read_remaining)
      return AX_E_IO;
    if (count > f->read_remaining)
      count = f->read_remaining;
  }
  if (f->max_chunk && count > f->max_chunk)
    count = f->max_chunk;
  assert(!fseek(f->file, (long)offset, SEEK_SET));
  size_t bytes = fread(data, 1, count, f->file);
  f->read_bytes += (ax_u32)bytes;
  if (f->fail_read)
    f->read_remaining -= (ax_u32)bytes;
  return ferror(f->file) ? AX_E_IO : (ax_i32)bytes;
}
static ax_i32 write_at(void* context, ax_i32 token, ax_u32 offset, const void* data, ax_u32 count) {
  struct fixture* f = context;
  assert(token == 1 && f->file);
  if (f->host_owned)
    return AX_E_BUSY;
  if (offset >= f->disk_limit)
    return AX_E_NO_SPACE;
  if (count > f->disk_limit - offset)
    count = f->disk_limit - offset;
  if (f->fail_write) {
    if (!f->write_remaining)
      return AX_E_IO;
    if (count > f->write_remaining)
      count = f->write_remaining;
  }
  if (f->max_chunk && count > f->max_chunk)
    count = f->max_chunk;
  assert(!fseek(f->file, (long)offset, SEEK_SET));
  size_t bytes = fwrite(data, 1, count, f->file);
  f->write_bytes += (ax_u32)bytes;
  if (f->fail_write)
    f->write_remaining -= (ax_u32)bytes;
  return ferror(f->file) ? AX_E_IO : (ax_i32)bytes;
}
static struct axp_backend backend(struct fixture* f) {
  return (struct axp_backend){f, allocate, release, open_file, close_file, read_at, write_at};
}
static struct axp_config config(ax_u32 logical, ax_u32 cached) {
  return (struct axp_config){sizeof(struct axp_config), logical, 512, cached, 65536};
}
static struct axp_store* create(struct fixture* f, ax_u32 logical, ax_u32 cached) {
  struct axp_store* store = NULL;
  struct axp_backend b = backend(f);
  struct axp_config c = config(logical, cached);
  assert(axp_create_with_backend(&c, &b, &store) == AX_OK && store);
  ax_u32 bytes = 0;
  assert(axp_required_ram(&c, &bytes) == AX_OK && bytes == f->alloc_bytes);
  return store;
}
static struct axp_stats stats(struct axp_store* store) {
  struct axp_stats result = {.size = sizeof(result)};
  assert(axp_get_stats(store, &result) == AX_OK);
  assert(result.allocated_ram_bytes == result.metadata_bytes + result.cache_bytes);
  return result;
}
static struct fixture fresh(const char* path) {
  return (struct fixture){.path = path, .disk_limit = 0x7fffffffu};
}
static ax_u32 random_state = 0x26951347u;
static ax_u32 random_u32(void) {
  random_state = random_state * 1664525u + 1013904223u;
  return random_state;
}

static void cross_page_random(const char* path) {
  enum { LOGICAL = 16384 + 123 };
  unsigned char reference[LOGICAL] = {0}, data[1300], result[1300];
  struct fixture f = fresh(path);
  f.max_chunk = 37; /* Every full-page I/O must handle short transfers. */
  struct axp_store* s = create(&f, LOGICAL, 3);
  ax_u32 done;
  for (unsigned step = 0; step < 1500; ++step) {
    ax_u32 count = random_u32() % sizeof(data);
    ax_u32 offset = random_u32() % (LOGICAL - count + 1);
    if (step % 3) {
      for (ax_u32 i = 0; i < count; ++i)
        data[i] = (unsigned char)random_u32();
      assert(axp_write(s, offset, data, count, &done) == AX_OK && done == count);
      // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
      memcpy(reference + offset, data, count);
    } else {
      // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
      memset(result, 0xa5, sizeof(result));
      assert(axp_read(s, offset, result, count, &done) == AX_OK && done == count);
      assert(!memcmp(result, reference + offset, count));
      if (count < sizeof(result))
        assert(result[count] == 0xa5);
    }
  }
  assert(axp_flush(s) == AX_OK);
  for (ax_u32 offset = 0; offset < LOGICAL;) {
    ax_u32 count = LOGICAL - offset;
    if (count > sizeof(result))
      count = sizeof(result);
    assert(axp_read(s, offset, result, count, &done) == AX_OK && done == count);
    assert(!memcmp(result, reference + offset, count));
    offset += count;
  }
  struct axp_stats st = stats(s);
  assert(st.evictions > 500 && st.page_reads && st.page_writes);
  assert(st.cache_bytes == 1536 && st.resident_pages <= 3 && !st.pinned_pages);
  assert(st.read_bytes == f.read_bytes && st.write_bytes == f.write_bytes);
  assert(!st.io_errors && !st.busy_errors);
  assert(axp_destroy(&s) == AX_OK && !s && !f.allocation && !f.file);
  assert(f.opened == 1 && f.closed == 1 && f.removed == 1);
}
static void pin_and_zero(const char* path) {
  struct fixture f = fresh(path);
  struct axp_store* s = create(&f, 1029, 2);
  struct axp_view a, b, stale, untouched = {0};
  assert(axp_pin(s, 7, AXP_WRITE, &a) == AX_OK && a.bytes == 505);
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(a.data, 0xa3, a.bytes);
  stale = a;
  assert(axp_pin(s, 1024, AXP_READ, &b) == AX_OK && b.bytes == 5);
  for (ax_u32 i = 0; i < b.bytes; ++i)
    assert(!((unsigned char*)b.data)[i]);
  assert(axp_pin(s, 512, AXP_READ, &untouched) == AX_E_BUSY && !untouched.data);
  assert(axp_pin(s, 7, AXP_READ, &untouched) == AX_E_BUSY);
  assert(axp_flush(s) == AX_E_BUSY);
  assert(axp_destroy(&s) == AX_E_BUSY && s);
  assert(axp_unpin(s, &a) == AX_OK && !a.data);
  assert(axp_unpin(s, &stale) == AX_E_HANDLE);
  assert(axp_unpin(s, &b) == AX_OK);
  assert(axp_pin(s, 512, AXP_READ, &a) == AX_OK);
  assert(axp_unpin(s, &a) == AX_OK);
  assert(axp_pin(s, 1024, AXP_READ, &b) == AX_OK);
  assert(axp_unpin(s, &b) == AX_OK);
  ax_u32 done = 99;
  assert(axp_read(s, 1029, NULL, 0, &done) == AX_OK && !done);
  assert(axp_read(s, 1029, NULL, 1, &done) == AX_E_RANGE && !done);
  assert(axp_read(s, 0xffffffffu, &a, 10, &done) == AX_E_RANGE && !done);
  assert(axp_write(s, 10, NULL, 1, &done) == AX_E_ARGUMENT && !done);
  assert(axp_pin(s, 1029, AXP_READ, &a) == AX_E_RANGE);
  assert(stats(s).busy_errors == 4);
  assert(axp_destroy(&s) == AX_OK);

  f = fresh(path);
  s = create(&f, 4096, 1);
  for (ax_u32 i = 0; i < 8; ++i) {
    assert(axp_pin(s, i * 512, AXP_READ, &a) == AX_OK);
    assert(axp_unpin(s, &a) == AX_OK);
  }
  assert(!f.read_bytes && !f.write_bytes && !stats(s).backed_pages);
  assert(axp_destroy(&s) == AX_OK);
}
static void failures_and_recovery(const char* path) {
  struct fixture f = fresh(path);
  struct axp_store* s = create(&f, 4096, 1);
  unsigned char pattern[512], restored[512];
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(pattern, 0xe7, sizeof(pattern));
  ax_u32 done;
  assert(axp_write(s, 0, pattern, sizeof(pattern), &done) == AX_OK);
  f.fail_write = 1;
  f.write_remaining = 123;
  struct axp_view v;
  assert(axp_pin(s, 512, AXP_READ, &v) == AX_E_IO);
  assert(stats(s).dirty_pages == 1 && !stats(s).backed_pages);
  assert(axp_read(s, 0, restored, sizeof(restored), &done) == AX_OK);
  assert(!memcmp(pattern, restored, sizeof(pattern)));
  f.fail_write = 0;
  assert(axp_pin(s, 512, AXP_READ, &v) == AX_OK);
  assert(axp_unpin(s, &v) == AX_OK);
  f.fail_read = 1;
  f.read_remaining = 71;
  assert(axp_read(s, 0, restored, sizeof(restored), &done) == AX_E_IO && !done);
  f.fail_read = 0;
  assert(axp_read(s, 0, restored, sizeof(restored), &done) == AX_OK && done == 512);
  assert(!memcmp(pattern, restored, sizeof(pattern)));
  f.host_owned = 1; /* No I/O during host ownership, even after a cache miss. */
  assert(axp_write(s, 512, pattern, 512, &done) == AX_OK);
  assert(axp_flush(s) == AX_E_BUSY);
  f.host_owned = 0;
  assert(axp_flush(s) == AX_OK);
  assert(stats(s).io_errors == 3);

  /* Full medium: copied prefix is explicit, dirty page survives failed
   * eviction, and the same object can continue once space becomes available. */
  f.disk_limit = 1024;
  unsigned char spanning[1024];
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(spanning, 0x43, sizeof(spanning));
  assert(axp_write(s, 1024, spanning, sizeof(spanning), &done) == AX_E_NO_SPACE);
  assert(done == 512 && stats(s).dirty_pages == 1);
  f.disk_limit = 4096;
  assert(axp_write(s, 1024 + done, spanning + done, 1024 - done, &done) == AX_OK);
  assert(axp_read(s, 1024, spanning, sizeof(spanning), &done) == AX_OK && done == 1024);
  for (unsigned i = 0; i < sizeof(spanning); ++i)
    assert(spanning[i] == 0x43);

  f.close_error = 1;
  assert(axp_destroy(&s) == AX_E_BUSY && s && f.allocation && f.file);
  assert(axp_pin(s, 0, AXP_READ, &v) == AX_E_BUSY);
  assert(axp_flush(s) == AX_E_BUSY);
  f.close_error = 0;
  f.release_error = 1;
  assert(axp_destroy(&s) == AX_E_RESOURCE && s && !f.file && f.closed == 1);
  f.release_error = 0;
  assert(axp_destroy(&s) == AX_OK && !s && f.closed == 1 && !f.allocation);
}
static void validation_and_oom(const char* path) {
  struct fixture f = fresh(path);
  struct axp_backend b = backend(&f);
  struct axp_config c = config(8192, 2);
  struct axp_store* s = NULL;
  ax_u32 bytes = 123;
  c.page_bytes = 511;
  assert(axp_required_ram(&c, &bytes) == AX_E_ARGUMENT && bytes == 123);
  c = config(8192, 2);
  c.ram_limit_bytes = 1;
  assert(axp_create_with_backend(&c, &b, &s) == AX_E_RESOURCE && !s && !f.opened);
  c = config(8192, 2);
  c.logical_bytes = 0xffffffffu;
  assert(axp_create_with_backend(&c, &b, &s) == AX_E_ARGUMENT && !s);
  c = config(8192, 2);
  f.oom = 1;
  assert(axp_create_with_backend(&c, &b, &s) == AX_E_RESOURCE && !s && !f.opened);
  f.oom = 0;
  f.open_error = 1;
  assert(axp_create_with_backend(&c, &b, &s) == AX_E_IO && !s && !f.allocated);
  f.release_error = 1;
  assert(axp_create_with_backend(&c, &b, &s) == AX_E_IO && s && f.allocated);
  struct axp_view view;
  assert(axp_pin(s, 0, AXP_READ, &view) == AX_E_BUSY);
  assert(axp_destroy(&s) == AX_E_RESOURCE && s && !f.file && !f.closed);
  f.release_error = 0;
  assert(axp_destroy(&s) == AX_OK && !s && !f.allocated && !f.closed);
  f.open_error = 0;
  f.host_owned = 1;
  assert(axp_create_with_backend(&c, &b, &s) == AX_E_BUSY && !s && !f.allocated);
  f.host_owned = 0;
  assert(axp_create_with_backend(&c, &b, &s) == AX_OK);
  struct axp_view v;
  assert(axp_pin(s, 0, AXP_WRITE, &v) == AX_OK);
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(v.data, 0x59, v.bytes);
  assert(axp_unpin(s, &v) == AX_OK);
  assert(axp_destroy(&s) == AX_OK && !f.write_bytes); /* Transient discard. */
}
static void compact_slots_and_partial_retry(const char* path) {
  struct fixture f = fresh(path);
  struct axp_store* s = create(&f, 1024u * 1024u + 123u, 2);
  unsigned char last[123], first[512], second[512], actual[512];
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(last, 0xa7, sizeof(last));
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(first, 0x39, sizeof(first));
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(second, 0x71, sizeof(second));
  ax_u32 done;
  assert(axp_write(s, 1024u * 1024u, last, sizeof(last), &done) == AX_OK);
  assert(axp_flush(s) == AX_OK);
  assert(!fseek(f.file, 0, SEEK_END) && ftell(f.file) == 512);
  assert(!fseek(f.file, 0, SEEK_SET) && fread(actual, 1, 512, f.file) == 512);
  assert(!memcmp(actual, last, sizeof(last)));
  for (unsigned i = sizeof(last); i < sizeof(actual); ++i)
    assert(actual[i] == 0); /* Final logical page padding never exposes junk. */

  assert(axp_write(s, 0, first, sizeof(first), &done) == AX_OK);
  f.fail_write = 1;
  f.write_remaining = 111;
  assert(axp_flush(s) == AX_E_IO);
  assert(stats(s).backed_pages == 1 && stats(s).dirty_pages == 1);
  assert(!fseek(f.file, 0, SEEK_END) && ftell(f.file) == 512 + 111);
  f.fail_write = 0;
  struct axp_view pinned, empty;
  assert(axp_pin(s, 0, AXP_READ, &pinned) == AX_OK);
  assert(axp_write(s, 512, second, sizeof(second), &done) == AX_OK);
  /* Page one commits the failed append's unassigned slot first. Page zero is
   * pinned and remains authoritative, then obtains a different slot on retry. */
  assert(axp_pin(s, 1024, AXP_READ, &empty) == AX_OK);
  assert(axp_unpin(s, &empty) == AX_OK);
  assert(axp_unpin(s, &pinned) == AX_OK);
  assert(axp_flush(s) == AX_OK && stats(s).backed_pages == 3);
  assert(!fseek(f.file, 0, SEEK_END) && ftell(f.file) == 3 * 512);
  assert(axp_read(s, 0, actual, sizeof(actual), &done) == AX_OK);
  assert(!memcmp(actual, first, sizeof(actual)));
  assert(axp_read(s, 512, actual, sizeof(actual), &done) == AX_OK);
  assert(!memcmp(actual, second, sizeof(actual)));
  assert(axp_read(s, 1024u * 1024u, actual, sizeof(last), &done) == AX_OK);
  assert(!memcmp(actual, last, sizeof(last)));
  assert(axp_destroy(&s) == AX_OK);
}

static void lazy_backstore(const char* path) {
  struct fixture f = fresh(path);
  struct axp_backend b = backend(&f);
  struct axp_config c = config(4096, 1);
  struct axp_store* s = NULL;
  ax_u32 required = 0, done = 0;
  assert(axp_required_ram(&c, &required) == AX_OK);
  assert(axp_create_lazy_with_backend(&c, &b, &s) == AX_OK && s);
  assert(f.alloc_bytes == required && !f.opened && !f.file);
  unsigned char input[512], output[512];
  for (unsigned i = 0; i < sizeof(input); ++i)
    input[i] = (unsigned char)(i * 37u);
  assert(axp_write(s, 0, input, sizeof(input), &done) == AX_OK && done == sizeof(input));
  assert(axp_read(s, 0, output, sizeof(output), &done) == AX_OK && !memcmp(input, output, 512));
  assert(!f.opened && stats(s).dirty_pages == 1 && !stats(s).backed_pages);
  struct axp_view v;
  assert(axp_pin(s, 0, AXP_READ, &v) == AX_OK);
  assert(axp_destroy(&s) == AX_E_BUSY && s && !f.opened);
  assert(axp_unpin(s, &v) == AX_OK);
  f.release_error = 1;
  assert(axp_destroy(&s) == AX_E_RESOURCE && s && !f.opened && !f.closed);
  f.release_error = 0;
  assert(axp_destroy(&s) == AX_OK && !s && !f.allocated && !f.opened && !f.closed);

  f = fresh(path);
  b = backend(&f);
  assert(axp_create_lazy_with_backend(&c, &b, &s) == AX_OK);
  assert(axp_write(s, 0, input, 512, &done) == AX_OK);
  f.host_owned = 1;
  assert(axp_write(s, 512, input, 512, &done) == AX_E_BUSY && !done);
  assert(!f.opened && stats(s).dirty_pages == 1 && !stats(s).backed_pages);
  f.host_owned = 0;
  f.open_error = 1;
  assert(axp_flush(s) == AX_E_IO && !f.opened && stats(s).io_errors == 2);
  assert(axp_read(s, 0, output, 512, &done) == AX_OK && !memcmp(input, output, 512));
  f.open_error = 0;
  f.fail_write = 1;
  f.write_remaining = 123;
  assert(axp_flush(s) == AX_E_IO && f.opened == 1 && !stats(s).backed_pages);
  assert(stats(s).dirty_pages == 1);
  f.fail_write = 0;
  f.max_chunk = 37;
  assert(axp_write(s, 512, input, 512, &done) == AX_OK && done == 512);
  assert(axp_read(s, 0, output, 512, &done) == AX_OK && !memcmp(input, output, 512));
  assert(f.opened == 1 && stats(s).backed_pages == 2 && stats(s).io_errors == 3);
  f.close_error = 1;
  assert(axp_destroy(&s) == AX_E_BUSY && s && f.file);
  f.close_error = 0;
  assert(axp_destroy(&s) == AX_OK && !s && !f.allocated && !f.file && f.closed == 1);
}

int main(int argc, char** argv) {
  assert(argc == 2);
  lazy_backstore(argv[1]);
  cross_page_random(argv[1]);
  pin_and_zero(argv[1]);
  failures_and_recovery(argv[1]);
  validation_and_oom(argv[1]);
  compact_slots_and_partial_retry(argv[1]);
  puts("paged: 1500 random file-backed operations, pins, eviction, OOM, full media, faults, "
       "cleanup PASS");
  return 0;
}
