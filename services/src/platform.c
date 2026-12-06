#include "internal.h"
#include "aspex_boot.h"
#include "ax_catalog_runtime.h"
#include "ax_exchange.h"
#include "ax_transfer.h"
#include "private.h"
#include "stock_storage.h"

/* Seekable exchange sources feed the unchanged AXF validator and persistent
 * bank manager. The reader owns one FatFs handle; no whole-package copy is
 * held alongside the loader's checked image allocation. */
struct source {
  struct ax_exchange_file* file;
  const uint8_t* memory;
  const char* path;
  void* container;
  struct ax_catalog_distribution_view distribution;
  ax_u32 bytes;
  ax_u32 position;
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
  if (source->memory)
    axl_copy(data, source->memory + offset, bytes);
  else {
    ax_u32 position = 0, count = 0;
    if (ax_exchange_file_seek(source->file, (int32_t)offset, AX_SEEK_SET, &position) ||
        position != offset || ax_exchange_file_read(source->file, data, bytes, &count) ||
        count != bytes)
      return AXL_E_IO;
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
  (void)data;
  (void)bytes;
  return AXL_OK; /* Validation only: this temporary image is never invoked. */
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
    text_copy(description->name, metadata.display_name, metadata.display_name_bytes);
  /* The common validator checks header, metadata, CRC and every relocation
   * with bounded reads. Showing package details does not allocate execution
   * image, BSS or stack; the installation transaction retains that check. */
  axl_metadata_free(&io, &metadata);
  return status;
}
static int32_t inspect_runtime(struct source* source, struct ax_install_info* info) {
  struct axrt_header header;
  if (source->bytes < sizeof(header))
    return AX_BOOT_E_FORMAT;
  if (read_source(source, 0, &header, sizeof(header)) != sizeof(header))
    return AX_BOOT_E_IO;
  if (header.magic != AXRT_MAGIC || header.format != AXRT_FORMAT ||
      header.header_bytes != AXRT_HEADER_BYTES || header.file_bytes != source->bytes ||
      header.flags || header.reserved[0] || header.reserved[1] || header.reserved[2] ||
      header.reserved[3] || header.image_bytes < 4 || (header.image_bytes & 3) ||
      (header.bss_bytes & 3) || header.image_bytes > UINT32_MAX - header.bss_bytes ||
      header.image_bytes > UINT32_MAX - AXRT_HEADER_BYTES ||
      header.reloc_count > (UINT32_MAX - AXRT_HEADER_BYTES - header.image_bytes) / 4 ||
      header.file_bytes != AXRT_HEADER_BYTES + header.image_bytes + 4 * header.reloc_count ||
      header.reloc_count > header.image_bytes / 4 ||
      (header.entry_offset & ~1u) >= header.image_bytes ||
      (!(header.entry_offset & 1) && (header.entry_offset & 3)))
    return AX_BOOT_E_FORMAT;
  if (header.firmware_revision != AX_REV19148)
    return AX_BOOT_E_FIRMWARE;
  if (header.module_version < AX_BOOT_MIN_RUNTIME)
    return AX_BOOT_E_VERSION;
  uint8_t buffer[512];
  uint32_t checksum = ~0u;
  for (uint32_t offset = 0; offset < source->bytes;) {
    uint32_t count = source->bytes - offset;
    if (count > sizeof(buffer))
      count = sizeof(buffer);
    if (read_source(source, offset, buffer, count) != (int32_t)count)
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
    if (read_source(source, AXRT_HEADER_BYTES + header.image_bytes + index * 4, &site, 4) != 4)
      return AX_BOOT_E_IO;
    if ((site & 3) || site > header.image_bytes - 4 || (index && site <= previous))
      return AX_BOOT_E_RELOC;
    if (read_source(source, AXRT_HEADER_BYTES + site, &value, 4) != 4)
      return AX_BOOT_E_IO;
    if ((value & ~1u) >= header.image_bytes + header.bss_bytes)
      return AX_BOOT_E_RELOC;
    previous = site;
  }
  info->version = header.module_version;
  return AX_OK;
}
static int32_t inspect_container(struct source* source, struct ax_install_info* info,
                                 struct ax_package_info* description) {
  source->container = source_allocate(source, source->bytes);
  if (!source->container)
    return AXL_E_RESOURCE;
  for (uint32_t offset = 0; offset < source->bytes;) {
    uint32_t count = source->bytes - offset;
    if (count > 512u)
      count = 512u;
    if (read_source(source, offset, (uint8_t*)source->container + offset, count) != (int32_t)count)
      return AXL_E_IO;
    offset += count;
  }
  int32_t status = ax_catalog_inspect_distribution(&ax_stock_io, &ax_services, source->container,
                                                   source->bytes, &source->distribution);
  if (status)
    return status;
  const struct ax_catalog_distribution_view* view = &source->distribution;
  info->kind = view->wire ? AX_INSTALL_AXAPP : AX_INSTALL_HPAPP;
  info->app_id = view->header.app_id;
  info->version = view->header.version;
  if (description) {
    text_copy(description->name, view->display_name, view->display_name_bytes);
    description->minimum_bootstrap = AX_BOOT_ABI;
    description->minimum_abi = view->header.abi;
    description->required_capabilities = view->header.caps;
    if (view->package && view->package_bytes >= AXL_HEADER_BYTES)
      description->minimum_core = axl_u32(view->package + 24);
  }
  return AXL_OK;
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
  } else if (axl_u32(magic) == AX_CATALOG_TYPE || (magic[0] == 0xF7u && magic[1] == 1u)) {
    info->kind = magic[0] == 0xF7u ? AX_INSTALL_AXAPP : AX_INSTALL_HPAPP;
    info->detail = inspect_container(source, info, description);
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
  source->path = path;
  struct ax_exchange* volume;
  ax_status status = ax_exchange_scope_volume(scope, &volume);
  if (!status)
    status = ax_exchange_file_open(volume, path, AX_EXCHANGE_OPEN_READ, &source->file);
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
  if (source->container) {
    source_release(source, source->container);
    source->container = 0;
  }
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
static int32_t same_package(struct source* source, uint32_t file) {
  int32_t fd = ax_stock_io.open(ax_stock_io.user, file, 0);
  if (fd < 0)
    return AXL_E_IO;
  uint8_t first[512], second[512];
  int32_t status = AXL_OK;
  for (uint32_t offset = 0; offset < source->bytes && !status;) {
    uint32_t count = source->bytes - offset;
    if (count > sizeof(first))
      count = sizeof(first);
    if (read_source(source, offset, first, count) != (int32_t)count ||
        axl_exact(&ax_stock_io, fd, second, count))
      status = AXL_E_IO;
    else
      for (uint32_t index = 0; index < count; ++index)
        if (first[index] != second[index]) {
          status = AXL_E_EXISTS;
          break;
        }
    offset += count;
  }
  if (!status && ax_stock_io.read(ax_stock_io.user, fd, first, 1) != 0)
    status = AXL_E_EXISTS;
  if (ax_stock_io.close(ax_stock_io.user, fd) && !status)
    status = AXL_E_IO;
  return status;
}
static int32_t install_app(struct source* source, struct ax_install_info* info) {
  struct axl_record record;
  uint32_t file;
  int32_t status = axl_find(&ax_stock_io, info->app_id, &record, &file);
  if (!status && record.version >= info->version) {
    if (record.version != info->version || record.file_bytes != source->bytes)
      return AXL_E_VERSION;
    status = same_package(source, file);
    if (!status) {
      report(source, AX_INSTALL_CATALOG, 0, 0);
      int32_t catalog = ax_catalog_sync_one(&ax_stock_io, &ax_services, info->app_id);
      if (!catalog)
        catalog = ax_catalog_sync(&ax_stock_io, &ax_services);
      if (catalog)
        status = catalog;
    }
    int32_t synchronized = ax_stock_storage_sync();
    return status ? status : synchronized ? AXL_E_IO : AXL_OK;
  }
  if (status && status != AXL_E_NOTFOUND)
    return status;
  report(source, AX_INSTALL_COPYING, 0, source->bytes);
  status = axl_stage_source(&ax_stock_io, read_source, source, source->bytes);
  struct axl_receipt receipt = {0};
  if (!status) {
    report(source, AX_INSTALL_COMMITTING, 0, 0);
    status = axl_control(&ax_stock_io, &ax_services, AXL_SEAL, 0, &receipt);
  }
  if (receipt.committed) {
    report(source, AX_INSTALL_CATALOG, 0, 0);
    int32_t catalog = ax_catalog_sync_one(&ax_stock_io, &ax_services, receipt.app_id);
    if (!catalog)
      catalog = ax_catalog_sync(&ax_stock_io, &ax_services);
    if (!status && catalog)
      status = catalog;
  }
  int32_t synchronized = ax_stock_storage_sync();
  return status ? status : synchronized ? AXL_E_IO : AXL_OK;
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
static int32_t install_container(struct source* source) {
  report(source, AX_INSTALL_COMMITTING, 0, 0);
  uint16_t converted[32] = {0};
  if (!source->distribution.wire) {
    /* A typed original file has no stored Catalog name. Use its UTF-8 basename;
     * full .axapp transfers retain the original name, Note and Program. */
    const char* name = source->path;
    const char* last_dot = 0;
    uint32_t bytes = 0;
    for (const char* at = source->path; *at; ++at) {
      if (*at == '/') {
        name = at + 1;
        last_dot = 0;
      } else if (*at == '.')
        last_dot = at;
    }
    if (last_dot)
      bytes = (uint32_t)(last_dot - name);
    else
      while (name[bytes])
        ++bytes;
    if (!ax_catalog_name_utf16(converted, name, bytes))
      return AXL_E_ARGUMENT;
  }
  /* The Catalog writes and verifies a new pending original object before
   * staging its AXF, then releases this owned container before the real SEAL
   * execution allocation. It never needs a second complete body in RAM here.
   * Failure retains the exchange source and any durable pending retry marker. */
  int32_t status = ax_catalog_install_distribution(&ax_stock_io, &ax_services, &source->container,
                                                   source->bytes, converted);
  if (!status)
    report(source, AX_INSTALL_CATALOG, 0, 0);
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
    if (info->kind == AX_INSTALL_AXF)
      info->detail = install_app(&source, info);
    else if (info->kind == AX_INSTALL_AXRT)
      info->detail = install_runtime(scope, &source, info);
    else
      info->detail = install_container(&source);
    status = package_status(info);
  }
  ax_status closed = close_source(&source);
  if (!status && !closed)
    report(&source, AX_INSTALL_COMPLETE, source.bytes, source.bytes);
  return status ? status : closed;
}
static ax_status install(void* context, const char* path, struct ax_install_info* info) {
  return install_progress(context, path, info, 0, 0);
}
static ax_status describe(void* context, const char* path, struct ax_package_info* info) {
  if (!info || info->size < sizeof(*info))
    return AX_E_ARGUMENT;
  *info = (struct ax_package_info){.size = sizeof(*info)};
  struct source source;
  ax_status status = open_source(context, path, &source);
  if (status)
    return status;
  status = inspect_source(&source, &info->package, info);
  if (!status && info->package.app_id) {
    struct axl_record record;
    uint32_t file;
    if (!axl_find(&ax_stock_io, info->package.app_id, &record, &file))
      info->installed_version = record.version;
  }
  ax_status closed = close_source(&source);
  return status ? status : closed;
}
const struct ax_storage_api ax_storage_services = {sizeof(struct ax_storage_api),
                                                   ax_storage_status,
                                                   ax_storage_create,
                                                   ax_storage_transfer,
                                                   inspect,
                                                   install,
                                                   describe,
                                                   install_progress};
