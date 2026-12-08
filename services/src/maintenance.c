#include "internal.h"
#include "aspex_boot.h"
#include "ax_platform.h"
#include "ax_exchange.h"
#include "ax_sha256.h"
#include "private.h"

/* The normal FAT source and the protected original-file source share the
 * loader's bounded read contract. Neither source grants a write interface. */
struct diagnostic_source {
  struct ax_exchange_file* fat;
  ax_i32 original;
  ax_u32 bytes, position;
  int opened;
};
static int32_t read_at(void* context, uint32_t offset, void* data, uint32_t bytes) {
  struct diagnostic_source* source = context;
  if (offset > source->bytes || bytes > source->bytes - offset)
    return AXL_E_IO;
  if (source->fat) {
    ax_u32 position = 0, count = 0;
    if (ax_exchange_file_seek(source->fat, (ax_i32)offset, AX_SEEK_SET, &position) ||
        position != offset || ax_exchange_file_read(source->fat, data, bytes, &count) ||
        count != bytes)
      return AXL_E_IO;
  } else if (source->original < 0 ||
             ax_stock_file_seek(source->original, (ax_i32)offset, AX_SEEK_SET) != 0 ||
             ax_stock_file_read(source->original, data, bytes) != (ax_i32)bytes) {
    return AXL_E_IO;
  }
  return (int32_t)bytes;
}
static int32_t opened(void* context, uint32_t file, int write) {
  struct diagnostic_source* source = context;
  if (file || write || source->opened)
    return AXL_E_IO;
  source->opened = 1;
  source->position = 0;
  return 0;
}
static int32_t reading(void* context, int32_t file, void* data, uint32_t bytes) {
  struct diagnostic_source* source = context;
  if (file || !source->opened || source->position > source->bytes)
    return AXL_E_IO;
  if (bytes > source->bytes - source->position)
    bytes = source->bytes - source->position;
  int32_t status = read_at(source, source->position, data, bytes);
  if (status >= 0)
    source->position += (uint32_t)status;
  return status;
}
static int32_t writing(void* context, int32_t file, const void* data, uint32_t bytes) {
  (void)context;
  (void)file;
  (void)data;
  (void)bytes;
  return AXL_E_IO;
}
static int32_t closed(void* context, int32_t file) {
  struct diagnostic_source* source = context;
  if (file || !source->opened)
    return AXL_E_IO;
  source->opened = 0;
  return AXL_OK;
}
static void* allocated(void* context, uint32_t bytes) {
  (void)context;
  return ax_stock_io.allocate(ax_stock_io.user, bytes);
}
static void released(void* context, void* data) {
  (void)context;
  ax_stock_io.release(ax_stock_io.user, data);
}
static int32_t published(void* context, void* data, uint32_t bytes) {
  (void)context;
  return ax_stock_io.publish(ax_stock_io.user, data, bytes);
}
static struct axl_io source_io(struct diagnostic_source* source) {
  return (struct axl_io){source,    opened,   reading,   writing, closed,
                         allocated, released, published, 0};
}
static int32_t close_source(struct diagnostic_source* source) {
  int32_t status = source->fat             ? ax_exchange_file_close(source->fat)
                   : source->original >= 0 ? ax_stock_file_close(source->original)
                                           : 0;
  source->fat = 0;
  source->original = -1;
  return status ? AXL_E_IO : AXL_OK;
}
static int32_t fingerprint(struct diagnostic_source* source, uint8_t digest[32]) {
  struct ax_sha256 hash;
  uint8_t buffer[512];
  ax_sha256_begin(&hash);
  for (uint32_t offset = 0; offset < source->bytes;) {
    uint32_t count = source->bytes - offset;
    if (count > sizeof(buffer))
      count = sizeof(buffer);
    if (read_at(source, offset, buffer, count) != (int32_t)count)
      return AXL_E_IO;
    ax_sha256_update(&hash, buffer, count);
    offset += count;
  }
  ax_sha256_end(&hash, digest);
  return AXL_OK;
}
static int diagnostic_header(const struct axl_header* header) {
  return header->app_id == AX_BOOT_MAINTENANCE_APP_ID && header->version >= 0x30000u &&
         header->entry_kind == AXL_ENTRY_GUI && !(header->caps & ~AX_PLATFORM_MAINTENANCE_CAPS);
}
static ax_status arm_status(int32_t status) {
  if (!status)
    return AX_OK;
  if (status == AX_BOOT_E_MEMORY)
    return AX_E_RESOURCE;
  if (status == AX_BOOT_E_IO)
    return AX_E_IO;
  if (status == AX_BOOT_E_VERSION)
    return AX_E_ABI;
  if (status == AX_BOOT_E_STATE)
    return AX_E_BUSY;
  return AX_E_TYPE;
}
ax_status ax_platform_arm_diagnostic(void* context, const char* path,
                                     const struct ax_boot_api* boot) {
  struct ax_service_scope* scope = ax_resource_scope(context);
  if (!scope || !path || !boot)
    return AX_E_ARGUMENT;
  if (boot->abi_version < 0x10004u || boot->bytes < offsetof(struct ax_boot_api, shell_module) ||
      !boot->maintenance_arm || !boot->maintenance_cancel)
    return AX_E_UNAVAILABLE;
  struct diagnostic_source source = {.original = -1};
  struct ax_exchange* volume;
  ax_status status = ax_exchange_scope_volume(scope, &volume);
  if (!status)
    status = ax_exchange_file_open(volume, path, AX_EXCHANGE_OPEN_READ, &source.fat);
  if (!status)
    status = ax_exchange_file_size(source.fat, &source.bytes);
  if (!status && source.bytes > 0x7fffffffu)
    status = AX_E_RANGE;
  struct axl_metadata metadata = {0};
  const struct axl_io io = source_io(&source);
  if (!status) {
    int32_t checked = axl_validate_source(&io, 0, &ax_services, read_at, &source, &metadata);
    status = checked == AXL_E_RESOURCE ? AX_E_RESOURCE
             : checked == AXL_E_IO     ? AX_E_IO
             : checked                 ? AX_E_TYPE
                                       : AX_OK;
  }
  if (!status && !diagnostic_header(&metadata.h))
    status = AX_E_CAPABILITY;
  struct ax_boot_maintenance_source staged = {
      .bytes = source.bytes, .version = metadata.h.version, .context = &source, .read = read_at};
  if (!status && fingerprint(&source, staged.sha256))
    status = AX_E_IO;
  if (!status) {
    /* A non-secret correlation token; the protected intent sequence supplies
     * transaction identity. This is not a source of cryptographic randomness. */
    for (uint32_t i = 0; i < sizeof(staged.nonce); ++i)
      staged.nonce[i] = staged.sha256[i];
    staged.nonce[0] |= 1u;
    uint32_t now = ax_services.time_now ? ax_services.time_now() : 0;
    axl_w32(staged.nonce + 12, axl_u32(staged.nonce + 12) ^ now);
    status = arm_status(boot->maintenance_arm(&staged));
  }
  axl_metadata_free(&io, &metadata);
  int32_t closed_source = close_source(&source);
  if (!status && closed_source) {
    /* A failed source close cannot leave an apparently successful handoff.
     * Cancellation is itself durable; its failure remains an I/O outcome. */
    (void)boot->maintenance_cancel();
    status = AX_E_IO;
  }
  return status;
}
int32_t ax_platform_load_diagnostic(const struct ax_boot_cold_context* cold,
                                    const struct ax_api* api, struct axl_image* image) {
  if (!cold || !api || !image || image->allocation || image->loaded || cold->helper_bank > 1 ||
      cold->helper_bytes < AXL_HEADER_BYTES || cold->helper_bytes > 0x7fffffffu)
    return AXL_E_ARGUMENT;
  const ax_u16 names[2][10] = {{'A', 'X', 'M', 'H', '0', '.', 'a', 'x', 'f', 0},
                               {'A', 'X', 'M', 'H', '1', '.', 'a', 'x', 'f', 0}};
  struct diagnostic_source source = {.original = ax_stock_file_open(names[cold->helper_bank], "r")};
  if (source.original < 0)
    return (ax_u32)source.original == 0xf030500cu ? AXL_E_NOFILE : AXL_E_IO;
  ax_i32 size = ax_stock_file_size(source.original);
  int32_t status = size < 0 ? AXL_E_IO : (ax_u32)size != cold->helper_bytes ? AXL_E_FORMAT : AXL_OK;
  source.bytes = cold->helper_bytes;
  uint8_t digest[32];
  if (!status)
    status = fingerprint(&source, digest);
  for (uint32_t i = 0; !status && i < sizeof(digest); ++i)
    if (digest[i] != cold->helper_sha256[i])
      status = AXL_E_CRC;
  const struct axl_io io = source_io(&source);
  if (!status)
    status = axl_load(&io, 0, api, image);
  if (!status && (!diagnostic_header(&image->h) || image->h.version != cold->helper_version ||
                  image->h.file_bytes != cold->helper_bytes))
    status = AXL_E_CAP;
  int32_t closed_source = close_source(&source);
  if (!status)
    status = closed_source;
  if (status)
    axl_unload(&ax_stock_io, image);
  return status;
}
