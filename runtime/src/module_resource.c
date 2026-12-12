#include "ax_module_resource.h"
#include "private.h"

static int32_t read_resource(void* context, uint32_t offset, void* output, uint32_t bytes) {
  const struct ax_module_resource* resource = context;
  if (!resource || !resource->parent || !output || offset > resource->source.bytes ||
      bytes > resource->source.bytes - offset)
    return AXL_E_ARGUMENT;
  return resource->parent->read(resource->parent->context, resource->offset + offset, output,
                                bytes);
}
int32_t ax_module_resource_open(const struct ax_boot_module_source* parent,
                                struct ax_module_resource* resource) {
  if (!parent || !resource || parent->size < sizeof(*parent) ||
      parent->abi_version != AXRT_SHELL_MODULE_ABI || !parent->read ||
      parent->bytes < AXRT_HEADER_BYTES || parent->bytes > INT32_MAX)
    return AXL_E_ARGUMENT;
  *resource = (struct ax_module_resource){0};
  struct axrt_header header;
  if (parent->read(parent->context, 0, &header, sizeof(header)) != sizeof(header))
    return AXL_E_IO;
  if (header.magic != AXRT_MAGIC || header.format != AXRT_FORMAT ||
      header.header_bytes != AXRT_HEADER_BYTES || header.firmware_revision != AX_TARGET_REVISION ||
      header.module_version != parent->version || header.crc32 != parent->crc32 ||
      header.file_bytes != parent->bytes || header.flags || header.reserved[0] ||
      header.reserved[1] || header.reserved[2] || header.reserved[3] || header.entry_offset ||
      header.image_bytes < 40 || ((header.image_bytes | header.bss_bytes) & 3u) ||
      header.image_bytes > parent->bytes - AXRT_HEADER_BYTES ||
      header.bss_bytes > UINT32_MAX - 7u - header.image_bytes ||
      header.reloc_count > header.image_bytes / 4u ||
      header.reloc_count > (parent->bytes - AXRT_HEADER_BYTES - header.image_bytes) / 4u ||
      header.file_bytes != AXRT_HEADER_BYTES + header.image_bytes + header.reloc_count * 4u)
    return AXL_E_FORMAT;
  uint32_t directory[9];
  if (parent->read(parent->context, AXRT_HEADER_BYTES, directory, sizeof(directory)) !=
      sizeof(directory))
    return AXL_E_IO;
  uint32_t offset = directory[5], bytes = directory[6];
  if ((directory[0] & 0xff000000u) != 0xea000000u || directory[1] != AX_MODULE_RESOURCE_MAGIC ||
      directory[2] != AX_MODULE_RESOURCE_BYTES || directory[3] != AX_MODULE_RESOURCE_ABI ||
      directory[4] != parent->version || directory[8] || (offset & 7u) || offset < 40 ||
      offset > header.image_bytes || bytes < AXRT_HEADER_BYTES + 4u ||
      bytes > header.image_bytes - offset || header.image_bytes - offset - bytes >= 8)
    return AXL_E_FORMAT;
  int32_t branch = (int32_t)((directory[0] & 0xffffffu) << 2);
  if (branch & 0x02000000)
    branch -= 0x04000000;
  branch += 8;
  if (branch < 36 || (uint32_t)branch > offset - 4u)
    return AXL_E_ENTRY;
  /* Check all bytes, including the resource, before exposing a bounded child.
   * The original source keeps its selected bank protected for this invocation.
   * No Shell code is loaded merely to reach the cold archive/USB entry. */
  header.crc32 = 0;
  uint32_t crc = axl_crc(~0u, (const uint8_t*)&header, sizeof(header));
  uint32_t block[AX_MODULE_READ_BYTES / sizeof(uint32_t)];
  for (uint32_t at = AXRT_HEADER_BYTES; at < parent->bytes;) {
    uint32_t count = parent->bytes - at;
    if (count > sizeof(block))
      count = sizeof(block);
    if (parent->read(parent->context, at, block, count) != (int32_t)count)
      return AXL_E_IO;
    crc = axl_crc(crc, (const uint8_t*)block, count);
    at += count;
  }
  if (~crc != parent->crc32)
    return AXL_E_CRC;
  /* The directory contains integer offsets, no retained resource pointer.
   * No dynamic relocation may mutate it or the omitted tail. Prefix loading
   * also checks every target and rebases only the original BSS range. */
  uint32_t previous = 0;
  for (uint32_t index = 0; index < header.reloc_count;) {
    uint32_t count = header.reloc_count - index;
    if (count > sizeof(block) / sizeof(block[0]))
      count = sizeof(block) / sizeof(block[0]);
    if (parent->read(parent->context, AXRT_HEADER_BYTES + header.image_bytes + index * 4u, block,
                     count * 4u) != (int32_t)(count * 4u))
      return AXL_E_IO;
    for (uint32_t i = 0; i < count; ++i, ++index) {
      uint32_t site = block[i];
      if ((site & 3u) || site > header.image_bytes - 4u || (index && site <= previous) ||
          site >= offset || site < 36)
        return AXL_E_RELOC;
      previous = site;
    }
  }
  uint32_t padding = header.image_bytes - offset - bytes;
  if (padding) {
    if (parent->read(parent->context, AXRT_HEADER_BYTES + offset + bytes, block, padding) !=
        (int32_t)padding)
      return AXL_E_IO;
    for (uint32_t i = 0; i < padding; ++i)
      if (((const uint8_t*)block)[i])
        return AXL_E_FORMAT;
  }
  resource->parent = parent;
  resource->offset = AXRT_HEADER_BYTES + offset;
  resource->source = (struct ax_boot_module_source){sizeof(resource->source),
                                                    AXRT_SHELL_MODULE_ABI,
                                                    bytes,
                                                    parent->version,
                                                    directory[7],
                                                    resource,
                                                    read_resource};
  return AXL_OK;
}
