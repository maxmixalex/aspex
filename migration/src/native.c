#include "ax_native_migration.h"
#include "ax_exchange.h"
#include "aspex_boot.h"
#include "stock_services.h"
#include <string.h>
#include <stdarg.h>
#include "ax_migration_imports.h"

#define JOURNAL_MAGIC 0x334a4d41u
#define JOURNAL_READY 1u
#define JOURNAL_DONE 2u
#define SOURCE_BANK 1u
#define SOURCE_NAMED 2u
#define SOURCE_MEMORY 3u
#define SOURCE_COMPOSED 4u
#define RETIRE_PLAN "/System/Migration/retire.bin"
#define RETIRE_PLAN_MAGIC 0x33504d41u
#define RETIRE_LEDGER_MAGIC 0x33524d41u
#define RETIRE_LIMIT 1024u
#define RETIRE_RECORD_BYTES 68u
#define RETIRE_PATH_BYTES 256u

struct stream {
  struct stream* next;
  ax_u32 kind, bank, bytes;
  const ax_u8* memory;
  ax_u8 header[28];
  ax_u16 name[];
};
struct item {
  struct item* next;
  struct stream* stream;
  ax_u32 offset, bytes, id, archive, priority;
  char path[];
};
struct legacy_app {
  struct legacy_app* next;
  struct ax_stock_app* app;
  ax_u16 name[32];
  ax_u32 app_id, plan_index;
};
struct journal {
  ax_u32 generation, state, receipt, slot;
};
struct migration {
  struct ax_service_scope* scope;
  const struct axl_io* io;
  const struct ax_native_legacy_backend* stock;
  struct stream* streams;
  struct item* items;
  struct legacy_app* apps;
  struct stream* opened;
  ax_i32 handle;
  ax_u16 name[260];
  char text[1024], path[1600];
  ax_status path_error;
  ax_u8* retirement;
  ax_u32 retirement_count;
  ax_u8* ledger;
  ax_u32 ledger_bytes, ledger_slot;
  ax_u8 buffer[512], other[512];
};
static ax_u32 get32(const void* input) {
  const ax_u8* p = input;
  return p[0] | ((ax_u32)p[1] << 8) | ((ax_u32)p[2] << 16) | ((ax_u32)p[3] << 24);
}
static void put32(void* output, ax_u32 value) {
  ax_u8* p = output;
  for (ax_u32 i = 0; i < 4; ++i)
    p[i] = (ax_u8)(value >> (i * 8));
}
static ax_u32 crc(const void* input, ax_u32 bytes) {
  const ax_u8* p = input;
  ax_u32 value = 0xffffffffu;
  while (bytes--) {
    value ^= *p++;
    for (ax_u32 bit = 0; bit < 8; ++bit)
      value = (value >> 1) ^ (0xedb88320u & (0u - (value & 1u)));
  }
  return ~value;
}
static void* allocate(struct migration* m, ax_u32 bytes) {
  void* p = m->scope->backend->allocate(bytes);
  if (p)
    // Extents are checked above; newlib/POSIX do not provide optional Annex K APIs.
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    memset(p, 0, bytes);
  return p;
}
static ax_status close_source(struct migration* m) {
  ax_status status = AX_OK;
  if (m->handle >= 0 && m->scope->backend->close(m->handle))
    status = AX_E_IO;
  m->handle = -1;
  m->opened = 0;
  return status;
}
static void dispose(struct migration* m) {
  (void)close_source(m);
  if (m->retirement)
    m->scope->backend->release(m->retirement);
  if (m->ledger)
    m->scope->backend->release(m->ledger);
  while (m->items) {
    struct item* next = m->items->next;
    m->scope->backend->release(m->items);
    m->items = next;
  }
  while (m->streams) {
    struct stream* next = m->streams->next;
    m->scope->backend->release(m->streams);
    m->streams = next;
  }
  while (m->apps) {
    struct legacy_app* next = m->apps->next;
    m->scope->backend->release(m->apps);
    m->apps = next;
  }
}
static struct stream* new_stream(struct migration* m, const ax_u16* name) {
  ax_u32 units = 0;
  while (name && name[units]) {
    if (++units > 259)
      return 0;
  }
  struct stream* stream = allocate(m, (ax_u32)sizeof(*stream) + (units + 1u) * 2u);
  if (stream) {
    if (units)
      // Extents are checked above; newlib/POSIX do not provide optional Annex K APIs.
      // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
      memcpy(stream->name, name, (units + 1u) * 2u);
    stream->next = m->streams;
    m->streams = stream;
  }
  return stream;
}
static ax_status stream_read(struct migration* m, struct stream* stream, ax_u32 offset,
                             void* output, ax_u32 count) {
  if (offset > stream->bytes || count > stream->bytes - offset)
    return AX_E_RANGE;
  ax_u8* bytes = output;
  if (stream->kind == SOURCE_COMPOSED) {
    if (offset < sizeof(stream->header)) {
      ax_u32 head = sizeof(stream->header) - offset;
      if (head > count)
        head = count;
      // Extents are checked above; newlib/POSIX do not provide optional Annex K APIs.
      // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
      memcpy(bytes, stream->header + offset, head);
      offset += head;
      count -= head;
      bytes += head;
    }
    if (count)
      // Extents are checked above; newlib/POSIX do not provide optional Annex K APIs.
      // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
      memcpy(bytes, stream->memory + offset - sizeof(stream->header), count);
    return AX_OK;
  }
  if (stream->kind == SOURCE_MEMORY) {
    if (count)
      // Extents are checked above; newlib/POSIX do not provide optional Annex K APIs.
      // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
      memcpy(bytes, stream->memory + offset, count);
    return AX_OK;
  }
  if (m->opened != stream) {
    ax_status status = close_source(m);
    if (status)
      return status;
    m->handle = stream->kind == SOURCE_BANK ? m->io->open(m->io->user, stream->bank, 0)
                                            : m->scope->backend->open(stream->name, "r");
    if (m->handle < 0)
      return AX_E_IO;
    m->opened = stream;
    if (m->scope->backend->size(m->handle) != (ax_i32)stream->bytes)
      return AX_E_DIRTY;
  }
  if (m->scope->backend->seek(m->handle, (ax_i32)offset, AX_SEEK_SET))
    return AX_E_IO;
  while (count) {
    ax_i32 got = m->scope->backend->read(m->handle, bytes, count);
    if (got <= 0 || (ax_u32)got > count)
      return AX_E_IO;
    count -= (ax_u32)got;
    bytes += got;
  }
  return AX_OK;
}
static void format_path(struct migration* m, const char* format, ...) {
  static const char digits[] = "0123456789ABCDEF";
  va_list args;
  va_start(args, format);
  ax_u32 at = 0;
  m->path_error = AX_OK;
  while (*format && !m->path_error) {
    const char* part;
    char number[9], literal[2] = {*format, 0};
    if (format[0] == '%' && format[1] == 's') {
      part = va_arg(args, const char*);
      format += 2;
    } else if (!strncmp(format, "%08X", 4)) {
      ax_u32 value = va_arg(args, ax_u32);
      for (ax_u32 i = 0; i < 8; ++i)
        number[i] = digits[(value >> (28 - i * 4)) & 15u];
      number[8] = 0;
      part = number;
      format += 4;
    } else {
      part = literal;
      ++format;
    }
    while (*part) {
      if (at + 1 >= sizeof(m->path)) {
        m->path_error = AX_E_RANGE;
        break;
      }
      m->path[at++] = *part++;
    }
  }
  m->path[at] = 0;
  va_end(args);
}
static ax_status add_item(struct migration* m, struct stream* stream, ax_u32 offset, ax_u32 bytes,
                          const char* path, ax_u32 archive, ax_u32 priority) {
  if (m->path_error)
    return m->path_error;
  if (offset > stream->bytes || bytes > stream->bytes - offset)
    return AX_E_RANGE;
  /* Primary namespace priority is stable: named/numeric private files first,
   * then the first original workspace in UTF-16 name order. Every workspace
   * also has its own archive, so conflicting copies remain recoverable. */
  struct item** place = &m->items;
  while (*place && strcmp((*place)->path, path) < 0)
    place = &(*place)->next;
  if (*place && !strcmp((*place)->path, path)) {
    if (archive || (*place)->archive)
      return AX_E_EXISTS;
    if (priority < (*place)->priority) {
      (*place)->stream = stream;
      (*place)->offset = offset;
      (*place)->bytes = bytes;
      (*place)->priority = priority;
    }
    return AX_OK;
  }
  ax_u32 length = (ax_u32)strlen(path);
  struct item* item = allocate(m, (ax_u32)sizeof(*item) + length + 1u);
  if (!item)
    return AX_E_RESOURCE;
  *item = (struct item){.next = *place,
                        .stream = stream,
                        .offset = offset,
                        .bytes = bytes,
                        .archive = archive,
                        .priority = priority};
  // Extents are checked above; newlib/POSIX do not provide optional Annex K APIs.
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(item->path, path, length + 1u);
  /* Retirement receipts have a separate stable high-bit source namespace. */
  item->id = crc(path, length) & 0x7fffffffu;
  for (struct item* previous = m->items; previous; previous = previous->next)
    if (previous->id == item->id) {
      m->scope->backend->release(item);
      return AX_E_EXISTS;
    }
  *place = item;
  return AX_OK;
}
static ax_status unicode_name(const ax_u16* name, ax_u32 limit, char* out, ax_u32 capacity) {
  ax_u32 at = 0;
  for (ax_u32 i = 0; i < limit; ++i) {
    ax_u32 value = name[i];
    if (!value) {
      if (!at || out[at - 1] == '.' || out[at - 1] == ' ')
        return AX_E_ARGUMENT;
      out[at] = 0;
      return AX_OK;
    }
    if (value < 32 || value == '/' || value == '\\' || value == ':' || value == '*' ||
        value == '?' || value == '"' || value == '<' || value == '>' || value == '|')
      return AX_E_ARGUMENT;
    if (value >= 0xd800 && value <= 0xdbff) {
      if (++i >= limit || name[i] < 0xdc00 || name[i] > 0xdfff)
        return AX_E_ARGUMENT;
      value = 0x10000u + ((value - 0xd800u) << 10) + name[i] - 0xdc00u;
    } else if (value >= 0xdc00 && value <= 0xdfff)
      return AX_E_ARGUMENT;
    ax_u32 bytes = value < 0x80 ? 1 : value < 0x800 ? 2 : value < 0x10000 ? 3 : 4;
    if (at + bytes >= capacity)
      return AX_E_RANGE;
    if (bytes == 1)
      out[at++] = (char)value;
    else {
      out[at++] = (char)((bytes == 2   ? 0xc0u
                          : bytes == 3 ? 0xe0u
                                       : 0xf0u) |
                         (value >> ((bytes - 1u) * 6u)));
      for (ax_u32 j = bytes - 1; j; --j)
        out[at++] = (char)(0x80u | ((value >> ((j - 1u) * 6u)) & 63u));
    }
  }
  return AX_E_RANGE;
}
static ax_status named_stream(struct migration* m, const ax_u16* name, struct stream** out) {
  ax_i32 handle = m->scope->backend->open(name, "r");
  if (handle < 0)
    return (ax_u32)handle == 0xf030500cu ? AX_E_NOT_FOUND : AX_E_IO;
  ax_i32 size = m->scope->backend->size(handle);
  ax_i32 closed = m->scope->backend->close(handle);
  if (size < 0 || closed)
    return AX_E_IO;
  struct stream* stream = new_stream(m, name);
  if (!stream)
    return AX_E_RESOURCE;
  stream->kind = SOURCE_NAMED;
  stream->bytes = (ax_u32)size;
  *out = stream;
  return AX_OK;
}
static ax_status memory_stream(struct migration* m, const void* data, ax_u32 bytes,
                               struct stream** out) {
  if (bytes && !data)
    return AX_E_DIRTY;
  struct stream* stream = new_stream(m, 0);
  if (!stream)
    return AX_E_RESOURCE;
  stream->kind = SOURCE_MEMORY;
  stream->memory = data;
  stream->bytes = bytes;
  *out = stream;
  return AX_OK;
}
static int hex_digit(ax_u16 c) {
  if (c >= '0' && c <= '9')
    return c - '0';
  if (c >= 'A' && c <= 'F')
    return c - 'A' + 10;
  if (c >= 'a' && c <= 'f')
    return c - 'a' + 10;
  return -1;
}
static int hex_number(const ax_u16* text, ax_u32 bytes, ax_u32* value) {
  *value = 0;
  for (ax_u32 i = 0; i < bytes; ++i) {
    int digit = hex_digit(text[i]);
    if (digit < 0)
      return 0;
    *value = (*value << 4) | (ax_u32)digit;
  }
  return 1;
}
static int ascii_suffix(const ax_u16* text, const char* suffix) {
  for (;; ++text, ++suffix) {
    ax_u32 c = *text;
    if (c >= 'A' && c <= 'Z')
      c += 'a' - 'A';
    if (c != (ax_u8)*suffix)
      return 0;
    if (!c)
      return 1;
  }
}
static ax_status private_inventory(struct migration* m) {
  struct ax_stock_directory_entry entry;
  ax_i32 directory = ax_stock_file_find_first(&entry, "*.*");
  if (directory < 0)
    return (ax_u32)directory == 0xf030501fu ? AX_OK : AX_E_IO;
  ax_status status = AX_OK;
  ax_i32 next;
  do {
    // Extents are checked above; newlib/POSIX do not provide optional Annex K APIs.
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    memset(m->name, 0, sizeof(m->name));
    if (ax_stock_file_long_name(directory, (ax_i32)entry.next_index - 1, m->name) < 0) {
      status = AX_E_IO;
      break;
    }
    ax_u32 id, slot = 0, leaf = 0;
    if ((m->name[0] != 'U' && m->name[0] != 'D') || !hex_number(m->name + 1, 8, &id) || !id ||
        id > 0x7fffffffu)
      continue;
    if (m->name[0] == 'U') {
      if (m->name[9] != '_' || !m->name[10])
        continue;
      leaf = 10;
    } else if (m->name[9] == '_') {
      if (!hex_number(m->name + 10, 8, &slot) || !ascii_suffix(m->name + 18, ".dat"))
        continue;
    } else if (!hex_number(m->name + 9, 2, &slot) || !ascii_suffix(m->name + 11, ".dat"))
      continue;
    if (entry.attributes & 0x18u) {
      status = AX_E_DIRTY;
      break;
    }
    status = unicode_name(m->name, 260, m->text, sizeof(m->text));
    if (status)
      break;
    struct stream* stream;
    status = named_stream(m, m->name, &stream);
    if (status)
      break;
    if (stream->bytes != entry.bytes) {
      status = AX_E_DIRTY;
      break;
    }
    format_path(m, "/System/Migration/Private/%s", m->text);
    status = add_item(m, stream, 0, stream->bytes, m->path, 1, 0);
    if (status)
      break;
    if (leaf) {
      status = unicode_name(m->name + leaf, 260 - leaf, m->text, sizeof(m->text));
      if (status)
        break;
      format_path(m, "/Data/%08X/%s", id, m->text);
    } else
      format_path(m, "/Data/%08X/slot-%08X.dat", id, slot);
    status = add_item(m, stream, 0, stream->bytes, m->path, 0, 0);
    if (status)
      break;
  } while ((next = ax_stock_file_find_next(directory, &entry)) == 0);
  if (!status && (ax_u32)next != 0xf030501fu)
    status = AX_E_IO;
  if (m->scope->backend->close(directory) && !status)
    status = AX_E_IO;
  return status;
}
static int32_t bank_visitor(void* context, const struct axl_catalog_entry* entry) {
  struct migration* m = context;
  struct stream* stream = new_stream(m, 0);
  if (!stream)
    return AX_E_RESOURCE;
  stream->kind = SOURCE_BANK;
  stream->bank = 2u + entry->slot * 4u + entry->record.bank;
  stream->bytes = entry->record.file_bytes;
  format_path(m, "/System/Migration/Packages/%08X.axf", (ax_u32)entry->record.app_id);
  ax_status status = add_item(m, stream, 0, stream->bytes, m->path, 1, 0);
  if (status)
    return status;
  /* The old Files application owned platform-wide USB/storage services.
   * Preserve its package for recovery, but do not offer privileged legacy
   * tools as ordinary applications in the new resident Shell. */
  if (entry->metadata.h.caps & AX_CAP_STORAGE_MANAGEMENT)
    return AX_OK;
  const char* name = entry->metadata.internal_name[0] ? entry->metadata.internal_name : "legacy";
  format_path(m, "/Apps/%s-%08X.axf", name, (ax_u32)entry->record.app_id);
  return add_item(m, stream, 0, stream->bytes, m->path, 0, 0);
}
static int compare_name(const ax_u16* a, const ax_u16* b) {
  while (*a && *a == *b) {
    ++a;
    ++b;
  }
  return *a < *b ? -1 : *a != *b;
}
static ax_status catalog_list(struct migration* m) {
  ax_u32 count = m->stock->count(m->stock->context);
  for (ax_u32 i = 0; i < count; ++i) {
    struct ax_stock_app* app = m->stock->at(m->stock->context, i);
    if (!app)
      return AX_E_DIRTY;
    if (app->meta.type != AX_CATALOG_TYPE)
      continue;
    static const ax_u16 platform[] = {'A', 's', 'p', 'e', 'x', 0};
    if (!compare_name(app->name, platform))
      continue;
    if (unicode_name(app->name, 32, m->text, sizeof(m->text)))
      return AX_E_DIRTY;
    struct legacy_app* legacy = allocate(m, sizeof(*legacy));
    if (!legacy)
      return AX_E_RESOURCE;
    legacy->app = app;
    // Extents are checked above; newlib/POSIX do not provide optional Annex K APIs.
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    memcpy(legacy->name, app->name, sizeof(legacy->name));
    struct legacy_app** place = &m->apps;
    while (*place && compare_name((*place)->name, legacy->name) < 0)
      place = &(*place)->next;
    if (*place && !compare_name((*place)->name, legacy->name)) {
      m->scope->backend->release(legacy);
      return AX_E_EXISTS;
    }
    legacy->next = *place;
    *place = legacy;
  }
  return AX_OK;
}
static ax_status typed_stream(struct migration* m, struct legacy_app* app, ax_u32 kind,
                              const char* suffix, struct stream** out) {
  /* Confirm the exact typed service resolves this original name. Then retain
   * its ordinary filename for independent bounded reads after closing it. */
  ax_i32 handle;
  ax_status status = m->stock->typed_open(m->stock->context, kind, app->name, &handle);
  if (status)
    return status;
  if (m->scope->backend->close(handle))
    return AX_E_IO;
  ax_u32 at = 0;
  while (app->name[at]) {
    m->name[at] = app->name[at];
    ++at;
  }
  for (ax_u32 i = 0;; ++i) {
    m->name[at++] = (ax_u8)suffix[i];
    if (!suffix[i])
      break;
  }
  status = named_stream(m, m->name, out);
  /* A typed lookup already proved this exact companion exists. Never turn a
   * disappearing or mismatched raw filename into an optional missing file. */
  return status == AX_E_NOT_FOUND ? AX_E_DIRTY : status;
}
static ax_status app_path(struct migration* m, const struct legacy_app* app, const char* leaf) {
  ax_status status = unicode_name(app->name, 32, m->text, sizeof(m->text));
  if (!status)
    format_path(m, "/System/Migration/Legacy/%s/%s", m->text, leaf);
  return status;
}
static ax_status archive_companion(struct migration* m, struct legacy_app* app, ax_u32 kind,
                                   const char* suffix, const char* leaf) {
  struct stream* stream;
  ax_status status = typed_stream(m, app, kind, suffix, &stream);
  if (status == AX_E_NOT_FOUND)
    return AX_OK;
  if (!status)
    status = app_path(m, app, leaf);
  return status ? status : add_item(m, stream, 0, stream->bytes, m->path, 3, 0);
}
static ax_status workspace_items(struct migration* m, struct legacy_app* app, struct stream* stream,
                                 ax_u32 id, ax_u32 priority) {
  ax_u32 cursor = 60, distribution = 0;
  while (cursor < stream->bytes) {
    if (stream->bytes - cursor < 8)
      return AX_E_DIRTY;
    ax_status status = stream_read(m, stream, cursor, m->buffer, 8);
    if (status)
      return status;
    ax_u32 type = m->buffer[0] | ((ax_u32)m->buffer[1] << 8);
    ax_u32 bytes = get32(m->buffer + 4);
    if (m->buffer[2] || m->buffer[3] || bytes > stream->bytes - cursor - 8 || bytes > 0x7ffffffcu)
      return AX_E_DIRTY;
    ax_u32 padded = (bytes + 3u) & ~3u;
    if (padded > stream->bytes - cursor - 8)
      return AX_E_DIRTY;
    if (padded != bytes) {
      status = stream_read(m, stream, cursor + 8 + bytes, m->buffer, padded - bytes);
      if (status)
        return status;
      for (ax_u32 i = 0; i < padded - bytes; ++i)
        if (m->buffer[i])
          return AX_E_DIRTY;
    }
    if (type == AX_CATALOG_WORKSPACE_TLV) {
      if (bytes < 12)
        return AX_E_DIRTY;
      status = stream_read(m, stream, cursor + 8, m->buffer, 12);
      if (status)
        return status;
      ax_u32 name = get32(m->buffer + 4), data = get32(m->buffer + 8);
      if (get32(m->buffer) != 0x31465357u || !name || name >= AX_PATH_NAME_BYTES ||
          name > bytes - 12 || data != bytes - 12 - name)
        return AX_E_DIRTY;
      status = stream_read(m, stream, cursor + 20, m->text, name);
      if (status)
        return status;
      m->text[name] = 0;
      for (ax_u32 i = 0; i < name; ++i)
        if ((ax_u8)m->text[i] < 32 || strchr("/\\:*?\"<>|", m->text[i]))
          return AX_E_DIRTY;
      if (m->text[name - 1] == '.' || m->text[name - 1] == ' ')
        return AX_E_DIRTY;
      status = unicode_name(app->name, 32, (char*)m->buffer, sizeof(m->buffer));
      if (status)
        return status;
      format_path(m, "/System/Migration/Workspaces/%s/%s", (char*)m->buffer, m->text);
      status = add_item(m, stream, cursor + 20 + name, data, m->path, 2, 0);
      if (!status) {
        format_path(m, "/Data/%08X/%s", id, m->text);
        status = add_item(m, stream, cursor + 20 + name, data, m->path, 0, priority);
      }
      if (status)
        return status;
    } else if (type == AX_CATALOG_DISTRIBUTION_TLV) {
      if (distribution++ || bytes < 128)
        return AX_E_DIRTY;
      status = unicode_name(app->name, 32, m->text, sizeof(m->text));
      if (status)
        return status;
      format_path(m, "/Apps/Imported/%s.axf", m->text);
      status = add_item(m, stream, cursor + 8, bytes, m->path, 0, priority);
      if (status)
        return status;
    }
    cursor += 8 + padded;
  }
  return AX_OK;
}
static ax_status catalog_inventory(struct migration* m) {
  ax_status status = catalog_list(m);
  ax_u32 priority = 1;
  for (struct legacy_app* app = m->apps; app && !status; app = app->next, ++priority) {
    struct stream* stored;
    status = typed_stream(m, app, 2, ".hpapp", &stored);
    if (status)
      break;
    status = app_path(m, app, "stored.hpapp");
    if (!status)
      status = add_item(m, stored, 0, stored->bytes, m->path, 1, 0);
    struct stream* current = stored;
    struct ax_catalog_body* body = app->app->meta.body;
    if (!status && body) {
      if (!ax_catalog_body_valid(body, body->bytes) || body->bytes > 0x7fffffdfu) {
        status = AX_E_DIRTY;
        break;
      }
      current = new_stream(m, 0);
      if (!current) {
        status = AX_E_RESOURCE;
        break;
      }
      current->kind = SOURCE_COMPOSED;
      current->memory = (const ax_u8*)body;
      current->bytes = 28u + body->bytes;
      const struct ax_stock_app_meta* meta = &app->app->meta;
      ax_u32 words[] = {meta->type,   meta->version,      meta->angle, meta->format,
                        meta->digits, meta->complex_mode, body->bytes};
      for (ax_u32 i = 0; i < 7; ++i)
        put32(current->header + i * 4, words[i]);
    }
    if (!status && current->bytes < 60)
      status = AX_E_DIRTY;
    if (!status)
      status = stream_read(m, current, 0, m->buffer, 60);
    if (status)
      break;
    ax_u32 id = get32(m->buffer + 40), body_bytes = get32(m->buffer + 24);
    if (get32(m->buffer) != AX_CATALOG_TYPE || get32(m->buffer + 28) != AX_CATALOG_MAGIC ||
        get32(m->buffer + 32) != AX_CATALOG_SCHEMA || body_bytes != current->bytes - 28 ||
        get32(m->buffer + 36) != body_bytes || get32(m->buffer + 56) != body_bytes - 32 || !id ||
        id > 0x7fffffffu || get32(m->buffer + 52) > AX_CATALOG_GUI) {
      status = AX_E_DIRTY;
      break;
    }
    app->app_id = id;
    status = app_path(m, app, "workspace.hpapp");
    if (!status)
      status = add_item(m, current, 0, current->bytes, m->path, 2, 0);
    if (!status)
      status = workspace_items(m, app, current, id, priority);
    if (!status)
      status = archive_companion(m, app, 7, ".hpappnote", "stored.hpappnote");
    if (!status)
      status = archive_companion(m, app, 8, ".hpappprgm", "stored.hpappprgm");
    struct original_note {
      ax_u32 bytes;
      const ax_u8* data;
    };
    const struct original_note* note = app->app->meta.note;
    struct stream* active;
    if (!status && note) {
      status = memory_stream(m, note->data, note->bytes, &active);
      if (!status)
        status = app_path(m, app, "Note.utf16");
      if (!status)
        status = add_item(m, active, 0, active->bytes, m->path, 2, 0);
    }
    const void* program;
    ax_u32 program_bytes;
    if (!status)
      status = m->stock->program_source(m->stock->context, app->app, &program, &program_bytes);
    if (!status)
      status = memory_stream(m, program, program_bytes, &active);
    if (!status)
      status = app_path(m, app, "Program.utf16");
    if (!status)
      status = add_item(m, active, 0, active->bytes, m->path, 2, 0);
  }
  return status;
}
static ax_i32 next_item(void* context, ax_u32 index, struct ax_environment_item* output) {
  struct migration* m = context;
  struct item* item = m->items;
  while (item && index--)
    item = item->next;
  if (!item)
    return 0;
  *output = (struct ax_environment_item){item->id, item->bytes, item->path};
  return 1;
}
static ax_status read_item(void* context, ax_u32 id, ax_u32 offset, void* output, ax_u32 bytes,
                           ax_u32* count) {
  struct migration* m = context;
  *count = 0;
  for (struct item* item = m->items; item; item = item->next) {
    if (item->id != id)
      continue;
    if (offset > item->bytes)
      return AX_E_RANGE;
    if (bytes > item->bytes - offset)
      bytes = item->bytes - offset;
    ax_status status = stream_read(m, item->stream, item->offset + offset, output, bytes);
    if (!status)
      *count = bytes;
    return status;
  }
  return AX_E_ARGUMENT;
}
static ax_status finish_item(void* context, ax_u32 id) {
  (void)id;
  return close_source(context);
}
static void journal_name(ax_u16 name[16], ax_u32 slot) {
  const char* value = slot ? "AX3MIG1.DAT" : "AX3MIG0.DAT";
  for (ax_u32 i = 0;; ++i) {
    name[i] = (ax_u8)value[i];
    if (!value[i])
      break;
  }
}
static ax_status read_record(struct migration* m, ax_u32 slot, struct journal* record) {
  ax_u16 name[16];
  ax_u8 bytes[32], tail;
  journal_name(name, slot);
  ax_i32 handle = m->scope->backend->open(name, "r");
  if (handle < 0)
    return (ax_u32)handle == 0xf030500cu ? AX_E_NOT_FOUND : AX_E_IO;
  ax_i32 got = m->scope->backend->read(handle, bytes, sizeof(bytes));
  ax_i32 ended = got == sizeof(bytes) ? m->scope->backend->read(handle, &tail, 1) : 1;
  ax_i32 closed = m->scope->backend->close(handle);
  if (got < 0 || ended < 0 || closed)
    return AX_E_IO;
  if (got != sizeof(bytes) || ended || get32(bytes) != JOURNAL_MAGIC || get32(bytes + 4) != 1 ||
      !get32(bytes + 8) || get32(bytes + 8) > 0x7fffffffu || get32(bytes + 12) < JOURNAL_READY ||
      get32(bytes + 12) > JOURNAL_DONE || get32(bytes + 20) || get32(bytes + 24) ||
      crc(bytes, 28) != get32(bytes + 28))
    return AX_E_DIRTY;
  *record = (struct journal){get32(bytes + 8), get32(bytes + 12), get32(bytes + 16), slot};
  return AX_OK;
}
static ax_status read_journal(struct migration* m, struct journal* result) {
  struct journal records[2] = {{0}, {0}};
  ax_status a = read_record(m, 0, &records[0]), b = read_record(m, 1, &records[1]);
  if (a == AX_E_IO || b == AX_E_IO)
    return AX_E_IO;
  if (!a && !b && records[0].generation == records[1].generation)
    return AX_E_DIRTY;
  if (!a || !b) {
    *result = records[a || (!b && records[1].generation > records[0].generation) ? 1 : 0];
    return AX_OK;
  }
  /* No deletion begins before a complete READY record. A missing slot permits
   * retry after a torn first publication; two damaged records fail closed. */
  if (a == AX_E_NOT_FOUND || b == AX_E_NOT_FOUND) {
    *result = (struct journal){0};
    return AX_OK;
  }
  return AX_E_DIRTY;
}
static ax_status write_journal(struct migration* m, struct journal* record, ax_u32 state,
                               ax_u32 receipt) {
  if (record->generation == 0x7fffffffu)
    return AX_E_RANGE;
  ax_u8 bytes[32] = {0};
  ax_u16 name[16];
  struct journal next = {record->generation + 1u, state, receipt,
                         record->generation ? record->slot ^ 1u : 0};
  put32(bytes, JOURNAL_MAGIC);
  put32(bytes + 4, 1);
  put32(bytes + 8, next.generation);
  put32(bytes + 12, state);
  put32(bytes + 16, receipt);
  put32(bytes + 28, crc(bytes, 28));
  journal_name(name, next.slot);
  ax_i32 handle = m->scope->backend->open(name, "w");
  if (handle < 0)
    return AX_E_IO;
  ax_i32 wrote = m->scope->backend->write(handle, bytes, sizeof(bytes));
  ax_i32 closed = m->scope->backend->close(handle);
  if (wrote != sizeof(bytes) || closed || m->scope->backend->sync())
    return AX_E_IO;
  struct journal verified;
  ax_status status = read_record(m, next.slot, &verified);
  if (!status && (verified.generation != next.generation || verified.state != state ||
                  verified.receipt != receipt))
    status = AX_E_IO;
  if (!status)
    *record = next;
  return status;
}
static ax_status compare_archives(struct migration* m) {
  for (struct item* item = m->items; item; item = item->next) {
    if (!item->archive || item->archive == 3)
      continue;
    void* file = 0;
    ax_status status = m->scope->paths->open(m->scope, item->path, AX_PATH_READ, &file);
    if (status)
      return status;
    if (m->scope->paths->size(file) != (ax_i32)item->bytes)
      status = AX_E_DIRTY;
    for (ax_u32 offset = 0; !status && offset < item->bytes;) {
      ax_u32 bytes = item->bytes - offset;
      if (bytes > sizeof(m->buffer))
        bytes = sizeof(m->buffer);
      status = stream_read(m, item->stream, item->offset + offset, m->buffer, bytes);
      ax_u32 read = 0;
      while (!status && read < bytes) {
        ax_i32 got = m->scope->paths->read(file, m->other + read, bytes - read);
        if (got <= 0 || (ax_u32)got > bytes - read)
          status = AX_E_IO;
        else
          read += (ax_u32)got;
      }
      if (!status && memcmp(m->buffer, m->other, bytes))
        status = AX_E_DIRTY;
      offset += bytes;
    }
    ax_status closed = m->scope->paths->close(file);
    ax_status source_closed = close_source(m);
    if (!status)
      status = closed ? closed : source_closed;
    if (status)
      return status;
  }
  return AX_OK;
}

/* The original destructor can recreate App-specific files after deleting them.
 * Persist names before touching the Catalog, and preserve each final rewrite
 * under an independently committed receipt before invoking typed deletion. */
static void retirement_target(const struct migration* m, ax_u32 index, struct legacy_app* app) {
  const ax_u8* record = m->retirement + 16u + index * RETIRE_RECORD_BYTES;
  // Fixed destination extent; newlib does not implement optional Annex K APIs.
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(app, 0, sizeof(*app));
  for (ax_u32 i = 0; i < 32; ++i)
    app->name[i] = (ax_u16)(record[i * 2u] | ((ax_u32)record[i * 2u + 1u] << 8));
  app->app_id = get32(record + 64);
}
static ax_status create_retirement(struct migration* m) {
  ax_u32 count = 0;
  for (struct legacy_app* app = m->apps; app; app = app->next)
    if (++count > RETIRE_LIMIT)
      return AX_E_RANGE;
  ax_u32 bytes = 16u + count * RETIRE_RECORD_BYTES;
  m->retirement = allocate(m, bytes);
  if (!m->retirement)
    return AX_E_RESOURCE;
  m->retirement_count = count;
  put32(m->retirement, RETIRE_PLAN_MAGIC);
  put32(m->retirement + 4, 1);
  put32(m->retirement + 8, count);
  ax_u32 index = 0;
  for (struct legacy_app* app = m->apps; app; app = app->next, ++index) {
    ax_u8* record = m->retirement + 16u + index * RETIRE_RECORD_BYTES;
    for (ax_u32 i = 0; i < 32 && app->name[i]; ++i) {
      record[i * 2u] = (ax_u8)app->name[i];
      record[i * 2u + 1u] = (ax_u8)(app->name[i] >> 8);
    }
    put32(record + 64, app->app_id);
  }
  struct stream* stream;
  ax_status status = memory_stream(m, m->retirement, bytes, &stream);
  return status ? status : add_item(m, stream, 0, bytes, RETIRE_PLAN, 1, 0);
}
static ax_status path_read_exact(struct migration* m, void* file, void* output, ax_u32 bytes) {
  ax_u8* data = output;
  while (bytes) {
    ax_i32 got = m->scope->paths->read(file, data, bytes);
    if (got <= 0 || (ax_u32)got > bytes)
      return AX_E_IO;
    data += got;
    bytes -= (ax_u32)got;
  }
  return AX_OK;
}
static ax_status load_retirement(struct migration* m) {
  void* file = 0;
  ax_status status = m->scope->paths->open(m->scope, RETIRE_PLAN, AX_PATH_READ, &file);
  if (status)
    return status;
  ax_i32 size = m->scope->paths->size(file);
  if (size < 16 || (ax_u32)size > 16u + RETIRE_LIMIT * RETIRE_RECORD_BYTES ||
      ((ax_u32)size - 16u) % RETIRE_RECORD_BYTES)
    status = AX_E_DIRTY;
  if (!status) {
    m->retirement = allocate(m, (ax_u32)size);
    if (!m->retirement)
      status = AX_E_RESOURCE;
  }
  if (!status)
    status = path_read_exact(m, file, m->retirement, (ax_u32)size);
  ax_status closed = m->scope->paths->close(file);
  if (!status)
    status = closed;
  if (status)
    return status;
  const ax_u8* plan = m->retirement;
  ax_u32 count = ((ax_u32)size - 16u) / RETIRE_RECORD_BYTES;
  if (get32(plan) != RETIRE_PLAN_MAGIC || get32(plan + 4) != 1 || get32(plan + 8) != count ||
      get32(plan + 12))
    return AX_E_DIRTY;
  m->retirement_count = count;
  struct legacy_app previous = {0};
  static const ax_u16 platform[] = {'A', 's', 'p', 'e', 'x', 0};
  for (ax_u32 i = 0; i < count; ++i) {
    struct legacy_app app;
    retirement_target(m, i, &app);
    if (!app.app_id || app.app_id > 0x7fffffffu ||
        unicode_name(app.name, 32, m->text, sizeof(m->text)) || !compare_name(app.name, platform) ||
        (i && compare_name(previous.name, app.name) >= 0))
      return AX_E_DIRTY;
    int ended = 0;
    for (ax_u32 j = 0; j < 32; ++j) {
      if (!app.name[j])
        ended = 1;
      else if (ended)
        return AX_E_DIRTY;
    }
    previous = app;
  }
  return AX_OK;
}
static ax_status match_retirement(struct migration* m) {
  ax_u32 index = 0;
  for (struct legacy_app* app = m->apps; app; app = app->next) {
    struct legacy_app target = {0};
    while (index < m->retirement_count) {
      retirement_target(m, index, &target);
      if (compare_name(target.name, app->name) >= 0)
        break;
      ++index;
    }
    if (index == m->retirement_count || compare_name(target.name, app->name) ||
        target.app_id != app->app_id)
      return AX_E_DIRTY;
    app->plan_index = index;
    ++index;
  }
  return AX_OK;
}
static void ledger_name(ax_u16 name[16], ax_u32 slot) {
  const char* value = slot ? "AX3RET1.DAT" : "AX3RET0.DAT";
  for (ax_u32 i = 0;; ++i) {
    name[i] = (ax_u8)value[i];
    if (!value[i])
      break;
  }
}
static ax_status raw_read_exact(struct migration* m, ax_i32 handle, void* output, ax_u32 bytes) {
  ax_u8* data = output;
  while (bytes) {
    ax_i32 got = m->scope->backend->read(handle, data, bytes);
    if (got <= 0 || (ax_u32)got > bytes)
      return AX_E_IO;
    data += got;
    bytes -= (ax_u32)got;
  }
  return AX_OK;
}
static ax_status read_ledger_slot(struct migration* m, ax_u32 slot, ax_u32 receipt, ax_u8** output,
                                  ax_u32* length) {
  *output = 0;
  *length = 0;
  ax_u16 name[16];
  ledger_name(name, slot);
  ax_i32 handle = m->scope->backend->open(name, "r");
  if (handle < 0)
    return (ax_u32)handle == 0xf030500cu ? AX_E_NOT_FOUND : AX_E_IO;
  ax_i32 size = m->scope->backend->size(handle);
  ax_status status = AX_OK;
  if (size < 32 || (ax_u32)size > 32u + m->retirement_count * 32u || ((ax_u32)size - 32u) % 8u)
    status = AX_E_DIRTY;
  ax_u8* data = status ? 0 : allocate(m, (ax_u32)size);
  if (!status && !data)
    status = AX_E_RESOURCE;
  if (!status)
    status = raw_read_exact(m, handle, data, (ax_u32)size);
  if (m->scope->backend->close(handle) && !status)
    status = AX_E_IO;
  if (!status) {
    ax_u32 count = ((ax_u32)size - 32u) / 8u;
    if (get32(data) != RETIRE_LEDGER_MAGIC || get32(data + 4) != 1 || !get32(data + 8) ||
        get32(data + 8) > 0x7fffffffu || get32(data + 8) != count || get32(data + 12) != receipt ||
        get32(data + 16) != count || get32(data + 20) != m->retirement_count || get32(data + 24) ||
        crc(data, (ax_u32)size - 4u) != get32(data + size - 4))
      status = AX_E_DIRTY;
    for (ax_u32 i = 0; !status && i < count; ++i) {
      ax_u32 key = get32(data + 28u + i * 8u);
      if (key >= m->retirement_count * 4u || (i && get32(data + 28u + (i - 1u) * 8u) >= key))
        status = AX_E_DIRTY;
    }
  }
  if (status) {
    if (data)
      m->scope->backend->release(data);
    return status;
  }
  *output = data;
  *length = (ax_u32)size;
  return AX_OK;
}
static ax_status load_ledger(struct migration* m, ax_u32 receipt) {
  ax_u8* data[2] = {0, 0};
  ax_u32 bytes[2] = {0, 0};
  ax_status a = read_ledger_slot(m, 0, receipt, &data[0], &bytes[0]);
  ax_status b = read_ledger_slot(m, 1, receipt, &data[1], &bytes[1]);
  ax_status status = AX_OK;
  if (a == AX_E_IO || b == AX_E_IO)
    status = AX_E_IO;
  else if (a == AX_E_RESOURCE || b == AX_E_RESOURCE)
    status = AX_E_RESOURCE;
  else if (!a && !b && get32(data[0] + 8) == get32(data[1] + 8))
    status = AX_E_DIRTY;
  else if (!a || !b) {
    ax_u32 slot = a || (!b && get32(data[1] + 8) > get32(data[0] + 8)) ? 1u : 0u;
    if (!a && !b) {
      const ax_u8* newer = data[slot];
      const ax_u8* older = data[slot ^ 1u];
      ax_u32 old_count = get32(older + 16), new_count = get32(newer + 16), next = 0;
      if (new_count != old_count + 1u)
        status = AX_E_DIRTY;
      for (ax_u32 i = 0; !status && i < old_count; ++i) {
        const ax_u8* record = older + 28u + i * 8u;
        while (next < new_count && get32(newer + 28u + next * 8u) < get32(record))
          ++next;
        if (next == new_count || memcmp(newer + 28u + next * 8u, record, 8))
          status = AX_E_DIRTY;
      }
    }
    if (!status) {
      m->ledger = data[slot];
      m->ledger_bytes = bytes[slot];
      m->ledger_slot = slot;
      data[slot] = 0;
    }
  } else if (a != AX_E_NOT_FOUND && b != AX_E_NOT_FOUND)
    status = AX_E_DIRTY;
  /* A torn first ledger cannot authorize a deletion: only a fully synced,
   * independently reread slot is used by commit_ledger below. */
  for (ax_u32 i = 0; i < 2; ++i)
    if (data[i])
      m->scope->backend->release(data[i]);
  if (!status && m->ledger) {
    /* A readable cached record may come from a failed prior sync in this same
     * boot. Flush and reread its exact identity before authorizing deletion. */
    if (m->scope->backend->sync())
      status = AX_E_IO;
    ax_u8* verified = 0;
    ax_u32 verified_bytes = 0;
    if (!status)
      status = read_ledger_slot(m, m->ledger_slot, receipt, &verified, &verified_bytes);
    if (!status &&
        (verified_bytes != m->ledger_bytes || memcmp(verified, m->ledger, m->ledger_bytes)))
      status = AX_E_DIRTY;
    if (verified)
      m->scope->backend->release(verified);
  }
  return status;
}
static int ledger_receipt(const struct migration* m, ax_u32 key, ax_u32* receipt) {
  ax_u32 count = m->ledger ? get32(m->ledger + 16) : 0;
  for (ax_u32 i = 0; i < count; ++i)
    if (get32(m->ledger + 28u + i * 8u) == key) {
      *receipt = get32(m->ledger + 32u + i * 8u);
      return 1;
    }
  return 0;
}
static ax_status commit_ledger(struct migration* m, ax_u32 base, ax_u32 key, ax_u32 receipt) {
  ax_u32 prior;
  if (ledger_receipt(m, key, &prior))
    return prior == receipt ? AX_OK : AX_E_DIRTY;
  ax_u32 generation = m->ledger ? get32(m->ledger + 8) : 0;
  ax_u32 count = m->ledger ? get32(m->ledger + 16) : 0;
  if (generation == 0x7fffffffu || key >= m->retirement_count * 4u ||
      count >= m->retirement_count * 4u)
    return AX_E_RANGE;
  ax_u32 bytes = 32u + (count + 1u) * 8u;
  ax_u8* data = allocate(m, bytes);
  if (!data)
    return AX_E_RESOURCE;
  put32(data, RETIRE_LEDGER_MAGIC);
  put32(data + 4, 1);
  put32(data + 8, generation + 1u);
  put32(data + 12, base);
  put32(data + 16, count + 1u);
  put32(data + 20, m->retirement_count);
  ax_u32 from = 0;
  int inserted = 0;
  for (ax_u32 to = 0; to <= count; ++to) {
    ax_u8* record = data + 28u + to * 8u;
    if (!inserted && (from == count || get32(m->ledger + 28u + from * 8u) > key)) {
      put32(record, key);
      put32(record + 4, receipt);
      inserted = 1;
    } else {
      // Both record arrays were length-checked; from is below the prior count.
      // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
      memcpy(record, m->ledger + 28u + from * 8u, 8);
      ++from;
    }
  }
  put32(data + bytes - 4u, crc(data, bytes - 4u));
  ax_u32 slot = generation ? m->ledger_slot ^ 1u : 0u;
  ax_u16 name[16];
  ledger_name(name, slot);
  ax_i32 handle = m->scope->backend->open(name, "w");
  ax_status status = handle < 0 ? AX_E_IO : AX_OK;
  for (ax_u32 offset = 0; !status && offset < bytes;) {
    ax_i32 wrote = m->scope->backend->write(handle, data + offset, bytes - offset);
    if (wrote <= 0 || (ax_u32)wrote > bytes - offset)
      status = AX_E_IO;
    else
      offset += (ax_u32)wrote;
  }
  if (handle >= 0 && m->scope->backend->close(handle) && !status)
    status = AX_E_IO;
  if (!status && m->scope->backend->sync())
    status = AX_E_IO;
  ax_u8* verified = 0;
  ax_u32 verified_bytes = 0;
  if (!status)
    status = read_ledger_slot(m, slot, base, &verified, &verified_bytes);
  if (!status && (verified_bytes != bytes || memcmp(data, verified, bytes)))
    status = AX_E_IO;
  if (!status) {
    if (m->ledger)
      m->scope->backend->release(m->ledger);
    m->ledger = verified;
    m->ledger_bytes = verified_bytes;
    m->ledger_slot = slot;
    verified = 0;
  }
  if (verified)
    m->scope->backend->release(verified);
  m->scope->backend->release(data);
  return status;
}
static ax_status retirement_paths(struct migration* m, ax_u32 key, char target[RETIRE_PATH_BYTES],
                                  char receipt[RETIRE_PATH_BYTES]) {
  if (key >= m->retirement_count * 4u)
    return AX_E_RANGE;
  int before = key >= m->retirement_count * 2u;
  ax_u32 target_key = before ? key - m->retirement_count * 2u : key;
  struct legacy_app app;
  retirement_target(m, target_key / 2u, &app);
  const char* leaf = before ? (key & 1u ? "retiring.hpappprgm" : "retiring.hpappnote")
                            : (key & 1u ? "retired.hpappprgm" : "retired.hpappnote");
  ax_status status = app_path(m, &app, leaf);
  if (!status)
    status = m->path_error;
  ax_u32 bytes = (ax_u32)strlen(m->path);
  if (!status && bytes >= RETIRE_PATH_BYTES)
    status = AX_E_RANGE;
  if (status)
    return status;
  // The terminator fits in the checked RETIRE_PATH_BYTES destination extent.
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(target, m->path, bytes + 1u);
  format_path(m, "/System/Migration/Retirement/%08X.bin", 0x80000000u | key);
  if (m->path_error)
    return m->path_error;
  bytes = (ax_u32)strlen(m->path);
  if (bytes >= RETIRE_PATH_BYTES)
    return AX_E_RANGE;
  // The terminator fits in the checked RETIRE_PATH_BYTES destination extent.
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memcpy(receipt, m->path, bytes + 1u);
  return AX_OK;
}
static ax_status verify_ledger(struct migration* m) {
  ax_u32 count = m->ledger ? get32(m->ledger + 16) : 0;
  for (ax_u32 i = 0; i < count; ++i) {
    ax_u32 key = get32(m->ledger + 28u + i * 8u);
    char target[RETIRE_PATH_BYTES], receipt[RETIRE_PATH_BYTES];
    ax_status status = retirement_paths(m, key, target, receipt);
    struct ax_environment_report report;
    if (!status)
      status = ax_environment_verify_receipt_at(m->scope, receipt, target, &report);
    if (!status && (report.matched != 1 || report.receipt_crc != get32(m->ledger + 32u + i * 8u)))
      status = AX_E_DIRTY;
    if (status)
      return status;
  }
  return AX_OK;
}
struct retired_source {
  struct migration* migration;
  struct stream* stream;
  ax_u32 id;
  const char* path;
};
static ax_i32 retired_next(void* context, ax_u32 index, struct ax_environment_item* output) {
  struct retired_source* source = context;
  if (index)
    return 0;
  *output = (struct ax_environment_item){source->id, source->stream->bytes, source->path};
  return 1;
}
static ax_status retired_read(void* context, ax_u32 id, ax_u32 offset, void* data, ax_u32 bytes,
                              ax_u32* count) {
  struct retired_source* source = context;
  *count = 0;
  if (id != source->id || offset > source->stream->bytes)
    return AX_E_ARGUMENT;
  if (bytes > source->stream->bytes - offset)
    bytes = source->stream->bytes - offset;
  ax_status status = stream_read(source->migration, source->stream, offset, data, bytes);
  if (!status)
    *count = bytes;
  return status;
}
static ax_status retired_finish(void* context, ax_u32 id) {
  struct retired_source* source = context;
  if (id != source->id)
    return AX_E_ARGUMENT;
  return close_source(source->migration);
}
static ax_status require_absent(struct migration* m, ax_u32 kind, const ax_u16* name) {
  ax_i32 handle;
  ax_status status = m->stock->typed_open(m->stock->context, kind, name, &handle);
  if (status == AX_E_NOT_FOUND)
    return AX_OK;
  if (status)
    return status;
  return m->scope->backend->close(handle) ? AX_E_IO : AX_E_DIRTY;
}
static ax_status no_uncommitted_backup(struct migration* m, ax_u32 key) {
  char target[RETIRE_PATH_BYTES], receipt[RETIRE_PATH_BYTES];
  ax_status status = retirement_paths(m, key, target, receipt);
  if (status)
    return status;
  /* A fallback ledger must not silently forget a formerly committed deletion.
   * An absent source with unbound backup artifacts needs recovery, not DONE. */
  const char* paths[] = {target, receipt};
  struct ax_path_info info;
  for (ax_u32 i = 0; i < 5; ++i) {
    const char* path;
    if (i < 2)
      path = paths[i];
    else if (i == 4) {
      format_path(m, "%s.pending", receipt);
      if (m->path_error)
        return m->path_error;
      path = m->path;
    } else {
      format_path(
          m, i == 2 ? "/System/Migration/Claims/%08X.bin" : "/System/Migration/Staging/%08X.part",
          0x80000000u | key);
      if (m->path_error)
        return m->path_error;
      path = m->path;
    }
    status = m->scope->paths->stat(m->scope, path, &info);
    if (status != AX_E_NOT_FOUND)
      return status ? status : AX_E_DIRTY;
  }
  return AX_OK;
}
static ax_status check_removed_pre_backups(struct migration* m) {
  struct legacy_app* app = m->apps;
  for (ax_u32 index = 0; index < m->retirement_count; ++index) {
    int live = app && app->plan_index == index && app->app;
    if (app && app->plan_index == index)
      app = app->next;
    if (live)
      continue;
    for (ax_u32 companion = 0; companion < 2; ++companion) {
      ax_u32 key = m->retirement_count * 2u + index * 2u + companion, receipt;
      if (!ledger_receipt(m, key, &receipt)) {
        ax_status status = no_uncommitted_backup(m, key);
        if (status)
          return status;
      }
    }
  }
  return AX_OK;
}
static ax_status retire_companion(struct migration* m, ax_u32 key, ax_u32 base) {
  int before = key >= m->retirement_count * 2u;
  ax_u32 target_key = before ? key - m->retirement_count * 2u : key;
  struct legacy_app app;
  retirement_target(m, target_key / 2u, &app);
  ax_u32 kind = key & 1u ? 8u : 7u;
  ax_u32 committed = 0;
  int exists = ledger_receipt(m, key, &committed);
  struct stream* stream;
  ax_status status = typed_stream(m, &app, kind, key & 1u ? ".hpappprgm" : ".hpappnote", &stream);
  if (status == AX_E_NOT_FOUND)
    return exists ? AX_OK : no_uncommitted_backup(m, key);
  if (status)
    return status;
  char target[RETIRE_PATH_BYTES], receipt[RETIRE_PATH_BYTES];
  status = retirement_paths(m, key, target, receipt);
  if (status)
    return status;
  struct retired_source context = {m, stream, 0x80000000u | key, target};
  const struct ax_environment_source source = {&context, retired_next, retired_read,
                                               retired_finish};
  struct ax_environment_report report;
  if (!exists)
    status = ax_environment_migrate_to(m->scope, &source, receipt, &report);
  if (!status)
    status = ax_environment_verify_at(m->scope, &source, receipt, &report);
  if (!status && exists && report.receipt_crc != committed)
    status = AX_E_DIRTY;
  if (!status && !exists)
    status = commit_ledger(m, base, key, report.receipt_crc);
  if (before)
    return status;
  /* No source unlink is reachable until both the exact-byte receipt and its
   * protected ledger identity have been flushed and independently reread. */
  if (!status)
    status = m->stock->typed_remove(m->stock->context, kind, app.name);
  if (!status)
    status = require_absent(m, kind, app.name);
  if (!status && m->scope->backend->sync())
    status = AX_E_IO;
  return status;
}
static ax_status retire(struct migration* m, ax_u32 receipt) {
  ax_status status = load_ledger(m, receipt);
  if (!status)
    status = verify_ledger(m);
  if (!status)
    status = check_removed_pre_backups(m);
  if (!status && m->apps)
    status = m->stock->select_platform(m->stock->context);
  if (status)
    return status;
  for (struct legacy_app* app = m->apps; app; app = app->next) {
    int member = 0;
    for (ax_u32 i = 0, count = m->stock->count(m->stock->context); i < count; ++i)
      if (m->stock->at(m->stock->context, i) == app->app)
        member = 1;
    if (!member || app->app->meta.type != AX_CATALOG_TYPE ||
        compare_name(app->app->name, app->name) ||
        (app->app->meta.body && app->app->meta.body->app_id != app->app_id))
      return AX_E_DIRTY;
    /* A previous destructor may have rewritten this still-live App's raw
     * companion. Preserve its current bytes before this App's own destructor
     * can replace them, without changing the original migration archive. */
    for (ax_u32 companion = 0; companion < 2; ++companion) {
      ax_u32 key = m->retirement_count * 2u + app->plan_index * 2u + companion;
      status = retire_companion(m, key, receipt);
      if (status)
        return status;
    }
    struct ax_stock_app* retired = app->app;
    m->stock->remove(m->stock->context, retired);
    app->app = 0;
    for (ax_u32 i = 0, count = m->stock->count(m->stock->context); i < count; ++i) {
      struct ax_stock_app* current = m->stock->at(m->stock->context, i);
      if (!current || current == retired || !compare_name(current->name, app->name))
        return AX_E_DIRTY;
    }
    status = require_absent(m, 2, app->name);
    if (!status && m->scope->backend->sync())
      status = AX_E_IO;
    if (status)
      return status;
  }
  /* Complete every destructor before final companion snapshots. A later App
   * destructor must not rewrite an already cleaned Program behind our back. */
  status = check_removed_pre_backups(m);
  if (status)
    return status;
  for (ax_u32 i = 0; i < m->retirement_count; ++i) {
    struct legacy_app app;
    retirement_target(m, i, &app);
    status = require_absent(m, 2, app.name);
    if (status)
      return status;
    for (ax_u32 companion = 0; companion < 2; ++companion) {
      status = retire_companion(m, i * 2u + companion, receipt);
      if (status)
        return status;
    }
  }
  for (ax_u32 i = 0; i < m->retirement_count; ++i) {
    struct legacy_app app;
    retirement_target(m, i, &app);
    const ax_u32 kinds[] = {2, 7, 8};
    for (ax_u32 j = 0; j < 3; ++j) {
      status = require_absent(m, kinds[j], app.name);
      if (status)
        return status;
    }
  }
  return AX_OK;
}

ax_status ax_native_environment_prepare(struct ax_service_scope* scope, const struct axl_io* io,
                                        const struct ax_native_legacy_backend* stock) {
  if (!ax_resource_scope(scope) || !scope->paths || !scope->backend->seek ||
      !scope->backend->size || !scope->backend->sync || !io || !stock || !stock->count ||
      !stock->at || !stock->typed_open || !stock->program_source || !stock->select_platform ||
      !stock->remove || !stock->typed_remove || !scope->backend->write)
    return AX_E_ARGUMENT;
  struct migration* m = scope->backend->allocate(sizeof(*m));
  if (!m)
    return AX_E_RESOURCE;
  // Extents are checked above; newlib/POSIX do not provide optional Annex K APIs.
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(m, 0, sizeof(*m));
  m->scope = scope;
  m->io = io;
  m->stock = stock;
  m->handle = -1;
  struct journal journal;
  ax_status status = read_journal(m, &journal);
  if (!status && journal.state) {
    /* A same-boot retry must not mistake a readable but unsynced READY record
     * for a durable grant. Confirm the selected identity after the barrier. */
    if (scope->backend->sync())
      status = AX_E_IO;
    struct journal verified;
    if (!status)
      status = read_journal(m, &verified);
    if (!status && (verified.generation != journal.generation || verified.state != journal.state ||
                    verified.receipt != journal.receipt || verified.slot != journal.slot))
      status = AX_E_DIRTY;
  }
  struct ax_storage_status disk;
  if (!status) {
    status = ax_storage_services.status(scope, &disk);
    if (status == AX_E_NOT_FOUND) {
      /* A missing mount is not proof of first installation: the selected
       * alternate, a torn journal or a completed migration may still exist.
       * Never replace that evidence with an empty volume. */
      status = ax_services_volume_creation_check(scope);
      if (!status)
        status = AX_MIGRATION_NEEDS_VOLUME;
    }
  }
  if (!status) {
    /* Existing exchange volumes also become primary filesystems. Complete
     * their layout before retirement, including an already-DONE migration.
     * Only missing directories are created; conflicting files and recovery
     * ownership remain visible errors, never permission to replace data. */
    struct ax_exchange* volume;
    status = ax_exchange_scope_volume(scope, &volume);
    if (!status)
      status = ax_exchange_prepare_primary(volume);
  }
  if (!status && journal.state == JOURNAL_DONE)
    goto done;
  if (status)
    goto done;
  status = private_inventory(m);
  if (!status) {
    int32_t loaded = axl_enumerate(io, &ax_services, bank_visitor, m);
    status = loaded ? loaded == AXL_E_RESOURCE ? AX_E_RESOURCE : AX_E_DIRTY : AX_OK;
  }
  if (!status)
    status = catalog_inventory(m);
  if (!status && !journal.state)
    status = create_retirement(m);
  if (!status)
    status = close_source(m);
  struct ax_environment_report report;
  const struct ax_environment_source source = {m, next_item, read_item, finish_item};
  if (!status && !journal.state) {
    status = ax_environment_migrate(scope, &source, &report);
    if (!status)
      status = ax_environment_verify(scope, &source, &report);
    if (!status)
      status = write_journal(m, &journal, JOURNAL_READY, report.receipt_crc);
  }
  if (!status)
    status = ax_environment_verify_receipt_at(scope, AX_ENVIRONMENT_RECEIPT, RETIRE_PLAN, &report);
  if (!status && report.receipt_crc != journal.receipt)
    status = AX_E_DIRTY;
  if (!status && !m->retirement)
    status = load_retirement(m);
  if (!status)
    status = match_retirement(m);
  if (!status)
    status = compare_archives(m);
  if (!status)
    status = retire(m, journal.receipt);
  if (!status)
    status = write_journal(m, &journal, JOURNAL_DONE, journal.receipt);
done:
  dispose(m);
  scope->backend->release(m);
  return status;
}
