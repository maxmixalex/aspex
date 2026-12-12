#include "ax_module_resource.h"
#include "private.h"
#include <assert.h>
#include <stdlib.h>
#include <string.h>

#define IMAGE_BYTES 5072u
#define RESOURCE_OFFSET 64u
#define RESOURCE_BYTES 5003u
static uint8_t bytes[64 + IMAGE_BYTES + 8];
static struct ax_boot_module_source parent;
static uint32_t calls, short_read;
static uint32_t allocations, releases, publishes, fail_allocate;
static uint8_t* owned;

static int32_t read_parent(void* context, uint32_t at, void* output, uint32_t count) {
  assert(context == &parent && at <= sizeof(bytes) && count <= sizeof(bytes) - at);
  if (++calls == short_read)
    return (int32_t)count - 1;
  /* The assertion above checks the complete fixed fixture source span. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(output, bytes + at, count);
  return (int32_t)count;
}
static void seal(void) {
  axl_w32(bytes + 40, 0);
  parent.crc32 = ~axl_crc(~0u, bytes, sizeof(bytes));
  axl_w32(bytes + 40, parent.crc32);
}
static void setup(void) {
  assert(!owned);
  calls = short_read = 0;
  allocations = releases = publishes = fail_allocate = 0;
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(bytes, 0, sizeof(bytes));
  const struct axrt_header header = {
      AXRT_MAGIC, AXRT_FORMAT, 64, AX_TARGET_REVISION, 0x30123, IMAGE_BYTES, 8, 0, 2, sizeof(bytes),
      0,          0,           {0}};
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(bytes, &header, sizeof(header));
  uint32_t directory[] = {0xea000007,
                          AX_MODULE_RESOURCE_MAGIC,
                          AX_MODULE_RESOURCE_BYTES,
                          AX_MODULE_RESOURCE_ABI,
                          header.module_version,
                          RESOURCE_OFFSET,
                          RESOURCE_BYTES,
                          0x12345678,
                          0};
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(bytes + 64, directory, sizeof(directory));
  for (uint32_t i = 0; i < RESOURCE_BYTES; ++i)
    bytes[64 + RESOURCE_OFFSET + i] = (uint8_t)i;
  axl_w32(bytes + 64 + 36, 40);
  axl_w32(bytes + 64 + 40, IMAGE_BYTES + 4);
  axl_w32(bytes + 64 + IMAGE_BYTES, 36);
  axl_w32(bytes + 64 + IMAGE_BYTES + 4, 40);
  parent = (struct ax_boot_module_source){
      sizeof(parent), AXRT_SHELL_MODULE_ABI, sizeof(bytes), header.module_version, 0, &parent,
      read_parent};
  seal();
}
static void* allocate(void* context, uint32_t count) {
  assert(context == &parent && !owned && count == RESOURCE_OFFSET + 8 + 7);
  if (fail_allocate)
    return 0;
  owned = malloc(count);
  assert(owned);
  ++allocations;
  return owned;
}
static void release(void* context, void* block) {
  assert(context == &parent && block == owned);
  for (uint32_t i = 0; i < RESOURCE_OFFSET + 8 + 7; ++i)
    assert(!owned[i]);
  free(owned);
  owned = 0;
  ++releases;
}
static int32_t publish(void* context, void* base, uint32_t count) {
  assert(context == &parent && base && count == RESOURCE_OFFSET);
  ++publishes;
  return 0;
}
static const struct axl_io io = {
    .user = &parent, .allocate = allocate, .release = release, .publish = publish};
int main(void) {
  struct ax_module_resource resource = {0};
  setup();
  axl_w32(bytes + 12, AX_TARGET_REVISION == AX_REV19148 ? AX_REV17818 : AX_REV19148);
  seal();
  assert(ax_module_resource_open(&parent, &resource) == AXL_E_FORMAT && !resource.parent &&
         !allocations && !publishes);
  setup();
  assert(ax_module_resource_open(&parent, &resource) == AXL_OK);
  uint32_t total_reads = calls;
  assert(resource.parent == &parent && resource.offset == 64 + RESOURCE_OFFSET);
  assert(resource.source.size == sizeof(resource.source) &&
         resource.source.version == parent.version && resource.source.bytes == RESOURCE_BYTES &&
         resource.source.crc32 == 0x12345678);
  uint8_t output[RESOURCE_BYTES];
  assert(resource.source.read(&resource, 0, output, sizeof(output)) == sizeof(output));
  for (uint32_t i = 0; i < sizeof(output); ++i)
    assert(output[i] == (uint8_t)i);
  uint32_t before = calls;
  assert(resource.source.read(&resource, RESOURCE_BYTES - 1, output, 2) == AXL_E_ARGUMENT);
  assert(resource.source.read(&resource, UINT32_MAX, output, 1) == AXL_E_ARGUMENT);
  assert(resource.source.read(&resource, 1, output, UINT32_MAX) == AXL_E_ARGUMENT);
  assert(resource.source.read(&resource, 0, 0, 1) == AXL_E_ARGUMENT);
  assert(calls == before);
  for (uint32_t failed = 1; failed <= total_reads; ++failed) {
    setup();
    short_read = failed;
    assert(ax_module_resource_open(&parent, &resource) == AXL_E_IO && !resource.parent);
  }
  /* Every malformed directory is correctly CRC-sealed. Rejection is its
   * semantic boundary, not a checksum shortcut. Old entries lack this magic. */
  const uint32_t faults[][2] = {{0, 0xe1a00000}, {1, 0},  {2, 36},          {3, 3},
                                {4, 0x30122},    {5, 32}, {5, 65},          {5, IMAGE_BYTES},
                                {5, 0xfffffff8}, {6, 64}, {6, IMAGE_BYTES}, {6, UINT32_MAX},
                                {8, 1}};
  for (uint32_t i = 0; i < sizeof(faults) / sizeof(faults[0]); ++i) {
    setup();
    axl_w32(bytes + 64 + faults[i][0] * 4, faults[i][1]);
    seal();
    assert(ax_module_resource_open(&parent, &resource) == AXL_E_FORMAT && !resource.parent);
  }
  for (uint32_t mode = 0; mode < 5; ++mode) {
    setup();
    uint32_t site = mode == 0   ? RESOURCE_OFFSET
                    : mode == 1 ? RESOURCE_OFFSET + 4
                    : mode == 2 ? 36
                    : mode == 3 ? IMAGE_BYTES
                                : 43;
    axl_w32(bytes + 64 + IMAGE_BYTES + 4, site);
    seal();
    assert(ax_module_resource_open(&parent, &resource) == AXL_E_RELOC && !resource.parent);
  }
  setup();
  axl_w32(bytes + 64 + IMAGE_BYTES, 20); /* a directory pointer may not be relocated */
  seal();
  assert(ax_module_resource_open(&parent, &resource) == AXL_E_RELOC);
  setup();
  bytes[64 + 48] ^= 1; /* corruption outside the embedded resource is covered */
  assert(ax_module_resource_open(&parent, &resource) == AXL_E_CRC && !resource.parent);
  const uint32_t corruptions[] = {64 + RESOURCE_OFFSET, 64 + 2048, 64 + 4096,
                                  64 + RESOURCE_OFFSET + RESOURCE_BYTES - 1};
  for (uint32_t i = 0; i < sizeof(corruptions) / sizeof(corruptions[0]); ++i) {
    setup();
    bytes[corruptions[i]] ^= 1;
    assert(ax_module_resource_open(&parent, &resource) == AXL_E_CRC && !resource.parent);
  }
  setup();
  bytes[64 + IMAGE_BYTES - 1] = 1; /* Even correctly sealed alignment padding must be zero. */
  seal();
  assert(ax_module_resource_open(&parent, &resource) == AXL_E_FORMAT && !resource.parent);
  setup();
  axl_w32(bytes + 28, 4); /* arbitrary old ARM entry cannot stand in for the directory */
  seal();
  assert(ax_module_resource_open(&parent, &resource) == AXL_E_FORMAT);
  setup();
  parent.version++;
  assert(ax_module_resource_open(&parent, &resource) == AXL_E_FORMAT);
  setup();
  parent.abi_version++;
  assert(ax_module_resource_open(&parent, &resource) == AXL_E_ARGUMENT);
  struct ax_module_image image = {0};
  setup();
  assert(ax_module_load_prefix(&io, &parent, &image) == AXL_OK);
  total_reads = calls;
  assert(allocations == 1 && publishes == 1 && image.image_bytes == RESOURCE_OFFSET);
  assert(axl_u32(image.base + 36) == (uint32_t)(uintptr_t)image.base + 40);
  assert(axl_u32(image.base + 40) == (uint32_t)(uintptr_t)image.base + RESOURCE_OFFSET + 4);
  for (uint32_t i = 0; i < 8; ++i)
    assert(!image.base[RESOURCE_OFFSET + i]);
  assert(ax_module_load_prefix(&io, &parent, &image) == AXL_E_BUSY);
  ax_module_unload(&io, &image);
  for (uint32_t failed = 1; failed <= total_reads; ++failed) {
    setup();
    short_read = failed;
    assert(ax_module_load_prefix(&io, &parent, &image) == AXL_E_IO);
    assert(!image.allocation && !publishes && allocations == releases);
  }
  for (uint32_t mode = 0; mode < 3; ++mode) {
    setup();
    axl_w32(bytes + 64 + 40, mode == 0   ? RESOURCE_OFFSET
                             : mode == 1 ? IMAGE_BYTES - 1
                                         : IMAGE_BYTES + 8);
    seal();
    assert(ax_module_load_prefix(&io, &parent, &image) == AXL_E_RELOC);
    assert(!image.allocation && !publishes && allocations == releases);
  }
  setup();
  axl_w32(bytes + 64, 0xea00000e); /* branch enters omitted resource */
  seal();
  assert(ax_module_load_prefix(&io, &parent, &image) == AXL_E_ENTRY && !allocations);
  setup();
  fail_allocate = 1;
  assert(ax_module_load_prefix(&io, &parent, &image) == AXL_E_RESOURCE && !allocations);
  return 0;
}
