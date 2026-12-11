/* SPDX-License-Identifier: MIT */
#define _GNU_SOURCE
#include "ax_overlay.h"
#include "aspex_executable_memory_service.h"
#include <sys/mman.h>
#include <stdint.h>
#include <string.h>
#include <assert.h>
#include <stdio.h>
static unsigned char filebytes[128];
static unsigned length, position, opened, allocations, published, closed, allocation_bytes;
static int fail_alloc, fail_close, fail_publish, fail_free, fail_open, overread, unavailable;
static void* allocation;
static void put(unsigned n, uint32_t v) {
  assert(n <= sizeof(filebytes) - sizeof(v));
  /* Fixture offsets are checked above; host values are exactly four bytes. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(filebytes + n, &v, 4);
}
static uint32_t crc(void) {
  uint32_t c = ~0u;
  for (unsigned i = 0; i < length; i++) {
    c ^= filebytes[i];
    for (unsigned b = 0; b < 8; b++)
      c = (c >> 1) ^ (0xedb88320u & (0u - (c & 1u)));
  }
  return ~c;
}
static struct ax_overlay_identity identity;
static void checksum(void) {
  put(40, 0);
  identity.crc32 = crc();
  put(40, identity.crc32);
}
static void reset(void) {
  assert(!allocation && !opened);
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(filebytes, 0, sizeof(filebytes));
  length = 88;
  position = published = closed = allocations = 0;
  fail_alloc = fail_close = fail_publish = fail_free = fail_open = overread = unavailable = 0;
  put(0, 0x54525841);
  put(4, 1);
  put(8, 64);
  put(12, 19148);
  put(16, 0x30101);
  put(20, 16);
  put(24, 8);
  put(28, 0);
  put(32, 2);
  put(36, length);
  put(64, 0xe12fff1e);
  put(68, 0);
  put(72, 17);
  put(80, 4);
  put(84, 8);
  identity = (struct ax_overlay_identity){0x30101, length, 0};
  checksum();
}
static ax_i32 open_file(void* c, const char* p, ax_u32 f) {
  (void)c;
  assert(!strcmp(p, "/test") && f == AX_PATH_READ && !opened);
  if (fail_open)
    return AX_E_RESOURCE;
  opened = 1;
  return 7;
}
static ax_i32 read_file(void* c, ax_i32 f, void* p, ax_u32 n) {
  (void)c;
  assert(opened && f == 7);
  if (overread)
    return n + 1;
  if (n > 3)
    n = 3;
  if (n > length - position)
    n = length - position;
  /* The source span is bounded by the fixture file; the loader owns the target. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(p, filebytes + position, n);
  position += n;
  return n;
}
static ax_i32 size_file(void* c, ax_i32 f) {
  (void)c;
  assert(opened && f == 7);
  return length;
}
static ax_status close_file(void* c, ax_i32 f) {
  (void)c;
  assert(opened && f == 7);
  opened = 0;
  closed++;
  return fail_close ? AX_E_IO : AX_OK;
}
static void* alloc(void* c, ax_u32 n) {
  (void)c;
  assert(!allocation);
  if (fail_alloc)
    return NULL;
  assert(n < 4096);
  allocation =
      mmap(NULL, 4096, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_32BIT, -1, 0);
  assert(allocation != MAP_FAILED);
  allocation_bytes = n;
  /* Fill the complete mapped page so cleanup bounds have an independent canary. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(allocation, 0xa5, 4096);
  allocations++;
  return allocation;
}
static ax_status release(void* c, void* p) {
  (void)c;
  assert(p == allocation);
  const unsigned char* bytes = allocation;
  for (unsigned i = 0; i < allocation_bytes; ++i)
    assert(bytes[i] == 0);
  for (unsigned i = allocation_bytes; i < 4096; ++i)
    assert(bytes[i] == 0xa5);
  if (fail_free)
    return AX_E_BUSY;
  assert(munmap(allocation, 4096) == 0);
  allocation = NULL;
  return AX_OK;
}
static ax_status publish(void* c, void* p, ax_u32 n) {
  (void)c;
  assert(!opened && closed && p == allocation && n == 16);
  published++;
  return fail_publish == 2 ? AX_E_RESOURCE : fail_publish ? AX_E_IO : AX_OK;
}
static const struct ax_executable_memory_api table = {sizeof(table), 1, publish};
static ax_status query(void* c, ax_u32 id, ax_u32 v, struct ax_service* s) {
  if (unavailable)
    return AX_E_UNAVAILABLE;
  assert(id == 8 && v == 1);
  *s = (struct ax_service){sizeof(*s), id, v, 0, sizeof(table), &table, c};
  return AX_OK;
}
static const struct ax_path_api paths = {.size = sizeof(paths), .open = open_file};
static const struct ax_api api = {.magic = AX_API_MAGIC,
                                  .major = 1,
                                  .minor = 8,
                                  .size = sizeof(api),
                                  .firmware_revision = 19148,
                                  .capabilities = AX_CAP_SYSTEM_SERVICES,
                                  .context = (void*)1,
                                  .paths = &paths,
                                  .file_read = read_file,
                                  .file_size = size_file,
                                  .file_close = close_file,
                                  .mem_alloc = alloc,
                                  .mem_free = release,
                                  .query_service = query};
static unsigned invoked;
static ax_status call_phase(void* context, uintptr_t entry) {
  struct ax_overlay* image = context;
  assert(image->active && entry == image->entry && allocation == image->allocation);
  assert(ax_overlay_unload(&api, image) == AX_E_BUSY);
  assert(ax_overlay_invoke(image, call_phase, image) == AX_E_BUSY);
  assert(ax_overlay_load(&api, "/test", &identity, image) == AX_E_BUSY);
  ax_u32 exhausted = 1;
  assert(ax_overlay_load_detailed(&api, "/test", &identity, image, &exhausted) == AX_E_BUSY);
  assert(!exhausted);
  assert(*(uint32_t*)image->base == 0xe12fff1e); /* Rejected unload never wipes active code. */
  invoked++;
  return AX_E_CANCELLED; /* The phase result is preserved; the guard still retires. */
}
int main(void) {
  unsigned checks = 0;
  struct ax_overlay image = {0};
  reset();
  ax_u32 initial_exhaustion = 1;
  assert(ax_overlay_load_detailed(&api, "/test", &identity, &image, &initial_exhaustion) == AX_OK);
  assert(!initial_exhaustion);
  assert(published == 1 && !opened);
  uint32_t a, b;
  /* Successful loading established this image's complete 16-byte payload. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(&a, image.base + 4, 4);
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(&b, image.base + 8, 4);
  assert(a == (uintptr_t)image.base && b == (uintptr_t)image.base + 17);
  for (unsigned i = 16; i < 24; i++)
    assert(image.base[i] == 0);
  assert(ax_overlay_unload(&api, &image) == AX_OK && !allocation && !image.entry);
  checks++;
  const struct {
    unsigned offset;
    uint32_t value;
  } mutations[] = {{0, 0},   {4, 2},   {8, 60},          {12, 0},  {16, 0},
                   {20, 0},  {20, 15}, {20, 0xfffffffc}, {24, 3},  {24, 0xfffffff0},
                   {28, 1},  {28, 16}, {32, 5},          {36, 87}, {44, 1},
                   {48, 1},  {52, 1},  {56, 1},          {60, 1},  {80, 3},
                   {80, 16}, {84, 4},  {84, 0},          {68, 25}, {72, 24}};
  for (unsigned i = 0; i < sizeof(mutations) / sizeof(mutations[0]); i++) {
    reset();
    put(mutations[i].offset, mutations[i].value);
    checksum();
    ax_u32 exhausted = 1;
    assert(ax_overlay_load_detailed(&api, "/test", &identity, &image, &exhausted) != AX_OK);
    assert(!exhausted);
    assert(!opened && !allocation && !published && !image.entry);
    checks++;
  }
  for (unsigned i = 0; i < 8; i++) {
    reset();
    if (i == 0)
      fail_alloc = 1;
    if (i == 1)
      fail_close = 1;
    if (i == 2)
      fail_publish = 1;
    if (i == 3)
      overread = 1;
    if (i == 4)
      unavailable = 1;
    if (i == 5)
      fail_alloc = fail_close = 1;
    if (i == 6)
      fail_open = 1;
    if (i == 7)
      fail_publish = 2;
    ax_u32 exhausted = 1;
    assert(ax_overlay_load_detailed(&api, "/test", &identity, &image, &exhausted) != AX_OK);
    assert(exhausted == (i == 0));
    assert(!opened && !allocation && !image.entry);
    if (i != 2 && i != 7)
      assert(!published);
    checks++;
  }
  reset();
  fail_publish = fail_free = 1;
  ax_u32 exhausted = 1;
  assert(ax_overlay_load_detailed(&api, "/test", &identity, &image, &exhausted) == AX_E_BUSY);
  assert(!exhausted && !opened && image.allocation == allocation && !image.entry);
  fail_free = 0;
  assert(ax_overlay_unload(&api, &image) == AX_OK && !allocation);
  checks++;
  reset();
  filebytes[77] ^= 1;
  assert(ax_overlay_load(&api, "/test", &identity, &image) != AX_OK && !allocation && !published);
  checks++;
  reset();
  assert(ax_overlay_load(&api, "/test", &identity, &image) == AX_OK);
  assert(ax_overlay_invoke(&image, call_phase, &image) == AX_E_CANCELLED);
  assert(invoked == 1 && !image.active && image.entry);
  checks++;
  assert(ax_overlay_invoke(&image, call_phase, &image) == AX_E_CANCELLED);
  assert(invoked == 2 && !image.active);
  checks++;
  fail_free = 1;
  assert(ax_overlay_unload(&api, &image) == AX_E_BUSY && image.allocation == allocation);
  assert(!image.entry && !image.active);
  assert(ax_overlay_invoke(&image, call_phase, &image) == AX_E_HANDLE && invoked == 2);
  checks++;
  fail_free = 0;
  assert(ax_overlay_unload(&api, &image) == AX_OK);
  checks++;
  assert(ax_overlay_invoke(&image, call_phase, &image) == AX_E_HANDLE);
  assert(ax_overlay_invoke(NULL, call_phase, &image) == AX_E_ARGUMENT);
  assert(ax_overlay_invoke(&image, NULL, &image) == AX_E_ARGUMENT);
  checks++;
  printf("overlay checks=%u PASS\n", checks);
  return 0;
}
