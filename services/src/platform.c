#include "internal.h"
#include "aspex_boot.h"
#include "ax_platform.h"
#include "ax_exchange.h"
#include "ax_transfer.h"
#include "private.h"
#include "stock_storage.h"

/* Seekable FAT sources feed the AXF validator/execution loader and AXRT
 * transaction. The reader owns one handle and bounded working buffers. */
struct source {
  struct ax_exchange_file* file;
  ax_u32 bytes;
  ax_u32 position;
  /* Physical FAT cursor; separate from the loader's logical stream position.
   * A failed/short read invalidates it until a checked seek restores it. */
  ax_u32 file_position;
  int file_position_known;
  int open;
  ax_install_progress progress;
  void* progress_context;
  ax_u32 phase, reported;
};
static void report(struct source* source, ax_u32 phase, ax_u32 done, ax_u32 total) {
  if (!source->progress)
    return;
  if (phase != source->phase || !done || done == total ||
      (done > source->reported && done - source->reported >= 4096u)) {
    source->phase = phase;
    source->reported = done;
    source->progress(source->progress_context, phase, done, total);
  }
}
static int32_t read_source(void* context, uint32_t offset, void* data, uint32_t bytes) {
  struct source* source = context;
  if (offset > source->bytes || bytes > source->bytes - offset)
    return AXL_E_IO;
  {
    ax_u32 position = 0, count = 0;
    if (!source->file_position_known || source->file_position != offset) {
      source->file_position_known = 0;
      if (ax_exchange_file_seek(source->file, (int32_t)offset, AX_SEEK_SET, &position) ||
          position != offset)
        return AXL_E_IO;
    }
    source->file_position_known = 0;
    if (ax_exchange_file_read(source->file, data, bytes, &count) || count != bytes)
      return AXL_E_IO;
    source->file_position = offset + bytes;
    source->file_position_known = 1;
  }
  report(source, source->phase, offset + bytes, source->bytes);
  return (int32_t)bytes;
}
static int32_t source_open(void* context, uint32_t file, int write) {
  struct source* source = context;
  if (file || write || source->open)
    return AXL_E_IO;
  source->position = 0;
  source->open = 1;
  return 0;
}
static int32_t source_read(void* context, int32_t file, void* data, uint32_t bytes) {
  struct source* source = context;
  if (file || !source->open)
    return AXL_E_IO;
  if (bytes > source->bytes - source->position)
    bytes = source->bytes - source->position;
  int32_t result = read_source(source, source->position, data, bytes);
  if (result >= 0)
    source->position += (uint32_t)result;
  return result;
}
static int32_t source_write(void* context, int32_t file, const void* data, uint32_t bytes) {
  (void)context;
  (void)file;
  (void)data;
  (void)bytes;
  return AXL_E_IO;
}
static int32_t source_close(void* context, int32_t file) {
  struct source* source = context;
  if (file || !source->open)
    return AXL_E_IO;
  source->open = 0;
  return AXL_OK;
}
static void* source_allocate(void* context, uint32_t bytes) {
  (void)context;
  return ax_stock_io.allocate(ax_stock_io.user, bytes);
}
static void source_release(void* context, void* data) {
  (void)context;
  ax_stock_io.release(ax_stock_io.user, data);
}
static int32_t source_publish(void* context, void* data, uint32_t bytes) {
  (void)context;
  return ax_stock_io.publish(ax_stock_io.user, data, bytes);
}
static struct axl_io source_io(struct source* source) {
  const struct axl_io io = {source,         source_open,    source_read,
                            source_write,   source_close,   source_allocate,
                            source_release, source_publish, 0};
  return io;
}
static void text_copy(char output[AX_PACKAGE_NAME_BYTES], const char* text, uint32_t bytes) {
  uint32_t count = bytes;
  if (count >= AX_PACKAGE_NAME_BYTES) {
    count = AX_PACKAGE_NAME_BYTES - 1;
    while (count && ((uint8_t)text[count] & 0xC0u) == 0x80u)
      --count;
  }
  axl_copy(output, text, count);
  output[count] = 0;
}
static void describe_metadata(const struct axl_metadata* metadata,
                              struct ax_package_info* description) {
  description->minimum_abi = metadata->h.abi;
  description->minimum_core = metadata->minimum_core;
  description->required_capabilities = metadata->h.caps;
  text_copy(description->name, metadata->display_name, metadata->display_name_bytes);
  if (metadata->icon && metadata->icon_width && metadata->icon_height) {
    uint32_t width = metadata->icon_width, height = metadata->icon_height;
    uint32_t scale = width > height ? width : height;
    description->icon_width = width > 16u ? 16u : width;
    description->icon_height = height > 16u ? 16u : height;
    if (scale > 16u) {
      description->icon_width = (width * 16u) / scale;
      description->icon_height = (height * 16u) / scale;
      if (!description->icon_width)
        description->icon_width = 1;
      if (!description->icon_height)
        description->icon_height = 1;
    }
    uint32_t source_stride = (width + 7u) / 8u;
    uint32_t target_stride = (description->icon_width + 7u) / 8u;
    for (uint32_t y = 0; y < description->icon_height; ++y)
      for (uint32_t x = 0; x < description->icon_width; ++x) {
        uint32_t sx = x * width / description->icon_width;
        uint32_t sy = y * height / description->icon_height;
        if (metadata->icon[sy * source_stride + sx / 8u] & (1u << (sx & 7u)))
          description->icon[y * target_stride + x / 8u] |= (uint8_t)(1u << (x & 7u));
      }
  }
}
static int32_t inspect_app(struct source* source, struct ax_install_info* info,
                           struct ax_package_info* description) {
  const struct axl_io io = source_io(source);
  uint8_t raw[AXL_HEADER_BYTES];
  if (source->bytes < sizeof(raw))
    return AXL_E_FORMAT;
  if (read_source(source, 0, raw, sizeof(raw)) != sizeof(raw))
    return AXL_E_IO;
  if (description) {
    description->minimum_abi = axl_u32(raw + 16);
    description->minimum_core = axl_u32(raw + 24);
    description->required_capabilities = axl_u32(raw + 36);
  }
  struct axl_metadata metadata = {0};
  int32_t status = axl_validate_source(&io, 0, &ax_services, read_source, source, &metadata);
  if (status)
    return status;
  info->app_id = metadata.h.app_id;
  info->version = metadata.h.version;
  if (description)
    describe_metadata(&metadata, description);
  /* The common validator checks header, metadata, CRC and every relocation
   * with bounded reads. Showing package details does not allocate execution
   * image, BSS or stack; the installation transaction retains that check. */
  axl_metadata_free(&io, &metadata);
  return status;
}
static int32_t inspect_runtime_payload(struct source* source, uint32_t start,
                                       const struct axrt_header* parent,
                                       struct axrt_header* output) {
  struct axrt_header header;
  if (start > source->bytes || source->bytes - start < sizeof(header))
    return AX_BOOT_E_FORMAT;
  if (read_source(source, start, &header, sizeof(header)) != sizeof(header))
    return AX_BOOT_E_IO;
  if (header.magic != AXRT_MAGIC ||
      (header.format != AXRT_FORMAT && header.format != AXRT_PAIR_FORMAT) ||
      header.header_bytes != AXRT_HEADER_BYTES || header.flags ||
      header.file_bytes != (parent ? parent->reserved[0] : source->bytes) ||
      header.file_bytes > source->bytes - start ||
      (header.format == AXRT_FORMAT &&
       (header.reserved[0] || header.reserved[1] || header.reserved[2] || header.reserved[3])) ||
      (header.format == AXRT_PAIR_FORMAT &&
       (header.reserved[0] < 64 || header.reserved[2] != AXRT_SHELL_MODULE_ABI ||
        header.reserved[3])) ||
      (parent && (header.format != AXRT_FORMAT || header.module_version != parent->module_version ||
                  header.crc32 != parent->reserved[1])) ||
      header.image_bytes < 4 || (header.image_bytes & 3) || (header.bss_bytes & 3) ||
      header.image_bytes > UINT32_MAX - header.bss_bytes ||
      header.image_bytes > UINT32_MAX - AXRT_HEADER_BYTES ||
      header.reloc_count > (UINT32_MAX - AXRT_HEADER_BYTES - header.image_bytes) / 4 ||
      header.reserved[0] >
          UINT32_MAX - AXRT_HEADER_BYTES - header.image_bytes - 4 * header.reloc_count ||
      header.file_bytes !=
          AXRT_HEADER_BYTES + header.image_bytes + 4 * header.reloc_count + header.reserved[0] ||
      header.reloc_count > header.image_bytes / 4 ||
      (header.entry_offset & ~1u) >= header.image_bytes ||
      (!(header.entry_offset & 1) && (header.entry_offset & 3)))
    return AX_BOOT_E_FORMAT;
  if (header.firmware_revision != AX_TARGET_REVISION)
    return AX_BOOT_E_FIRMWARE;
  if (header.module_version < AX_BOOT_MIN_RUNTIME)
    return AX_BOOT_E_VERSION;
  uint8_t buffer[512];
  uint32_t checksum = ~0u;
  for (uint32_t offset = 0; offset < header.file_bytes;) {
    uint32_t count = header.file_bytes - offset;
    if (count > sizeof(buffer))
      count = sizeof(buffer);
    if (read_source(source, start + offset, buffer, count) != (int32_t)count)
      return AX_BOOT_E_IO;
    if (!offset)
      axl_w32(buffer + 40, 0);
    checksum = axl_crc(checksum, buffer, count);
    offset += count;
  }
  if (~checksum != header.crc32)
    return AX_BOOT_E_CRC;
  uint32_t previous = 0;
  for (uint32_t index = 0; index < header.reloc_count; ++index) {
    uint32_t site, value;
    if (read_source(source, start + AXRT_HEADER_BYTES + header.image_bytes + index * 4, &site, 4) !=
        4)
      return AX_BOOT_E_IO;
    if ((site & 3) || site > header.image_bytes - 4 || (index && site <= previous))
      return AX_BOOT_E_RELOC;
    if (read_source(source, start + AXRT_HEADER_BYTES + site, &value, 4) != 4)
      return AX_BOOT_E_IO;
    if ((value & ~1u) >= header.image_bytes + header.bss_bytes)
      return AX_BOOT_E_RELOC;
    previous = site;
  }
  if (header.format == AXRT_PAIR_FORMAT) {
    int32_t status = inspect_runtime_payload(
        source, start + AXRT_HEADER_BYTES + header.image_bytes + 4 * header.reloc_count, &header,
        0);
    if (status)
      return status;
  }
  if (output)
    *output = header;
  return AX_OK;
}
static int32_t inspect_runtime(struct source* source, struct ax_install_info* info) {
  struct axrt_header header;
  int32_t status = inspect_runtime_payload(source, 0, 0, &header);
  if (!status)
    info->version = header.module_version;
  return status;
}
static ax_status package_status(const struct ax_install_info* info) {
  if (!info->detail)
    return AX_OK;
  if (info->kind == AX_INSTALL_AXRT) {
    if (info->detail == AX_BOOT_E_MEMORY)
      return AX_E_RESOURCE;
    if (info->detail == AX_BOOT_E_IO)
      return AX_E_IO;
    if (info->detail == AX_BOOT_E_VERSION)
      return info->version >= AX_BOOT_MIN_RUNTIME ? AX_E_EXISTS : AX_E_ABI;
  } else {
    if (info->detail == AXL_E_RESOURCE || info->detail == AXL_E_EXHAUSTED)
      return AX_E_RESOURCE;
    if (info->detail == AXL_E_IO)
      return AX_E_IO;
    if (info->detail == AXL_E_ABI || info->detail == AXL_E_REVISION || info->detail == AXL_E_CAP ||
        info->detail == AXL_E_PLATFORM)
      return AX_E_ABI;
    if (info->detail == AXL_E_BUSY)
      return AX_E_BUSY;
    if (info->detail == AXL_E_CONFLICT || info->detail == AXL_E_EXISTS ||
        info->detail == AXL_E_VERSION)
      return AX_E_EXISTS;
  }
  return AX_E_TYPE;
}
static ax_status inspect_source(struct source* source, struct ax_install_info* info,
                                struct ax_package_info* description) {
  uint8_t magic[8];
  *info = (struct ax_install_info){.file_bytes = source->bytes};
  if (source->bytes < sizeof(magic))
    return AX_E_TYPE;
  if (read_source(source, 0, magic, sizeof(magic)) != sizeof(magic))
    return AX_E_IO;
  if (axl_u32(magic) == AXRT_MAGIC) {
    info->kind = AX_INSTALL_AXRT;
    info->detail = inspect_runtime(source, info);
    if (description) {
      text_copy(description->name, "Aspex Runtime", 13);
      description->minimum_bootstrap = AX_BOOT_ABI;
    }
  } else {
    info->kind = AX_INSTALL_AXF;
    info->detail = inspect_app(source, info, description);
  }
  return package_status(info);
}
static ax_status open_source(void* context, const char* path, struct source* source) {
  struct ax_service_scope* scope = ax_resource_scope(context);
  if (!scope || !path)
    return AX_E_ARGUMENT;
  *source = (struct source){0};
  struct ax_exchange* volume;
  ax_status status = ax_exchange_scope_volume(scope, &volume);
  if (!status)
    status = ax_exchange_file_open(volume, path, AX_EXCHANGE_OPEN_READ, &source->file);
  if (!status)
    source->file_position_known = 1; /* A newly opened read handle starts at zero. */
  if (!status)
    status = ax_exchange_file_size(source->file, &source->bytes);
  if (!status && source->bytes > 0x7FFFFFFFu)
    status = AX_E_RANGE;
  if (status && source->file) {
    ax_exchange_file_close(source->file);
    source->file = 0;
  }
  return status;
}
static ax_status close_source(struct source* source) {
  return ax_exchange_file_close(source->file);
}
static ax_status inspect(void* context, const char* path, struct ax_install_info* info) {
  if (!info)
    return AX_E_ARGUMENT;
  *info = (struct ax_install_info){0};
  struct source source;
  ax_status status = open_source(context, path, &source);
  if (status)
    return status;
  status = inspect_source(&source, info, 0);
  ax_status closed = close_source(&source);
  return status ? status : closed;
}
static int32_t install_runtime(struct ax_service_scope* scope, struct source* source,
                               struct ax_install_info* info) {
  if (!scope->runtime_seal)
    return AX_BOOT_E_VERSION;
  static const ax_u16 staging[] = {'A', 'X', 'R', 'T', 'S', 'T', 'G', '.', 'b', 'i', 'n', 0};
  int32_t fd = ax_stock_file_open(staging, "w");
  if (fd < 0)
    return AX_BOOT_E_IO;
  uint8_t buffer[512];
  int32_t status = AX_BOOT_OK;
  report(source, AX_INSTALL_COPYING, 0, source->bytes);
  for (uint32_t offset = 0; offset < source->bytes && !status;) {
    uint32_t count = source->bytes - offset;
    if (count > sizeof(buffer))
      count = sizeof(buffer);
    if (read_source(source, offset, buffer, count) != (int32_t)count ||
        ax_stock_file_write(fd, buffer, count) != (int32_t)count)
      status = AX_BOOT_E_IO;
    offset += count;
  }
  if (ax_stock_file_close(fd) && !status)
    status = AX_BOOT_E_IO;
  if (!status) {
    uint32_t version = 0;
    report(source, AX_INSTALL_COMMITTING, 0, 0);
    status = scope->runtime_seal(&version);
    if (!status)
      info->version = version;
  } else
    ax_stock_storage_sync();
  return status;
}
static ax_status install_progress(void* context, const char* path, struct ax_install_info* info,
                                  ax_install_progress progress, void* progress_context) {
  struct ax_service_scope* scope = ax_resource_scope(context);
  if (!scope || !info)
    return AX_E_ARGUMENT;
  *info = (struct ax_install_info){0};
  struct source source;
  ax_status status = open_source(scope, path, &source);
  if (status)
    return status;
  source.progress = progress;
  source.progress_context = progress_context;
  report(&source, AX_INSTALL_CHECKING, 0, source.bytes);
  status = inspect_source(&source, info, 0);
  if (!status) {
    if (info->kind == AX_INSTALL_AXRT) {
      info->detail = install_runtime(scope, &source, info);
      status = package_status(info);
    } else {
      /* AXFs already are applications in the primary filesystem. They have
       * no installation transaction or original Catalog projection. */
      status = AX_E_ARGUMENT;
    }
  }
  ax_status closed = close_source(&source);
  if (!status && !closed)
    report(&source, AX_INSTALL_COMPLETE, source.bytes, source.bytes);
  return status ? status : closed;
}
static ax_status install(void* context, const char* path, struct ax_install_info* info) {
  return install_progress(context, path, info, 0, 0);
}
static ax_status describe(void* context, const char* path, struct ax_package_info* output) {
  if (!output || output->size < AX_PACKAGE_V1_6_BYTES)
    return AX_E_ARGUMENT;
  uint32_t capacity = output->size;
  /* This structure is returned as a versioned byte prefix, including padding
   * on host builds. Initialize its complete representation before copying. */
  struct ax_package_info info;
  axl_zero(&info, sizeof(info));
  info.size = capacity;
  struct source source;
  ax_status status = open_source(context, path, &source);
  if (!status) {
    status = inspect_source(&source, &info.package, &info);
    ax_status closed = close_source(&source);
    if (!status)
      status = closed;
  }
  axl_copy(output, &info, capacity < sizeof(info) ? capacity : sizeof(info));
  return status;
}
ax_status ax_platform_preview(void* context, const char* path, struct ax_package_info* output) {
  if (!output || output->size < sizeof(*output))
    return AX_E_ARGUMENT;
  uint32_t capacity = output->size;
  axl_zero(output, sizeof(*output));
  output->size = capacity;
  struct source source;
  ax_status status = open_source(context, path, &source);
  if (status)
    return status;
  const struct axl_io io = source_io(&source);
  struct axl_metadata metadata = {0};
  struct ax_package_info info;
  axl_zero(&info, sizeof(info));
  info.size = capacity;
  info.package.kind = AX_INSTALL_AXF;
  info.package.file_bytes = source.bytes;
  info.package.detail =
      axl_preview_source(&io, &ax_services, read_source, &source, source.bytes, &metadata);
  status = package_status(&info.package);
  if (!status) {
    info.package.app_id = metadata.h.app_id;
    info.package.version = metadata.h.version;
    describe_metadata(&metadata, &info);
  }
  axl_metadata_free(&io, &metadata);
  ax_status closed = close_source(&source);
  if (closed)
    status = closed;
  if (!status)
    axl_copy(output, &info, sizeof(info));
  return status;
}
/* The file is closed before the caller invokes application code. Both the
 * streaming validator and the execution loader consume the original FAT file;
 * no package bank, original App object or temporary full-file copy exists. */
int32_t ax_platform_load(void* context, const char* path, const struct ax_api* api,
                         struct axl_image* image) {
  if (!image || image->allocation || image->loaded)
    return AXL_E_ARGUMENT;
  struct source source;
  ax_status status = open_source(context, path, &source);
  if (status)
    return status == AX_E_RESOURCE    ? AXL_E_RESOURCE
           : status == AX_E_NOT_FOUND ? AXL_E_NOFILE
                                      : AXL_E_IO;
  const struct axl_io io = source_io(&source);
  int32_t loaded = axl_load(&io, 0, api, image);
  ax_status closed = close_source(&source);
  if (loaded || closed) {
    axl_unload(&ax_stock_io, image);
    return loaded ? loaded : AXL_E_IO;
  }
  return AXL_OK;
}
const struct ax_storage_api ax_storage_services = {sizeof(struct ax_storage_api),
                                                   ax_storage_status,
                                                   ax_storage_create,
                                                   ax_storage_transfer,
                                                   inspect,
                                                   install,
                                                   describe,
                                                   install_progress,
                                                   ax_storage_resize,
                                                   ax_storage_original_space};
