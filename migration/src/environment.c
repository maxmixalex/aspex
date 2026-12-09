#include "ax_environment.h"
#include "ax_exchange.h"
#include "ff.h"
#include "stock_services.h"
#include "ax_migration_imports.h"

#define MANIFEST_MAGIC 0x33474d41u
#define CLAIM_MAGIC 0x33434d41u
#define FOOTER_MAGIC 0x33454d41u
#define PENDING "/System/Migration/manifest.pending"

struct migration_work {
  struct ax_exchange* volume;
  const struct ax_environment_source* source;
  struct ax_service_scope* scope;
  const char* receipt;
  char* pending;
  ax_u8 input[4096], output[4096];
};
static void put32(ax_u8* p, ax_u32 value) {
  for (ax_u32 i = 0; i < 4; ++i)
    p[i] = (ax_u8)(value >> (i * 8));
}
static ax_u32 crc_update(ax_u32 crc, const void* input, ax_u32 bytes) {
  const ax_u8* data = input;
  for (ax_u32 i = 0; i < bytes; ++i) {
    crc ^= data[i];
    for (ax_u32 bit = 0; bit < 8; ++bit)
      crc = (crc >> 1) ^ (0xedb88320u & (0u - (crc & 1u)));
  }
  return crc;
}
static ax_u32 text_bytes(const char* text) {
  ax_u32 bytes = 0;
  if (text)
    while (bytes < AX_ENVIRONMENT_PATH_BYTES && text[bytes])
      ++bytes;
  return bytes;
}
/* Metadata paths must name canonical long names, never 8.3 aliases or
 * traversal components. Compare Unicode with the same uppercase table as FAT. */
static ax_u32 path_unit(const char* path, ax_u32 bytes, ax_u32* position) {
  if (*position >= bytes)
    return 0;
  ax_u32 first = (ax_u8)path[(*position)++], value = first, more = 0, minimum = 0;
  if (first >= 0xc2 && first <= 0xdf) {
    value = first & 31u;
    more = 1;
    minimum = 0x80;
  } else if (first >= 0xe0 && first <= 0xef) {
    value = first & 15u;
    more = 2;
    minimum = 0x800;
  } else if (first >= 0xf0 && first <= 0xf4) {
    value = first & 7u;
    more = 3;
    minimum = 0x10000;
  } else if (first >= 0x80) {
    return 0xffffffffu;
  }
  if (more > bytes - *position)
    return 0xffffffffu;
  for (ax_u32 i = 0; i < more; ++i) {
    ax_u32 next = (ax_u8)path[(*position)++];
    if ((next & 0xc0u) != 0x80u)
      return 0xffffffffu;
    value = (value << 6) | (next & 63u);
  }
  if (value < minimum || value > 0x10ffffu || (value >= 0xd800 && value <= 0xdfff))
    return 0xffffffffu;
  return value;
}
static int path_valid(const char* path) {
  ax_u32 bytes = text_bytes(path);
  if (bytes < 2 || bytes >= AX_ENVIRONMENT_PATH_BYTES || path[0] != '/' || path[bytes - 1] == '/')
    return 0;
  ax_u32 component = 1;
  for (ax_u32 i = 1; i <= bytes; ++i) {
    if (i == bytes || path[i] == '/') {
      ax_u32 length = i - component;
      if (!length || path[i - 1] == '.' || path[i - 1] == ' ')
        return 0;
      component = i + 1;
    } else {
      ax_u8 value = (ax_u8)path[i];
      if (value < 32 || value == 127 || value == '\\' || value == ':' || value == '*' ||
          value == '?' || value == '"' || value == '<' || value == '>' || value == '|')
        return 0;
      if (value == '~' && i + 1 < bytes && path[i + 1] >= '0' && path[i + 1] <= '9') {
        ax_u32 at = i + 1;
        while (at < bytes && path[at] >= '0' && path[at] <= '9')
          ++at;
        if (at == bytes || path[at] == '/' || path[at] == '.')
          return 0;
      }
    }
  }
  for (ax_u32 at = 0; at < bytes;)
    if (path_unit(path, bytes, &at) == 0xffffffffu)
      return 0;
  return 1;
}
static int path_matches(const char* path, const char* expected, int descendants) {
  ax_u32 first = 0, second = 0, bytes = text_bytes(path), wanted = text_bytes(expected);
  while (second < wanted) {
    if (first >= bytes)
      return 0;
    ax_u32 a = path_unit(path, bytes, &first), b = path_unit(expected, wanted, &second);
    if (a == 0xffffffffu || b == 0xffffffffu || ff_wtoupper(a) != ff_wtoupper(b))
      return 0;
  }
  return first == bytes || (descendants && path[first] == '/');
}
static int metadata_directory(const char* path) {
  return path_matches(path, "/System/Migration/Claims", 1) ||
         path_matches(path, "/System/Migration/Staging", 1);
}
static int pending_extension(const char* path) {
  const char* extension = 0;
  for (ax_u32 i = 0; path[i]; ++i)
    if (path[i] == '/')
      extension = 0;
    else if (path[i] == '.')
      extension = path + i;
  return extension && path_matches(extension, ".pending", 0);
}
static int target_valid(const struct migration_work* work, const char* path) {
  return path_valid(path) && !metadata_directory(path) && !path_matches(path, work->receipt, 0) &&
         !path_matches(path, work->pending, 0) && !path_matches(path, AX_ENVIRONMENT_RECEIPT, 0) &&
         !path_matches(path, PENDING, 0);
}
static void end(struct migration_work* work) {
  const struct ax_resource_backend* backend = work->scope->backend;
  backend->release(work->pending);
  backend->release(work);
}
static int equal(const void* a, const void* b, ax_u32 bytes) {
  const ax_u8* x = a;
  const ax_u8* y = b;
  for (ax_u32 i = 0; i < bytes; ++i)
    if (x[i] != y[i])
      return 0;
  return 1;
}
static ax_status write_all(struct ax_exchange_file* file, const void* input, ax_u32 bytes) {
  const ax_u8* data = input;
  while (bytes) {
    ax_u32 written = 0;
    ax_status status = ax_exchange_file_write(file, data, bytes, &written);
    if (status || !written || written > bytes)
      return status ? status : AX_E_IO;
    bytes -= written;
    data += written;
  }
  return AX_OK;
}
static ax_status read_exact(struct ax_exchange_file* file, void* output, ax_u32 bytes) {
  ax_u8* data = output;
  while (bytes) {
    ax_u32 read = 0;
    ax_status status = ax_exchange_file_read(file, data, bytes, &read);
    if (status || !read || read > bytes)
      return status ? status : AX_E_IO;
    bytes -= read;
    data += read;
  }
  return AX_OK;
}
static ax_status close_result(struct ax_exchange_file* file, ax_status status) {
  ax_status closed = ax_exchange_file_close(file);
  return status ? status : closed;
}
static ax_status ensure_directory(struct migration_work* work, const char* path) {
  struct ax_exchange_info info;
  ax_status status = ax_exchange_stat(work->volume, path, &info);
  if (status == AX_E_NOT_FOUND)
    return ax_exchange_mkdir(work->volume, path);
  return status ? status : info.attributes & AX_EXCHANGE_ATTRIBUTE_DIRECTORY ? AX_OK : AX_E_NOT_DIR;
}
static ax_status ensure_parents(struct migration_work* work, const char* path) {
  ax_u32 bytes = text_bytes(path);
  if (!bytes || bytes >= AX_ENVIRONMENT_PATH_BYTES || path[0] != '/' || path[bytes - 1] == '/')
    return AX_E_ARGUMENT;
  char* copy = work->scope->backend->allocate(bytes + 1);
  if (!copy)
    return AX_E_RESOURCE;
  for (ax_u32 i = 0; i <= bytes; ++i)
    copy[i] = path[i];
  ax_status status = AX_OK;
  for (ax_u32 i = 1; i < bytes && !status; ++i)
    if (copy[i] == '/') {
      copy[i] = 0;
      status = ensure_directory(work, copy);
      copy[i] = '/';
    }
  work->scope->backend->release(copy);
  return status;
}
static ax_status source_read(struct migration_work* work, const struct ax_environment_item* item,
                             ax_u32 offset, ax_u32 bytes) {
  ax_u32 count = 0;
  ax_status status = work->source->read(work->source->context, item->source_id, offset, work->input,
                                        bytes, &count);
  return status ? status : count == bytes ? AX_OK : AX_E_IO;
}
static ax_status compare_source(struct migration_work* work, const struct ax_environment_item* item,
                                const char* path, ax_u32* crc) {
  struct ax_exchange_file* file = 0;
  ax_status status =
      path ? ax_exchange_file_open(work->volume, path, AX_EXCHANGE_OPEN_READ, &file) : AX_OK;
  if (status)
    return status;
  ax_u32 size = 0, digest = 0xffffffffu;
  if (file) {
    status = ax_exchange_file_size(file, &size);
    if (!status && size != item->bytes)
      status = AX_E_EXISTS;
  }
  for (ax_u32 offset = 0; !status && offset < item->bytes;) {
    ax_u32 bytes = item->bytes - offset;
    if (bytes > sizeof work->input)
      bytes = sizeof work->input;
    status = source_read(work, item, offset, bytes);
    if (!status && file)
      status = read_exact(file, work->output, bytes);
    if (!status && file && !equal(work->input, work->output, bytes))
      status = AX_E_EXISTS;
    if (!status)
      digest = crc_update(digest, work->input, bytes);
    offset += bytes;
  }
  /* Check the claimed end, including a zero-byte source. */
  if (!status) {
    ax_u32 count = 0;
    status = work->source->read(work->source->context, item->source_id, item->bytes, work->input, 1,
                                &count);
    if (!status && count)
      status = AX_E_IO;
  }
  if (file)
    status = close_result(file, status);
  if (!status)
    *crc = ~digest;
  return status;
}
static void internal_path(char* path, const char* prefix, ax_u32 id, const char* suffix) {
  ax_u32 at = 0;
  while (prefix[at]) {
    path[at] = prefix[at];
    at++;
  }
  static const char hex[] = "0123456789ABCDEF";
  for (ax_u32 i = 0; i < 8; ++i)
    path[at++] = hex[(id >> (28 - i * 4)) & 15u];
  for (ax_u32 i = 0;; ++i) {
    path[at++] = suffix[i];
    if (!suffix[i])
      break;
  }
}
static ax_status ensure_claim(struct migration_work* work, const struct ax_environment_item* item,
                              ax_u32 crc, const char* path) {
  ax_u32 bytes = text_bytes(item->path);
  ax_u8 header[24] = {0};
  put32(header, CLAIM_MAGIC);
  put32(header + 4, 1);
  put32(header + 8, item->source_id);
  put32(header + 12, item->bytes);
  put32(header + 16, crc);
  put32(header + 20, bytes);
  struct ax_exchange_file* file;
  ax_status status = ax_exchange_file_open(work->volume, path, AX_EXCHANGE_OPEN_READ, &file);
  if (status == AX_E_NOT_FOUND) {
    status = ax_exchange_file_open(
        work->volume, path,
        AX_EXCHANGE_OPEN_WRITE | AX_EXCHANGE_OPEN_CREATE | AX_EXCHANGE_OPEN_EXCLUSIVE, &file);
    if (status)
      return status;
    status = write_all(file, header, sizeof header);
    if (!status)
      status = write_all(file, item->path, bytes);
    return close_result(file, status);
  }
  if (status)
    return status;
  ax_u32 size;
  status = ax_exchange_file_size(file, &size);
  if (!status && size != sizeof header + bytes)
    status = AX_E_DIRTY;
  if (!status)
    status = read_exact(file, work->output, sizeof header);
  if (!status && !equal(header, work->output, sizeof header))
    status = AX_E_EXISTS;
  for (ax_u32 offset = 0; !status && offset < bytes;) {
    ax_u32 chunk = bytes - offset;
    if (chunk > sizeof work->output)
      chunk = sizeof work->output;
    status = read_exact(file, work->output, chunk);
    if (!status && !equal(item->path + offset, work->output, chunk))
      status = AX_E_EXISTS;
    offset += chunk;
  }
  return close_result(file, status);
}
static ax_status copy_item(struct migration_work* work, const struct ax_environment_item* item,
                           struct ax_environment_report* report) {
  if (!target_valid(work, item->path))
    return AX_E_ARGUMENT;
  ax_u32 crc;
  ax_status status = compare_source(work, item, item->path, &crc);
  if (!status) {
    report->matched++;
    return AX_OK;
  }
  if (status != AX_E_NOT_FOUND)
    return status;
  status = ensure_parents(work, item->path);
  if (!status)
    status = compare_source(work, item, 0, &crc);
  if (status)
    return status;
  char claim[64], stage[64];
  internal_path(claim, "/System/Migration/Claims/", item->source_id, ".bin");
  internal_path(stage, "/System/Migration/Staging/", item->source_id, ".part");
  status = ensure_claim(work, item, crc, claim);
  if (status)
    return status;
  /* A verified claim binds this internal stage to exact source bytes/path.
   * Restart may replace a partial stage; existing published targets never are. */
  struct ax_exchange_file* file;
  status = ax_exchange_file_open(
      work->volume, stage,
      AX_EXCHANGE_OPEN_WRITE | AX_EXCHANGE_OPEN_CREATE | AX_EXCHANGE_OPEN_TRUNCATE, &file);
  if (status)
    return status;
  for (ax_u32 offset = 0; !status && offset < item->bytes;) {
    ax_u32 bytes = item->bytes - offset;
    if (bytes > sizeof work->input)
      bytes = sizeof work->input;
    status = source_read(work, item, offset, bytes);
    if (!status)
      status = write_all(file, work->input, bytes);
    offset += bytes;
  }
  status = close_result(file, status);
  ax_u32 copied_crc;
  if (!status)
    status = compare_source(work, item, stage, &copied_crc);
  if (!status && copied_crc != crc)
    status = AX_E_IO;
  if (!status)
    status = ax_exchange_rename(work->volume, stage, item->path);
  if (!status)
    status = compare_source(work, item, item->path, &copied_crc);
  if (!status)
    status = ax_exchange_unlink(work->volume, claim);
  if (!status)
    report->copied++;
  return status;
}
static ax_status manifest_bytes(struct ax_exchange_file* file, struct migration_work* work,
                                const void* bytes, ax_u32 count, int writing) {
  if (writing)
    return write_all(file, bytes, count);
  const ax_u8* expected = bytes;
  while (count) {
    ax_u32 chunk = count > sizeof work->output ? sizeof work->output : count;
    ax_status status = read_exact(file, work->output, chunk);
    if (status)
      return status;
    if (!equal(expected, work->output, chunk))
      return AX_E_IO;
    expected += chunk;
    count -= chunk;
  }
  return AX_OK;
}
static ax_status manifest(struct migration_work* work, const char* path, int writing,
                          struct ax_environment_report* report) {
  struct ax_exchange_file* file;
  ax_u32 flags = writing
                     ? AX_EXCHANGE_OPEN_WRITE | AX_EXCHANGE_OPEN_CREATE | AX_EXCHANGE_OPEN_TRUNCATE
                     : AX_EXCHANGE_OPEN_READ;
  ax_status status = ax_exchange_file_open(work->volume, path, flags, &file);
  if (status)
    return status;
  ax_u8 header[16] = {0};
  put32(header, MANIFEST_MAGIC);
  put32(header + 4, 1);
  status = manifest_bytes(file, work, header, sizeof header, writing);
  ax_u32 index = 0, digest = 0xffffffffu, total = 0;
  while (!status) {
    struct ax_environment_item item = {0};
    ax_i32 next = work->source->next(work->source->context, index, &item);
    if (next <= 0) {
      status = next;
      break;
    }
    report->failed_index = index;
    ax_u32 crc, length = text_bytes(item.path);
    if (!target_valid(work, item.path))
      status = AX_E_ARGUMENT;
    if (!status && item.bytes > 0xffffffffu - total)
      status = AX_E_RANGE;
    if (!status)
      status = compare_source(work, &item, item.path, &crc);
    ax_u8 record[20];
    if (!status) {
      put32(record, item.source_id);
      put32(record + 4, item.bytes);
      put32(record + 8, length);
      put32(record + 12, crc);
      put32(record + 16, ~crc_update(0xffffffffu, item.path, length));
      status = manifest_bytes(file, work, record, sizeof record, writing);
      if (!status)
        status = manifest_bytes(file, work, item.path, length, writing);
      digest = crc_update(digest, record, sizeof record);
      digest = crc_update(digest, item.path, length);
      total += item.bytes;
    }
    if (work->source->finish) {
      ax_status finished = work->source->finish(work->source->context, item.source_id);
      if (!status)
        status = finished;
    }
    if (!status && index == 0xffffffffu)
      status = AX_E_RANGE;
    index++;
  }
  if (!status) {
    put32(header, FOOTER_MAGIC);
    put32(header + 4, index);
    put32(header + 8, total);
    put32(header + 12, ~digest);
    status = manifest_bytes(file, work, header, sizeof header, writing);
    if (!status && !writing) {
      ax_u32 read;
      status = ax_exchange_file_read(file, work->output, 1, &read);
      if (!status && read)
        status = AX_E_IO;
    }
  }
  status = close_result(file, status);
  if (!status) {
    report->bytes = total;
    report->receipt_crc = ~digest;
    report->failed_index = 0xffffffffu;
  }
  return status;
}
static struct migration_work* begin(struct ax_service_scope* scope,
                                    const struct ax_environment_source* source, const char* receipt,
                                    struct ax_environment_report* report, ax_status* status) {
  if (!ax_resource_scope(scope) || (source && (!source->next || !source->read)) || !report ||
      !path_valid(receipt) || metadata_directory(receipt) || pending_extension(receipt) ||
      text_bytes(receipt) > AX_ENVIRONMENT_PATH_BYTES - 9u) {
    *status = AX_E_ARGUMENT;
    return 0;
  }
  *report = (struct ax_environment_report){.failed_index = 0xffffffffu};
  struct ax_exchange* volume;
  *status = ax_exchange_scope_volume(scope, &volume);
  if (*status)
    return 0;
  struct ax_exchange_status state;
  *status = ax_exchange_get_status(volume, &state);
  if (!*status && (state.open_files || state.open_directories ||
                   state.owner != AX_EXCHANGE_OWNER_DEVICE || state.dirty))
    *status = state.dirty ? AX_E_DIRTY : AX_E_BUSY;
  if (*status)
    return 0;
  struct migration_work* work = scope->backend->allocate(sizeof *work);
  if (!work) {
    *status = AX_E_RESOURCE;
    return 0;
  }
  work->scope = scope;
  work->source = source;
  work->volume = volume;
  work->receipt = receipt;
  ax_u32 bytes = text_bytes(receipt);
  int historical = path_matches(receipt, AX_ENVIRONMENT_RECEIPT, 0);
  ax_u32 pending_bytes = historical ? sizeof(PENDING) : bytes + sizeof(".pending");
  work->pending = scope->backend->allocate(pending_bytes);
  if (!work->pending) {
    scope->backend->release(work);
    *status = AX_E_RESOURCE;
    return 0;
  }
  if (historical) {
    for (ax_u32 i = 0; i < sizeof(PENDING); ++i)
      work->pending[i] = PENDING[i];
  } else {
    for (ax_u32 i = 0; i < bytes; ++i)
      work->pending[i] = receipt[i];
    for (ax_u32 i = 0; i < sizeof(".pending"); ++i)
      work->pending[bytes + i] = ".pending"[i];
    if (path_matches(work->pending, PENDING, 0)) {
      end(work);
      *status = AX_E_ARGUMENT;
      return 0;
    }
  }
  return work;
}
ax_status ax_environment_verify_at(struct ax_service_scope* scope,
                                   const struct ax_environment_source* source, const char* receipt,
                                   struct ax_environment_report* report) {
  if (!source)
    return AX_E_ARGUMENT;
  ax_status status;
  struct migration_work* work = begin(scope, source, receipt, report, &status);
  if (!work)
    return status;
  status = manifest(work, work->receipt, 0, report);
  end(work);
  return status;
}
ax_status ax_environment_migrate_to(struct ax_service_scope* scope,
                                    const struct ax_environment_source* source, const char* receipt,
                                    struct ax_environment_report* report) {
  if (!source)
    return AX_E_ARGUMENT;
  ax_status status;
  struct migration_work* work = begin(scope, source, receipt, report, &status);
  if (!work)
    return status;
  status = ensure_parents(work, work->receipt);
  if (!status)
    status = ensure_parents(work, "/System/Migration/Claims/item");
  if (!status)
    status = ensure_parents(work, "/System/Migration/Staging/item");
  for (ax_u32 index = 0; !status; ++index) {
    struct ax_environment_item item = {0};
    ax_i32 next = source->next(source->context, index, &item);
    if (next <= 0) {
      status = next;
      break;
    }
    report->failed_index = index;
    status = copy_item(work, &item, report);
    if (source->finish) {
      ax_status finished = source->finish(source->context, item.source_id);
      if (!status)
        status = finished;
    }
    if (!status && index == 0xffffffffu)
      status = AX_E_RANGE;
  }
  if (!status)
    status = manifest(work, work->pending, 1, report);
  if (!status) {
    struct ax_exchange_info info;
    ax_status exists = ax_exchange_stat(work->volume, work->receipt, &info);
    if (!exists) {
      status = manifest(work, work->receipt, 0, report);
      if (!status)
        status = ax_exchange_unlink(work->volume, work->pending);
    } else if (exists == AX_E_NOT_FOUND)
      status = ax_exchange_rename(work->volume, work->pending, work->receipt);
    else
      status = exists;
  }
  if (!status)
    status = manifest(work, work->receipt, 0, report);
  end(work);
  return status;
}

static ax_u32 get32(const ax_u8* bytes) {
  return (ax_u32)bytes[0] | ((ax_u32)bytes[1] << 8) | ((ax_u32)bytes[2] << 16) |
         ((ax_u32)bytes[3] << 24);
}
ax_status ax_environment_verify_receipt_at(struct ax_service_scope* scope, const char* receipt,
                                           const char* required_path,
                                           struct ax_environment_report* report) {
  if (required_path && !path_valid(required_path))
    return AX_E_ARGUMENT;
  ax_status status;
  struct migration_work* work = begin(scope, 0, receipt, report, &status);
  if (!work)
    return status;
  struct ax_exchange_file* file = 0;
  status = ax_exchange_file_open(work->volume, work->receipt, AX_EXCHANGE_OPEN_READ, &file);
  ax_u32 remaining = 0, index = 0, total = 0, digest = 0xffffffffu, required_count = 0;
  ax_u8 record[20];
  if (!status)
    status = ax_exchange_file_size(file, &remaining);
  if (!status && remaining < 32)
    status = AX_E_IO;
  if (!status)
    status = read_exact(file, record, 16);
  if (!status && (get32(record) != MANIFEST_MAGIC || get32(record + 4) != 1 || get32(record + 8) ||
                  get32(record + 12)))
    status = AX_E_IO;
  if (!status)
    remaining -= 16;
  while (!status && remaining > 16) {
    report->failed_index = index;
    if (remaining < sizeof record + 17u) {
      status = AX_E_IO;
      break;
    }
    status = read_exact(file, record, sizeof record);
    if (status)
      break;
    remaining -= sizeof record;
    ax_u32 bytes = get32(record + 4), path_bytes = get32(record + 8);
    if (!path_bytes || path_bytes >= AX_ENVIRONMENT_PATH_BYTES || path_bytes > remaining - 16u ||
        bytes > 0xffffffffu - total) {
      status = AX_E_IO;
      break;
    }
    char* path = scope->backend->allocate(path_bytes + 1);
    if (!path) {
      status = AX_E_RESOURCE;
      break;
    }
    status = read_exact(file, path, path_bytes);
    path[path_bytes] = 0;
    if (!status && (!target_valid(work, path) || text_bytes(path) != path_bytes ||
                    ~crc_update(0xffffffffu, path, path_bytes) != get32(record + 16)))
      status = AX_E_IO;
    if (!status && required_path && text_bytes(required_path) == path_bytes &&
        equal(path, required_path, path_bytes))
      required_count++;
    struct ax_exchange_file* target = 0;
    if (!status)
      status = ax_exchange_file_open(work->volume, path, AX_EXCHANGE_OPEN_READ, &target);
    ax_u32 size = 0, content = 0xffffffffu;
    if (!status)
      status = ax_exchange_file_size(target, &size);
    if (!status && size != bytes)
      status = AX_E_IO;
    for (ax_u32 offset = 0; !status && offset < bytes;) {
      ax_u32 chunk = bytes - offset;
      if (chunk > sizeof work->input)
        chunk = sizeof work->input;
      status = read_exact(target, work->input, chunk);
      if (!status)
        content = crc_update(content, work->input, chunk);
      offset += chunk;
    }
    if (!status && ~content != get32(record + 12))
      status = AX_E_IO;
    if (target)
      status = close_result(target, status);
    if (!status) {
      digest = crc_update(digest, record, sizeof record);
      digest = crc_update(digest, path, path_bytes);
      total += bytes;
      index++;
      remaining -= path_bytes;
    }
    scope->backend->release(path);
  }
  if (!status)
    status = read_exact(file, record, 16);
  if (!status && (remaining != 16 || get32(record) != FOOTER_MAGIC || get32(record + 4) != index ||
                  get32(record + 8) != total || get32(record + 12) != ~digest))
    status = AX_E_IO;
  if (!status && required_path && required_count != 1)
    status = AX_E_IO;
  if (file)
    status = close_result(file, status);
  if (!status) {
    report->matched = index;
    report->bytes = total;
    report->receipt_crc = ~digest;
    report->failed_index = 0xffffffffu;
  }
  end(work);
  return status;
}

ax_status ax_environment_migrate(struct ax_service_scope* scope,
                                 const struct ax_environment_source* source,
                                 struct ax_environment_report* report) {
  return ax_environment_migrate_to(scope, source, AX_ENVIRONMENT_RECEIPT, report);
}
ax_status ax_environment_verify(struct ax_service_scope* scope,
                                const struct ax_environment_source* source,
                                struct ax_environment_report* report) {
  return ax_environment_verify_at(scope, source, AX_ENVIRONMENT_RECEIPT, report);
}
ax_status ax_environment_verify_receipt(struct ax_service_scope* scope,
                                        struct ax_environment_report* report) {
  return ax_environment_verify_receipt_at(scope, AX_ENVIRONMENT_RECEIPT, 0, report);
}
