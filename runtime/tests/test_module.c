#include "ax_module.h"
#include "private.h"
#include <assert.h>
#include <stdlib.h>
#include <string.h>

#define IMAGE_BYTES 4112u
#define BSS_BYTES 16u
/* Two complete 2 KiB relocation reads and a final three-record tail. */
#define RELOCATIONS 1027u
static uint8_t source_bytes[64 + IMAGE_BYTES + 4 * RELOCATIONS];
static uint8_t* owned;
static uint8_t* raw;
static uint32_t requests, fail_read, allocations, releases, publishes, alignment, raw_bytes;
static int fail_allocate, fail_publish;
static struct ax_boot_module_source source;

static int32_t read_source(void* context, uint32_t offset, void* output, uint32_t bytes) {
  assert(context == &source && offset <= sizeof(source_bytes) &&
         bytes <= sizeof(source_bytes) - offset);
  ++requests;
  if (requests == fail_read)
    return (int32_t)bytes - 1;
  /* The exact source span was checked above; loader supplies this output span. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(output, source_bytes + offset, bytes);
  return (int32_t)bytes;
}
static void* allocate(void* context, uint32_t bytes) {
  assert(context == &source && !owned);
  if (fail_allocate)
    return NULL;
  raw_bytes = bytes;
  owned = malloc(bytes + 32);
  assert(owned);
  /* Fill the whole allocation, including both independently checked canaries. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(owned, 0xA5, bytes + 32);
  raw = owned + alignment;
  ++allocations;
  return raw;
}
static void release(void* context, void* block) {
  assert(context == &source && owned && block == raw);
  for (uint32_t i = 0; i < alignment; ++i)
    assert(owned[i] == 0xA5);
  for (uint32_t i = 0; i < raw_bytes; ++i)
    assert(!raw[i]);
  for (uint32_t i = alignment + raw_bytes; i < raw_bytes + 32; ++i)
    assert(owned[i] == 0xA5);
  free(owned);
  owned = raw = NULL;
  ++releases;
}
static int32_t publish(void* context, void* base, uint32_t bytes) {
  assert(context == &source && owned && bytes == IMAGE_BYTES && requests == 5);
  assert(!((uintptr_t)base & 7u));
  ++publishes;
  return fail_publish ? AXL_E_IO : AXL_OK;
}
static const struct axl_io io = {
    .user = &source, .allocate = allocate, .release = release, .publish = publish};
static void seal(void) {
  axl_w32(source_bytes + 40, 0);
  source.crc32 = ~axl_crc(~0u, source_bytes, sizeof(source_bytes));
  axl_w32(source_bytes + 40, source.crc32);
}
static void setup(void) {
  assert(!owned);
  requests = fail_read = allocations = releases = publishes = alignment = raw_bytes = 0;
  fail_allocate = fail_publish = 0;
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(source_bytes, 0, sizeof(source_bytes));
  struct axrt_header header = {AXRT_MAGIC,  AXRT_FORMAT,          64,        AX_TARGET_REVISION,
                               0x3010a,     IMAGE_BYTES,          BSS_BYTES, 0,
                               RELOCATIONS, sizeof(source_bytes), 0,         0,
                               {0}};
  /* This fixed-size header is smaller than the fixture source array. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(source_bytes, &header, sizeof(header));
  for (uint32_t i = 0; i < RELOCATIONS; ++i) {
    axl_w32(source_bytes + 64 + 4 + 4 * i, IMAGE_BYTES + 1);
    axl_w32(source_bytes + 64 + IMAGE_BYTES + 4 * i, 4 + 4 * i);
  }
  source = (struct ax_boot_module_source){
      sizeof(source), AXRT_SHELL_MODULE_ABI, sizeof(source_bytes), 0x3010a, 0, &source,
      read_source};
  seal();
}
int main(void) {
  struct ax_module_image image = {0};
  setup();
  axl_w32(source_bytes + 12, AX_TARGET_REVISION == AX_REV19148 ? AX_REV17818 : AX_REV19148);
  seal();
  assert(ax_module_load(&io, &source, &image) == AXL_E_FORMAT && !allocations && !publishes);
  for (unsigned at = 0; at < 8; ++at) {
    setup();
    alignment = at;
    assert(ax_module_load(&io, &source, &image) == AXL_OK);
    assert(raw_bytes == IMAGE_BYTES + BSS_BYTES + 7 && publishes == 1);
    assert(image.image_bytes == IMAGE_BYTES);
    assert(image.entry == (uintptr_t)image.base);
    assert(ax_module_load(&io, &source, &image) == AXL_E_BUSY);
    for (uint32_t i = 0; i < RELOCATIONS; ++i)
      assert(axl_u32(image.base + 4 + 4 * i) == (uint32_t)(uintptr_t)image.base + IMAGE_BYTES + 1);
    for (uint32_t i = 0; i < BSS_BYTES; ++i)
      assert(!image.base[IMAGE_BYTES + i]);
    ax_module_unload(&io, &image);
    assert(!image.allocation && !image.base && !image.entry && !image.bytes && !image.image_bytes);
    assert(releases == 1);
  }
  for (unsigned failed = 1; failed <= 5; ++failed) {
    setup();
    fail_read = failed;
    assert(ax_module_load(&io, &source, &image) == AXL_E_IO);
    assert(!owned && !image.allocation && !image.image_bytes && !publishes &&
           allocations == releases);
  }
  setup();
  fail_allocate = 1;
  assert(ax_module_load(&io, &source, &image) == AXL_E_RESOURCE && !owned);
  setup();
  fail_publish = 1;
  assert(ax_module_load(&io, &source, &image) == AXL_E_IO && !owned && releases == 1);
  setup();
  source_bytes[64] ^= 1;
  assert(ax_module_load(&io, &source, &image) == AXL_E_CRC && !owned && !publishes);
  for (unsigned fault = 0; fault < 4; ++fault) {
    setup();
    if (fault < 2) {
      uint32_t index = fault ? 1024u : 512u;
      axl_w32(source_bytes + 64 + IMAGE_BYTES + index * 4, index * 4); /* duplicate at batch edge */
    } else if (fault == 2)
      axl_w32(source_bytes + 64 + IMAGE_BYTES + 4, IMAGE_BYTES);
    else
      axl_w32(source_bytes + 64 + 4, IMAGE_BYTES + BSS_BYTES);
    seal();
    assert(ax_module_load(&io, &source, &image) == AXL_E_RELOC && !owned && !publishes);
  }
  for (unsigned offset = 4; offset <= 16; offset += 4) {
    setup();
    source_bytes[offset] ^= 2;
    seal();
    assert(ax_module_load(&io, &source, &image) == AXL_E_FORMAT && !allocations);
  }
  return 0;
}
