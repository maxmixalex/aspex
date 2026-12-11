/* SPDX-License-Identifier: MIT
 * AXRT v1 validation follows runtime/src/module.c; ownership uses the public
 * invocation allocator and executable-memory service instead of Core internals.
 */
#include "ax_overlay.h"
#include "aspex_executable_memory_service.h"
#include "aspex_services.h"
#include <limits.h>
#include <stddef.h>
static void zero(void* pointer, ax_u32 bytes) {
  volatile unsigned char* p = pointer;
  for (ax_u32 i = 0; i < bytes; ++i)
    p[i] = 0;
}
static ax_u32 u32(const unsigned char* p) {
  return p[0] | ((ax_u32)p[1] << 8) | ((ax_u32)p[2] << 16) | ((ax_u32)p[3] << 24);
}
static void put32(unsigned char* p, ax_u32 value) {
  for (unsigned i = 0; i < 4; ++i)
    p[i] = (unsigned char)(value >> (8 * i));
}
static ax_u32 crc(ax_u32 value, const unsigned char* p, ax_u32 bytes) {
  static const ax_u32 nibble[16] = {0x00000000u, 0x1db71064u, 0x3b6e20c8u, 0x26d930acu,
                                    0x76dc4190u, 0x6b6b51f4u, 0x4db26158u, 0x5005713cu,
                                    0xedb88320u, 0xf00f9344u, 0xd6d6a3e8u, 0xcb61b38cu,
                                    0x9b64c2b0u, 0x86d3d2d4u, 0xa00ae278u, 0xbdbdf21cu};
  for (ax_u32 i = 0; i < bytes; ++i) {
    value ^= p[i];
    value = (value >> 4) ^ nibble[value & 15u];
    value = (value >> 4) ^ nibble[value & 15u];
  }
  return value;
}
static ax_status read_exact(const struct ax_api* api, ax_i32 file, void* output, ax_u32 bytes) {
  unsigned char* p = output;
  while (bytes) {
    /* The validated file extent is <= INT32_MAX and this buffer already
     * owns the complete requested span. Let the provider batch its read;
     * short transfers still advance only by their actual successful count. */
    ax_i32 count = api->file_read(api->context, file, p, bytes);
    if (count <= 0 || (ax_u32)count > bytes)
      return AX_E_IO;
    p += count;
    bytes -= (ax_u32)count;
  }
  return AX_OK;
}
ax_status ax_overlay_unload(const struct ax_api* api, struct ax_overlay* image) {
  if (!api || !image || !api->mem_free)
    return AX_E_ARGUMENT;
  if (image->active)
    return AX_E_BUSY;
  ax_status result = AX_OK;
  if (image->allocation) {
    /* A failed release retains cleanup ownership, never a callable image. */
    image->entry = 0;
    zero(image->allocation, image->allocation_bytes);
    result = api->mem_free(api->context, image->allocation);
    if (result != AX_OK)
      return result;
  }
  zero(image, sizeof(*image));
  return AX_OK;
}
ax_status ax_overlay_invoke(struct ax_overlay* image, ax_overlay_caller caller, void* context) {
  if (!image || !caller)
    return AX_E_ARGUMENT;
  if (image->active)
    return AX_E_BUSY;
  if (!image->allocation || !image->base || !image->entry || !image->image_bytes)
    return AX_E_HANDLE;
  image->active = 1;
  ax_status status = caller(context, image->entry);
  image->active = 0;
  return status;
}
ax_status ax_overlay_load(const struct ax_api* api, const char* path,
                          const struct ax_overlay_identity* wanted, struct ax_overlay* image) {
  return ax_overlay_load_detailed(api, path, wanted, image, NULL);
}
ax_status ax_overlay_load_detailed(const struct ax_api* api, const char* path,
                                   const struct ax_overlay_identity* wanted,
                                   struct ax_overlay* image, ax_u32* allocation_failed) {
  if (allocation_failed)
    *allocation_failed = 0;
  if (!api || !path || !wanted || !image)
    return AX_E_ARGUMENT;
  if (image->allocation)
    return AX_E_BUSY;
  if (api->magic != AX_API_MAGIC || api->major != 1 || api->minor < 8 ||
      api->size < AX_API_V1_8_BYTES || !api->context || !api->paths ||
      api->paths->size < offsetof(struct ax_path_api, stat) || !api->paths->open ||
      !api->file_read || !api->file_size || !api->file_close || !api->mem_alloc || !api->mem_free)
    return AX_E_UNAVAILABLE;
  struct ax_service service;
  service.size = sizeof(service);
  ax_status status = aspex_query_service(api, AX_SERVICE_EXECUTABLE_MEMORY,
                                         AX_EXECUTABLE_MEMORY_VERSION, &service);
  if (status != AX_OK)
    return status;
  if (service.id != AX_SERVICE_EXECUTABLE_MEMORY ||
      service.version != AX_EXECUTABLE_MEMORY_VERSION ||
      service.table_bytes < sizeof(struct ax_executable_memory_api) || !service.table)
    return AX_E_ABI;
  const struct ax_executable_memory_api* publication = service.table;
  if (publication->size < sizeof(*publication) ||
      publication->version != AX_EXECUTABLE_MEMORY_VERSION || !publication->publish)
    return AX_E_ABI;
  if (wanted->file_bytes < 64 || wanted->file_bytes > INT32_MAX)
    return AX_E_RANGE;
  zero(image, sizeof(*image));
  ax_u32 exhausted = 0;
  ax_i32 file = api->paths->open(api->context, path, AX_PATH_READ);
  if (file < 0)
    return file;
  unsigned char header[64], block[512];
  status = AX_E_IO;
  if (api->file_size(api->context, file) != (ax_i32)wanted->file_bytes ||
      read_exact(api, file, header, sizeof(header)) != AX_OK)
    goto close_file;
  ax_u32 loaded = u32(header + 20), bss = u32(header + 24), entry = u32(header + 28);
  ax_u32 count = u32(header + 32);
  status = AX_E_TYPE;
  if (u32(header) != 0x54525841u || u32(header + 4) != 1 || u32(header + 8) != 64 ||
      u32(header + 12) != api->firmware_revision || u32(header + 16) != wanted->version ||
      u32(header + 36) != wanted->file_bytes || u32(header + 40) != wanted->crc32 ||
      u32(header + 44) || u32(header + 48) || u32(header + 52) || u32(header + 56) ||
      u32(header + 60) || loaded < 4 || ((loaded | bss | entry) & 3u) || entry >= loaded ||
      loaded > UINT32_MAX - 64u || bss > UINT32_MAX - 7u - loaded || count > loaded / 4u ||
      count > (UINT32_MAX - 64u - loaded) / 4u || wanted->file_bytes != 64u + loaded + 4u * count)
    goto close_file;
  image->allocation_bytes = loaded + bss + 7;
  image->allocation = api->mem_alloc(api->context, image->allocation_bytes);
  if (!image->allocation) {
    exhausted = 1;
    status = AX_E_RESOURCE;
    goto close_file;
  }
  image->base = (unsigned char*)image->allocation + ((0u - (uintptr_t)image->allocation) & 7u);
  if ((uintptr_t)image->base > UINTPTR_MAX - loaded - bss) {
    status = AX_E_RANGE;
    goto close_file;
  }
  status = read_exact(api, file, image->base, loaded);
  if (status)
    goto close_file;
  put32(header + 40, 0);
  ax_u32 sum = crc(~0u, header, sizeof(header));
  sum = crc(sum, image->base, loaded);
  ax_u32 previous = 0;
  for (ax_u32 index = 0; index < count;) {
    ax_u32 entries = count - index;
    if (entries > sizeof(block) / 4)
      entries = sizeof(block) / 4;
    status = read_exact(api, file, block, entries * 4);
    if (status)
      goto close_file;
    sum = crc(sum, block, entries * 4);
    for (ax_u32 j = 0; j < entries; ++j, ++index) {
      ax_u32 site = u32(block + j * 4);
      if ((site & 3u) || site > loaded - 4 || (index && site <= previous)) {
        status = AX_E_TYPE;
        goto close_file;
      }
      ax_u32 target = u32(image->base + site);
      if ((target & ~1u) >= loaded + bss || (uintptr_t)image->base > UINT32_MAX - target) {
        status = AX_E_RANGE;
        goto close_file;
      }
      put32(image->base + site, (ax_u32)(uintptr_t)image->base + target);
      previous = site;
    }
  }
  status = ~sum == wanted->crc32 ? AX_OK : AX_E_TYPE;
close_file:
  if (api->file_close(api->context, file) != AX_OK) {
    exhausted = 0;
    status = AX_E_IO;
  }
  if (status == AX_OK) {
    zero(image->base + loaded, bss);
    status = publication->publish(service.context, image->base, loaded);
  }
  if (status != AX_OK) {
    if (image->allocation) {
      ax_status released = ax_overlay_unload(api, image);
      if (released != AX_OK)
        return released;
    } else
      zero(image, sizeof(*image));
    if (allocation_failed)
      *allocation_failed = exhausted;
    return status;
  }
  image->image_bytes = loaded;
  image->bss_bytes = bss;
  image->entry = (uintptr_t)image->base + entry;
  return AX_OK;
}
