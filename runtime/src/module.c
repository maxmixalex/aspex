#include "ax_module.h"
#include "private.h"
#if defined(ASPEX_SPLIT_MAINTENANCE)
#include "ax_module_resource.h"
#endif

/* These are the Core/Shell lifetime boundary and the exact linked-image
 * contract's entry points. Keep them callable when the session joins LTO;
 * their allocator/source interfaces must not specialize to one boot caller. */
#if defined(__GNUC__) && !defined(__clang__)
#define MODULE_BOUNDARY __attribute__((noipa))
#else
#define MODULE_BOUNDARY
#endif
MODULE_BOUNDARY void ax_module_unload(const struct axl_io* io, struct ax_module_image* image) {
  if (image->allocation) {
    axl_zero(image->allocation, image->bytes);
    io->release(io->user, image->allocation);
  }
  axl_zero(image, sizeof(*image));
}
static int32_t load(const struct axl_io* io, const struct ax_boot_module_source* source,
                    struct ax_module_image* image, uint32_t prefix) {
  if (!io || !io->allocate || !io->release || !io->publish || !source || !image ||
      source->size < sizeof(*source) || source->abi_version != AXRT_SHELL_MODULE_ABI ||
      !source->read || source->bytes < AXRT_HEADER_BYTES || source->bytes > INT32_MAX)
    return AXL_E_ARGUMENT;
  if (image->allocation)
    return AXL_E_BUSY;
  axl_zero(image, sizeof(*image));
  struct axrt_header header;
  if (source->read(source->context, 0, &header, sizeof(header)) != sizeof(header))
    return AXL_E_IO;
  if (header.magic != AXRT_MAGIC || header.format != AXRT_FORMAT ||
      header.header_bytes != AXRT_HEADER_BYTES || header.firmware_revision != AX_TARGET_REVISION ||
      header.module_version != source->version || header.crc32 != source->crc32 ||
      header.file_bytes != source->bytes || header.flags || header.reserved[0] ||
      header.reserved[1] || header.reserved[2] || header.reserved[3] || header.image_bytes < 4 ||
      ((header.image_bytes | header.bss_bytes | header.entry_offset) & 3u) ||
      header.entry_offset >= header.image_bytes ||
      header.image_bytes > UINT32_MAX - AXRT_HEADER_BYTES ||
      header.bss_bytes > UINT32_MAX - 7u - header.image_bytes ||
      header.reloc_count > header.image_bytes / 4u ||
      header.reloc_count > (UINT32_MAX - AXRT_HEADER_BYTES - header.image_bytes) / 4u ||
      header.file_bytes != AXRT_HEADER_BYTES + header.image_bytes + 4u * header.reloc_count)
    return AXL_E_FORMAT;
  uint32_t resident = prefix ? prefix : header.image_bytes;
  if (resident > header.image_bytes || resident < 4 || (resident & 3u) ||
      header.entry_offset > resident - 4u)
    return AXL_E_ENTRY;
  image->bytes = resident + header.bss_bytes + 7u;
  image->allocation = io->allocate(io->user, image->bytes);
  if (!image->allocation) {
    axl_zero(image, sizeof(*image));
    return AXL_E_RESOURCE;
  }
  image->base = (uint8_t*)image->allocation + ((0u - (uintptr_t)image->allocation) & 7u);
  int32_t status = AXL_E_IO;
  if ((uintptr_t)image->base > UINTPTR_MAX - resident - header.bss_bytes)
    goto done;
  if (source->read(source->context, AXRT_HEADER_BYTES, image->base, resident) != (int32_t)resident)
    goto done;
  axl_w32((uint8_t*)&header + 40, 0);
  uint32_t crc = axl_crc(~0u, (const uint8_t*)&header, sizeof(header));
  crc = axl_crc(crc, image->base, resident);
  uint32_t block[AX_MODULE_READ_BYTES / sizeof(uint32_t)], previous = 0;
  /* Verify the omitted resource in bounded chunks without allocating it.
   * There is no USB/quiet ownership while reading the protected bank. */
  for (uint32_t offset = resident; offset < header.image_bytes;) {
    uint32_t bytes = header.image_bytes - offset;
    if (bytes > sizeof(block))
      bytes = sizeof(block);
    if (source->read(source->context, AXRT_HEADER_BYTES + offset, block, bytes) != (int32_t)bytes)
      goto done;
    crc = axl_crc(crc, (const uint8_t*)block, bytes);
    offset += bytes;
  }
  for (uint32_t index = 0; index < header.reloc_count;) {
    uint32_t count = header.reloc_count - index;
    if (count > sizeof(block) / sizeof(block[0]))
      count = sizeof(block) / sizeof(block[0]);
    if (source->read(source->context, 64 + header.image_bytes + index * 4u, block, count * 4u) !=
        (int32_t)(count * 4u))
      goto done;
    crc = axl_crc(crc, (const uint8_t*)block, count * 4u);
    for (uint32_t i = 0; i < count; ++i, ++index) {
      uint32_t site = block[i];
      if ((site & 3u) || site > resident - 4u || (index && site <= previous)) {
        status = AXL_E_RELOC;
        goto done;
      }
      uint32_t target = axl_u32(image->base + site);
      if ((target & ~1u) >= header.image_bytes + header.bss_bytes ||
          ((target & ~1u) >= resident && (target & ~1u) < header.image_bytes)) {
        status = AXL_E_RELOC;
        goto done;
      }
      if ((target & ~1u) >= header.image_bytes)
        target -= header.image_bytes - resident;
      axl_w32(image->base + site, (uint32_t)(uintptr_t)image->base + target);
      previous = site;
    }
  }
  status = ~crc == source->crc32 ? AXL_OK : AXL_E_CRC;
  if (!status) {
    axl_zero(image->base + resident, header.bss_bytes);
    status = io->publish(io->user, image->base, resident);
  }
done:
  if (status)
    ax_module_unload(io, image);
  else {
    image->image_bytes = resident;
    image->entry = (uintptr_t)image->base + header.entry_offset;
  }
  return status;
}
MODULE_BOUNDARY int32_t ax_module_load(const struct axl_io* io,
                                       const struct ax_boot_module_source* source,
                                       struct ax_module_image* image) {
  return load(io, source, image, 0);
}
#if defined(ASPEX_SPLIT_MAINTENANCE)
MODULE_BOUNDARY int32_t ax_module_load_prefix(const struct axl_io* io,
                                              const struct ax_boot_module_source* source,
                                              struct ax_module_image* image) {
  if (!image)
    return AXL_E_ARGUMENT;
  if (image->allocation)
    return AXL_E_BUSY;
  axl_zero(image, sizeof(*image));
  struct ax_module_resource resource;
  int32_t status = ax_module_resource_open(source, &resource);
  return status ? status : load(io, source, image, resource.offset - AXRT_HEADER_BYTES);
}
#endif
