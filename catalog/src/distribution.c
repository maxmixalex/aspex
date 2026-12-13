#include "ax_catalog_runtime.h"
#include "private.h"

/* Validate borrowed bytes with the real AXF parser before changing persistent
 * staging. This read-only adapter owns no file and allocates metadata only;
 * receiving or exporting a package does not need its execution stack/BSS. */
struct memory_file {
  const struct axl_io* owner;
  const uint8_t* data;
  uint32_t bytes, at;
  int open;
};
static int32_t memory_open(void* context, uint32_t file, int write) {
  struct memory_file* memory = context;
  if (file || write || memory->open)
    return AXL_E_IO;
  memory->at = 0;
  memory->open = 1;
  return 0;
}
static int32_t memory_read(void* context, int32_t file, void* data, uint32_t bytes) {
  struct memory_file* memory = context;
  if (file || !memory->open || (!data && bytes))
    return AXL_E_IO;
  uint32_t available = memory->bytes - memory->at;
  if (bytes > available)
    bytes = available;
  axl_copy(data, memory->data + memory->at, bytes);
  memory->at += bytes;
  return (int32_t)bytes;
}
static int32_t memory_source(void* context, uint32_t offset, void* data, uint32_t bytes) {
  const struct memory_file* memory = context;
  if (offset > memory->bytes || bytes > memory->bytes - offset || (!data && bytes))
    return AXL_E_IO;
  axl_copy(data, memory->data + offset, bytes);
  return (int32_t)bytes;
}
static int32_t memory_write(void* context, int32_t file, const void* data, uint32_t bytes) {
  (void)context;
  (void)file;
  (void)data;
  (void)bytes;
  return AXL_E_IO;
}
static int32_t memory_close(void* context, int32_t file) {
  struct memory_file* memory = context;
  if (file || !memory->open)
    return AXL_E_IO;
  memory->open = 0;
  return AXL_OK;
}
static void* memory_allocate(void* context, uint32_t bytes) {
  const struct axl_io* owner = ((struct memory_file*)context)->owner;
  return owner->allocate(owner->user, bytes);
}
static void memory_release(void* context, void* allocation) {
  const struct axl_io* owner = ((struct memory_file*)context)->owner;
  owner->release(owner->user, allocation);
}
static int32_t memory_publish(void* context, void* data, uint32_t bytes) {
  (void)context;
  (void)data;
  (void)bytes;
  return AXL_OK;
}
static int equal(const uint8_t* first, const uint8_t* second, uint32_t bytes) {
  while (bytes--)
    if (*first++ != *second++)
      return 0;
  return 1;
}
static int32_t same_package(const struct axl_io* io, uint32_t file, const uint8_t* expected,
                            uint32_t bytes) {
  int32_t handle = io->open(io->user, file, 0);
  if (handle < 0)
    return AXL_E_IO;
  uint8_t buffer[512];
  int32_t status = AXL_OK;
  uint32_t at = 0;
  while (at < bytes) {
    uint32_t count = bytes - at;
    if (count > sizeof(buffer))
      count = sizeof(buffer);
    status = axl_exact(io, handle, buffer, count);
    if (status)
      break;
    if (!equal(buffer, expected + at, count)) {
      status = AXL_E_CONFLICT;
      break;
    }
    at += count;
  }
  if (!status) {
    int32_t tail = io->read(io->user, handle, buffer, 1);
    status = tail < 0 ? AXL_E_IO : tail ? AXL_E_CONFLICT : AXL_OK;
  }
  if (io->close(io->user, handle))
    status = AXL_E_IO;
  return status;
}
static int metadata_matches(const uint8_t* metadata, uint32_t metadata_bytes,
                            const uint8_t* package, uint32_t package_bytes) {
  /* Both streams have already passed their structural parser. Compare every
   * package field, including unknown optional TLVs; the workspace may add
   * only its private files and the one distribution record. */
  uint32_t at = 0, copied = 0;
  while (at < metadata_bytes) {
    uint32_t type = axl_u16(metadata + at), count = axl_u32(metadata + at + 4);
    uint32_t total = 8u + ((count + 3u) & ~3u);
    if (type != AX_CATALOG_WORKSPACE_TLV && type != AX_CATALOG_DISTRIBUTION_TLV) {
      if (total > package_bytes - copied || !equal(metadata + at, package + copied, total))
        return 0;
      copied += total;
    }
    at += total;
  }
  return copied == package_bytes;
}
static int32_t validate_package(const struct axl_io* io, const struct ax_api* api,
                                const struct ax_catalog_body* body, const uint8_t* fields,
                                const uint8_t* payload, uint32_t bytes, struct axl_header* header) {
  struct memory_file memory = {io, payload, bytes, 0, 0};
  const struct axl_io readonly = {&memory,        memory_open,    memory_read,
                                  memory_write,   memory_close,   memory_allocate,
                                  memory_release, memory_publish, 0};
  struct axl_metadata metadata = {0};
  int32_t status = axl_validate_source(&readonly, 0, api, memory_source, &memory, &metadata);
  if (status)
    return status;
  *header = metadata.h;
  axl_metadata_free(&readonly, &metadata);
  if (header->file_bytes != bytes || header->app_id != body->app_id ||
      header->version != body->app_version || header->entry_kind != AXL_ENTRY_GUI ||
      body->entry_kind != AX_CATALOG_GUI ||
      !metadata_matches(fields, body->metadata_bytes, payload + AXL_HEADER_BYTES,
                        header->metadata_bytes))
    return AXL_E_CONFLICT;
  return AXL_OK;
}

static void release_container(const struct axl_io* io, void** owned) {
  if (owned && *owned) {
    io->release(io->user, *owned);
    *owned = 0;
  }
}
static int32_t commit_package(const struct axl_io* io, const struct ax_api* api,
                              const struct axl_header* header, const uint8_t* payload,
                              uint32_t bytes, void** owned) {
  struct axl_record installed = {0};
  uint32_t file = 0;
  int32_t status = axl_find(io, header->app_id, &installed, &file);
  if (status && status != AXL_E_NOTFOUND)
    return status;
  if (!status && installed.version >= header->version) {
    if (installed.version == header->version) {
      if (installed.content_crc != header->crc || installed.file_bytes != bytes)
        return AXL_E_CONFLICT;
      /* CRC equality alone must never authorize removing the only copy. */
      status = same_package(io, file, payload, bytes);
      if (!status)
        release_container(io, owned);
    } else {
      /* A shared, newer installation wins. Validate its actual image, ABI and
       * journal identity before removing the incoming older executable. */
      struct axl_image image = {0};
      release_container(io, owned);
      status = axl_load(io, file, api, &image);
      if (!status &&
          (image.h.app_id != installed.app_id || image.h.version != installed.version ||
           image.h.crc != installed.content_crc || image.h.file_bytes != installed.file_bytes))
        status = AXL_E_CONFLICT;
      axl_unload(io, &image);
    }
    if (status)
      return status;
  } else {
    struct axl_receipt receipt;
    status = axl_control(io, api, AXL_BEGIN, 0, &receipt);
    if (!status)
      status = axl_put_bytes(io, 0, payload, bytes);
    /* Only Files' owned transport can be released. Its source file remains
     * available, and a new pending original App was already verified/synced.
     * START bodies and F7 buffers retain their existing original ownership.
     * Real SEAL still allocates and validates image/BSS/stack. */
    if (!status) {
      release_container(io, owned);
      status = axl_control(io, api, AXL_SEAL, 0, &receipt);
    }
    if (status)
      return status;
    if (!receipt.committed || receipt.app_id != header->app_id ||
        receipt.version != header->version)
      return AXL_E_CONFLICT;
  }
  /* SEAL first persists the inactive code bank and then publishes its journal.
   * Make that journal durable before stripping this transport's executable. */
  if (io->sync && io->sync(io->user))
    return AXL_E_IO;
  return AXL_OK;
}
static int32_t reconcile_package(const struct axl_io* io, const struct ax_api* api,
                                 struct ax_stock_app* app, uint32_t id) {
  /* Pending bodies are deliberately skipped by ordinary reconciliation. Keep
   * the retry marker until every installed alias and its storage barrier have
   * succeeded, then publish the selected body's metadata and deduplication as
   * one verified original-filesystem operation. */
  int32_t status = ax_catalog_sync_one(io, api, id);
  if (!status && io->sync && io->sync(io->user))
    status = AXL_E_IO;
  if (status)
    return status;
  struct axl_record installed;
  uint32_t file;
  status = axl_find(io, id, &installed, &file);
  if (status)
    return status;
  struct axl_metadata metadata = {0};
  status = axl_metadata_read(io, api, id, &metadata);
  if (status)
    return status;
  const struct ax_catalog_info info = {id,
                                       installed.version,
                                       installed.state == AXL_RECORD_ACTIVE ? AX_CATALOG_ENABLED
                                                                            : 0,
                                       metadata.h.entry_kind,
                                       metadata.display_name,
                                       metadata.display_name_bytes,
                                       metadata.encoded,
                                       metadata.encoded_bytes};
  status = ax_catalog_loader_status(ax_catalog_distribution_resolved(app, &info));
  axl_metadata_free(io, &metadata);
  return status;
}
int32_t ax_catalog_prepare_launch(const struct axl_io* io, const struct ax_api* api,
                                  struct ax_stock_app* app) {
  if (!axl_io_valid(io) || !api || !app)
    return AXL_E_ARGUMENT;
  const uint8_t* payload;
  uint32_t bytes;
  int32_t status = ax_catalog_distribution(app, &payload, &bytes);
  if (status < 0)
    return AXL_E_FORMAT;
  if (!status) {
    /* A same-name receive can have committed code before a catalog failure.
     * Ordinary START is also a repair path for a resolved receiving object. */
    uint32_t id = ax_catalog_workspace_id(app), file;
    struct axl_record record;
    status = axl_find(io, id, &record, &file);
    if (status)
      return status;
    status = ax_catalog_sync_one(io, api, id);
    if (!status && io->sync && io->sync(io->user))
      status = AXL_E_IO;
    return status;
  }
  struct axl_header header;
  status = validate_package(io, api, app->meta.body, (const uint8_t*)(app->meta.body + 1), payload,
                            bytes, &header);
  if (!status)
    status = commit_package(io, api, &header, payload, bytes, 0);
  if (!status)
    status = reconcile_package(io, api, app, header.app_id);
  return status;
}

int32_t ax_catalog_receive_distribution(const struct axl_io* io, const struct ax_api* api,
                                        struct ax_stock_app* existing, const void* typed_body,
                                        uint32_t typed_bytes) {
  if (!axl_io_valid(io) || !api || !typed_body ||
      typed_bytes < 28u + sizeof(struct ax_catalog_body) || typed_bytes > INT32_MAX)
    return AXL_E_ARGUMENT;
  const uint8_t* typed = typed_body;
  uint32_t body_bytes = typed_bytes - 28u;
  if (axl_u32(typed) != AX_CATALOG_TYPE || axl_u32(typed + 4) != AX_CATALOG_SCHEMA ||
      axl_u32(typed + 24) != body_bytes)
    return AXL_E_FORMAT;
  /* The borrowed F7 body can start on any byte boundary. Only its fixed
   * header is copied to aligned stack storage; TLVs remain bounded bytes. */
  struct ax_catalog_body body;
  const uint8_t* payload;
  uint32_t bytes;
  int32_t status = ax_catalog_parse_distribution(typed + 28u, body_bytes, &body, &payload, &bytes);
  if (status < 0)
    return AXL_E_FORMAT;
  if (!status) {
    /* Legacy workspace-only exports retain their original import semantics.
     * They can create a new name but cannot replace an existing workspace. */
    return existing ? AXL_E_CONFLICT : AXL_OK;
  }
  struct axl_header header;
  status = validate_package(io, api, &body, typed + 28u + sizeof(body), payload, bytes, &header);
  if (status || !existing)
    return status;
  if (ax_catalog_workspace_id(existing) != header.app_id)
    return AXL_E_CONFLICT;
  status = commit_package(io, api, &header, payload, bytes, 0);
  if (!status)
    status = reconcile_package(io, api, existing, header.app_id);
  return status;
}

static uint32_t read_big_endian(const uint8_t* data) {
  return ((uint32_t)data[0] << 24) | ((uint32_t)data[1] << 16) | ((uint32_t)data[2] << 8) | data[3];
}
static int transfer_section(const uint8_t* data, uint32_t bytes, uint32_t* cursor,
                            const uint8_t** section, uint32_t* count) {
  if (*cursor > bytes || bytes - *cursor < 4u)
    return 0;
  *count = read_big_endian(data + *cursor);
  *cursor += 4u;
  if (*count > bytes - *cursor)
    return 0;
  *section = data + *cursor;
  *cursor += *count;
  return 1;
}
static int utf16_valid(const uint8_t* data, uint32_t bytes, int zero_allowed) {
  if (bytes & 1u)
    return 0;
  uint32_t high = 0;
  for (uint32_t i = 0; i < bytes; i += 2u) {
    uint32_t unit = axl_u16(data + i);
    if ((!unit && !zero_allowed) || (high && (unit < 0xDC00u || unit > 0xDFFFu)) ||
        (!high && unit >= 0xDC00u && unit <= 0xDFFFu))
      return 0;
    high = unit >= 0xD800u && unit <= 0xDBFFu;
  }
  return !high;
}
int32_t ax_catalog_inspect_distribution(const struct axl_io* io, const struct ax_api* api,
                                        const void* source, uint32_t bytes,
                                        struct ax_catalog_distribution_view* view) {
  if (!view)
    return AXL_E_ARGUMENT;
  *view = (struct ax_catalog_distribution_view){0};
  if (!axl_io_valid(io) || !api || !source || bytes < 28u + sizeof(struct ax_catalog_body) ||
      bytes > INT32_MAX)
    return AXL_E_ARGUMENT;
  const uint8_t* data = source;
  view->typed = data;
  view->typed_bytes = bytes;
  if (data[0] == 0xF7u) {
    if (data[1] != 1u || read_big_endian(data + 2) != bytes - 6u || data[6] != 2u || data[8] ||
        !data[7] || data[7] > AX_CATALOG_NAME_UNITS * 2u || (data[7] & 1u) ||
        data[7] > bytes - 10u || !utf16_valid(data + 10u, data[7], 0))
      return AXL_E_FORMAT;
    for (uint32_t i = 0; i < data[7] / 2u; ++i)
      view->name[i] = (uint16_t)axl_u16(data + 10u + 2u * i);
    if (!ax_catalog_name_valid(view->name))
      return AXL_E_FORMAT;
    uint32_t cursor = 10u + data[7];
    if (!transfer_section(data, bytes, &cursor, &view->typed, &view->typed_bytes) ||
        !transfer_section(data, bytes, &cursor, &view->parts.note, &view->parts.note_bytes) ||
        !transfer_section(data, bytes, &cursor, &view->parts.program, &view->parts.program_bytes) ||
        cursor != bytes || !utf16_valid(view->parts.note, view->parts.note_bytes, 1) ||
        !utf16_valid(view->parts.program, view->parts.program_bytes, 0))
      return AXL_E_FORMAT;
    view->wire = 1;
  }
  const uint8_t* typed = view->typed;
  if (view->typed_bytes < 28u + sizeof(struct ax_catalog_body) ||
      axl_u32(typed) != AX_CATALOG_TYPE || axl_u32(typed + 4) != AX_CATALOG_SCHEMA ||
      axl_u32(typed + 24) != view->typed_bytes - 28u)
    return AXL_E_FORMAT;
  uint32_t body_bytes = view->typed_bytes - 28u;
  struct ax_catalog_body body;
  const uint8_t* payload;
  uint32_t count;
  int32_t status = ax_catalog_parse_distribution(typed + 28u, body_bytes, &body, &payload, &count);
  if (status != 1)
    status = AXL_E_FORMAT;
  else {
    status =
        validate_package(io, api, &body, typed + 28u + sizeof(body), payload, count, &view->header);
    if (!status) {
      view->package = payload;
      view->package_bytes = count;
      const uint8_t* metadata = view->package + AXL_HEADER_BYTES;
      for (uint32_t at = 0; at < view->header.metadata_bytes;) {
        uint32_t size = axl_u32(metadata + at + 4u);
        if (axl_u16(metadata + at) == 1u) {
          view->display_name = (const char*)metadata + at + 8u;
          view->display_name_bytes = size;
          break;
        }
        at += 8u + ((size + 3u) & ~3u);
      }
    }
  }
  if (status)
    *view = (struct ax_catalog_distribution_view){0};
  return status;
}
static int32_t create_distribution(const uint16_t* name,
                                   const struct ax_catalog_distribution_view* view) {
  uint32_t body_bytes = view->typed_bytes - 28u;
  struct ax_catalog_body body;
  axl_copy(&body, view->typed + 28u, sizeof(body));
  const struct ax_stock_app_meta settings = {.angle = axl_u32(view->typed + 8u),
                                             .format = axl_u32(view->typed + 12u),
                                             .digits = axl_u32(view->typed + 16u),
                                             .complex_mode = axl_u32(view->typed + 20u)};
  const struct ax_catalog_info info = {body.app_id,
                                       body.app_version,
                                       body.state,
                                       body.entry_kind,
                                       view->display_name,
                                       view->display_name_bytes,
                                       view->package + AXL_HEADER_BYTES,
                                       view->header.metadata_bytes};
  return ax_catalog_loader_status(ax_catalog_create_distribution_bytes(
      name, view->typed + 28u, body_bytes, &settings, &info, view->wire ? &view->parts : 0));
}
static int32_t import_distribution(const struct axl_io* io, const struct ax_api* api,
                                   const uint16_t* name,
                                   const struct ax_catalog_distribution_view* view) {
  if (!ax_catalog_name_valid(name))
    return AXL_E_ARGUMENT;
  struct ax_stock_app* existing = ax_catalog_find_name(name);
  if (!existing)
    return create_distribution(name, view);
  if (ax_catalog_stock_id(existing) != view->header.app_id)
    return AXL_E_CONFLICT;
  int32_t status = commit_package(io, api, &view->header, view->package, view->package_bytes, 0);
  return status ? status : reconcile_package(io, api, existing, view->header.app_id);
}
int32_t ax_catalog_import_typed(const struct axl_io* io, const struct ax_api* api,
                                const uint16_t* name, const void* typed, uint32_t bytes) {
  struct ax_catalog_distribution_view view;
  int32_t status = ax_catalog_inspect_distribution(io, api, typed, bytes, &view);
  return status ? status : view.wire ? AXL_E_FORMAT : import_distribution(io, api, name, &view);
}
int32_t ax_catalog_import_message(const struct axl_io* io, const struct ax_api* api,
                                  const void* message, uint32_t bytes) {
  struct ax_catalog_distribution_view view;
  int32_t status = ax_catalog_inspect_distribution(io, api, message, bytes, &view);
  return status       ? status
         : !view.wire ? AXL_E_FORMAT
                      : import_distribution(io, api, view.name, &view);
}
int32_t ax_catalog_install_distribution(const struct axl_io* io, const struct ax_api* api,
                                        void** container, uint32_t bytes,
                                        const uint16_t* typed_name) {
  if (!container || !*container)
    return AXL_E_ARGUMENT;
  struct ax_catalog_distribution_view view;
  int32_t status = ax_catalog_inspect_distribution(io, api, *container, bytes, &view);
  if (status)
    return status;
  const uint16_t* name = view.wire ? view.name : typed_name;
  if (!ax_catalog_name_valid(name))
    return AXL_E_ARGUMENT;
  struct ax_stock_app* app = ax_catalog_find_name(name);
  if (app && ax_catalog_stock_id(app) != view.header.app_id)
    return AXL_E_CONFLICT;
  if (!app) {
    status = create_distribution(name, &view);
    if (status)
      return status;
    app = ax_catalog_find_name(name);
    if (!app)
      return AXL_E_NOTFOUND;
  }
  status = commit_package(io, api, &view.header, view.package, view.package_bytes, container);
  if (!status)
    status = reconcile_package(io, api, app, view.header.app_id);
  /* A pre-SEAL failure may still own the transport. Files retains its source
   * file; any newly registered clean/lazy App also owns a durable full copy. */
  release_container(io, container);
  return status;
}

static void big_endian(uint8_t* output, uint32_t value) {
  for (uint32_t i = 0; i < 4; ++i)
    output[i] = (uint8_t)(value >> (24u - 8u * i));
}
int32_t ax_catalog_export_message(const struct axl_io* io, const struct ax_api* api,
                                  struct ax_stock_app* app, void** output, uint32_t* bytes) {
  if (!output || !bytes)
    return AXL_E_ARGUMENT;
  *output = 0;
  *bytes = 0;
  if (!axl_io_valid(io) || !api || !app)
    return AXL_E_ARGUMENT;
  const uint8_t* package;
  uint32_t package_bytes;
  int32_t pending = ax_catalog_distribution(app, &package, &package_bytes);
  if (pending < 0)
    return AXL_E_FORMAT;
  struct ax_catalog_body* body = app->meta.body;
  struct axl_record record = {0};
  uint32_t file = 0;
  int32_t status = AXL_OK;
  if (!pending) {
    status = axl_find(io, body->app_id, &record, &file);
    if (status)
      return status;
    if (record.version != body->app_version || record.file_bytes > INT32_MAX - 11u)
      return AXL_E_CONFLICT;
    package_bytes = record.file_bytes;
  }
  uint32_t name_units = 0;
  while (name_units <= AX_CATALOG_NAME_UNITS && app->name[name_units])
    ++name_units;
  if (!name_units || name_units > AX_CATALOG_NAME_UNITS)
    return AXL_E_FORMAT;
  const uint8_t *note, *program;
  uint32_t note_bytes, program_bytes;
  status = ax_catalog_loader_status(
      ax_catalog_transfer_parts(app, &note, &note_bytes, &program, &program_bytes));
  if (status)
    return status;
  uint32_t extra = pending ? 0 : 8u + ((package_bytes + 3u) & ~3u);
  uint32_t body_bytes, total;
  if (axl_add(body->bytes, extra, &body_bytes) ||
      axl_add(50u + name_units * 2u, body_bytes, &total) || axl_add(total, note_bytes, &total) ||
      axl_add(total, program_bytes, &total) || total > INT32_MAX)
    return AXL_E_RESOURCE;
  uint8_t* message = io->allocate(io->user, total);
  if (!message)
    return AXL_E_RESOURCE;
  message[0] = 0xF7;
  message[1] = 1;
  big_endian(message + 2, total - 6u);
  message[6] = 2;
  message[7] = (uint8_t)(name_units * 2u);
  message[8] = 0;
  message[9] = 0;
  axl_copy(message + 10, app->name, name_units * 2u);
  uint8_t* section = message + 10 + name_units * 2u;
  big_endian(section, 28u + body_bytes);
  uint8_t* typed = section + 4;
  axl_w32(typed, AX_CATALOG_TYPE);
  axl_w32(typed + 4, AX_CATALOG_SCHEMA);
  axl_w32(typed + 8, app->meta.angle);
  axl_w32(typed + 12, app->meta.format);
  axl_w32(typed + 16, app->meta.digits);
  axl_w32(typed + 20, app->meta.complex_mode);
  axl_w32(typed + 24, body_bytes);
  uint8_t* copied_body = typed + 28;
  axl_copy(copied_body, body, body->bytes);
  axl_w32(copied_body + 8, body_bytes);
  axl_w32(copied_body + 28, body->metadata_bytes + extra);
  if (!pending) {
    uint8_t* target = copied_body + body->bytes;
    axl_w32(target, AX_CATALOG_DISTRIBUTION_TLV);
    axl_w32(target + 4, package_bytes);
    target += 8;
    int32_t handle = io->open(io->user, file, 0);
    if (handle < 0)
      status = AXL_E_IO;
    else {
      status = axl_exact(io, handle, target, package_bytes);
      uint8_t tail;
      if (!status && io->read(io->user, handle, &tail, 1))
        status = AXL_E_IO;
      if (io->close(io->user, handle))
        status = AXL_E_IO;
    }
    for (uint32_t i = package_bytes; i < extra - 8u; ++i)
      target[i] = 0;
    package = target;
  }
  struct axl_header header;
  if (!status)
    status = validate_package(io, api, body, (const uint8_t*)(body + 1), package, package_bytes,
                              &header);
  if (!status && !pending &&
      (header.crc != record.content_crc || header.file_bytes != record.file_bytes))
    status = AXL_E_CONFLICT;
  if (status) {
    io->release(io->user, message);
    return status;
  }
  section = copied_body + body_bytes;
  big_endian(section, note_bytes);
  axl_copy(section + 4, note, note_bytes);
  section += 4u + note_bytes;
  big_endian(section, program_bytes);
  axl_copy(section + 4, program, program_bytes);
  *output = message;
  *bytes = total;
  return AXL_OK;
}
