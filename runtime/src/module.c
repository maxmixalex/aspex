#include "ax_module.h"
#include "private.h"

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
MODULE_BOUNDARY int32_t ax_module_load(const struct axl_io* io,
                                       const struct ax_boot_module_source* source,
                                       struct ax_module_image* image) {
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
      header.header_bytes != AXRT_HEADER_BYTES || header.firmware_revision != AX_REV19148 ||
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
  image->bytes = header.image_bytes + header.bss_bytes + 7u;
  image->allocation = io->allocate(io->user, image->bytes);
  if (!image->allocation) {
    axl_zero(image, sizeof(*image));
    return AXL_E_RESOURCE;
  }
  image->base = (uint8_t*)image->allocation + ((0u - (uintptr_t)image->allocation) & 7u);
  int32_t status = AXL_E_IO;
  if ((uintptr_t)image->base > UINTPTR_MAX - header.image_bytes - header.bss_bytes)
    goto done;
  if (source->read(source->context, AXRT_HEADER_BYTES, image->base, header.image_bytes) !=
      (int32_t)header.image_bytes)
    goto done;
  axl_w32((uint8_t*)&header + 40, 0);
  uint32_t crc = axl_crc(~0u, (const uint8_t*)&header, sizeof(header));
  crc = axl_crc(crc, image->base, header.image_bytes);
  uint32_t block[128], previous = 0;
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
      if ((site & 3u) || site > header.image_bytes - 4u || (index && site <= previous)) {
        status = AXL_E_RELOC;
        goto done;
      }
      uint32_t target = axl_u32(image->base + site);
      if ((target & ~1u) >= header.image_bytes + header.bss_bytes) {
        status = AXL_E_RELOC;
        goto done;
      }
      axl_w32(image->base + site, (uint32_t)(uintptr_t)image->base + target);
      previous = site;
    }
  }
  status = ~crc == source->crc32 ? AXL_OK : AXL_E_CRC;
  if (!status) {
    axl_zero(image->base + header.image_bytes, header.bss_bytes);
    status = io->publish(io->user, image->base, header.image_bytes);
  }
done:
  if (status)
    ax_module_unload(io, image);
  else {
    image->image_bytes = header.image_bytes;
    image->entry = (uintptr_t)image->base + header.entry_offset;
  }
  return status;
}
