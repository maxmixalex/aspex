#include "stock_profile.h"
#include "ax_catalog.h"
#include "stock_memory.h"
#include "stock_storage.h"

/* All file operations are performed by the original OS. typed_open appends
 * .hpapp and performs the same data-directory setup as original Save As. */
static int typed_open(const uint16_t* name, int32_t* handle, int write) {
  return ((int (*)(uint32_t, const uint16_t*, int32_t*, int))AX_STOCK(TYPED_FILE_OPEN))(
      2, name, handle, write);
}
static int note_open(const uint16_t* name, int32_t* handle, int write) {
  return ((int (*)(uint32_t, const uint16_t*, int32_t*, int))AX_STOCK(TYPED_FILE_OPEN))(
      7, name, handle, write);
}
static int32_t file_read(int32_t h, void* p, uint32_t n) {
  return ((int32_t (*)(int32_t, void*, uint32_t))AX_STOCK(FILE_READ))(h, p, n);
}
static int32_t file_write(int32_t h, const void* p, uint32_t n) {
  return ((int32_t (*)(int32_t, const void*, uint32_t))AX_STOCK(FILE_WRITE))(h, p, n);
}
static int32_t file_close(int32_t h) {
  return ((int32_t (*)(int32_t))AX_STOCK(FILE_CLOSE))(h);
}
static void* allocate(uint32_t n) {
  return ax_stock_allocate(n);
}
static void release(void* p) {
  ax_stock_release(p);
}
static uint8_t* manager(void) {
  return ax_catalog_stock_manager();
}
static uint32_t app_count(void) {
  uint8_t* m = manager();
  return m ? *(uint32_t*)(m + 0x370) : 0;
}
static struct ax_stock_app** app_array(void) {
  uint8_t* m = manager();
  return m ? *(struct ax_stock_app***)(m + 0x1c) : 0;
}
static void bytes_copy(void* dst, const void* src, uint32_t n) {
  uint8_t* d = dst;
  const uint8_t* s = src;
  while (n--)
    *d++ = *s++;
}
static int bytes_equal(const void* a, const void* b, uint32_t n) {
  const uint8_t *x = a, *y = b;
  while (n--)
    if (*x++ != *y++)
      return 0;
  return 1;
}
#define WORKSPACE_MAGIC 0x31465357u /* WSF1 */
struct metadata_record {
  uint32_t start, total, type, bytes;
  const uint8_t* payload;
};
static uint32_t read_u32(const uint8_t* p) {
  return p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}
static void write_u32(uint8_t* p, uint32_t value) {
  for (uint32_t i = 0; i < 4; ++i)
    p[i] = (uint8_t)(value >> (8 * i));
}
static int next_metadata(const uint8_t* data, uint32_t bytes, uint32_t* cursor,
                         struct metadata_record* record) {
  uint32_t at = *cursor;
  if (at == bytes)
    return 0;
  if (at > bytes || bytes - at < 8)
    return -1;
  uint32_t length = read_u32(data + at + 4);
  if (data[at + 2] || data[at + 3] || length > bytes - at - 8 || length > UINT32_MAX - 3)
    return -1;
  uint32_t padded = (length + 3u) & ~3u;
  if (padded > bytes - at - 8)
    return -1;
  for (uint32_t i = length; i < padded; ++i)
    if (data[at + 8 + i])
      return -1;
  *record = (struct metadata_record){at, 8 + padded, data[at] | ((uint32_t)data[at + 1] << 8),
                                     length, data + at + 8};
  *cursor = at + record->total;
  return 1;
}
static int32_t distribution_bytes(const uint8_t* data, uint32_t bytes,
                                  struct metadata_record* found) {
  *found = (struct metadata_record){0};
  uint32_t cursor = 0;
  struct metadata_record record;
  int step;
  while ((step = next_metadata(data, bytes, &cursor, &record)) > 0) {
    if (record.type != AX_CATALOG_DISTRIBUTION_TLV)
      continue;
    if (found->total || record.bytes < 128u)
      return AX_CATALOG_STATE;
    *found = record;
  }
  return step < 0 ? AX_CATALOG_STATE : !!found->total;
}
static int32_t distribution_record(const struct ax_catalog_body* body,
                                   struct metadata_record* found) {
  return distribution_bytes((const uint8_t*)(body + 1), body->metadata_bytes, found);
}
/* Catalog-private records never come from an AXF package. A record contains
 * WSF1, UTF-8 name byte count, data byte count, name bytes and data bytes.
 * Its ordinary TLV padding is zero. No name hash or mutable-name identity is
 * used: the original App owns and serializes the complete record. */
static int workspace_metadata(const uint8_t* data, uint32_t bytes, const char* name,
                              uint32_t name_bytes, struct metadata_record* match,
                              uint32_t* private_bytes) {
  uint32_t cursor = 0;
  struct metadata_record record;
  int step, found = 0;
  *private_bytes = 0;
  if (match)
    *match = (struct metadata_record){0};
  while ((step = next_metadata(data, bytes, &cursor, &record)) > 0) {
    if (record.type != AX_CATALOG_WORKSPACE_TLV)
      continue;
    if (record.bytes < 12 || read_u32(record.payload) != WORKSPACE_MAGIC)
      return AX_CATALOG_STATE;
    uint32_t leaf_bytes = read_u32(record.payload + 4);
    if (!leaf_bytes || leaf_bytes > record.bytes - 12 ||
        read_u32(record.payload + 8) != record.bytes - 12 - leaf_bytes)
      return AX_CATALOG_STATE;
    for (uint32_t i = 0; i < leaf_bytes; ++i)
      if (!record.payload[12 + i])
        return AX_CATALOG_STATE;
    /* Reject ambiguous names even when the caller is validating the whole
     * body rather than opening one file. Earlier records have already passed
     * their extent checks, so no unchecked name is dereferenced here. */
    uint32_t previous_cursor = 0;
    struct metadata_record previous;
    while (previous_cursor < record.start &&
           next_metadata(data, bytes, &previous_cursor, &previous) > 0)
      if (previous.type == AX_CATALOG_WORKSPACE_TLV &&
          read_u32(previous.payload + 4) == leaf_bytes &&
          bytes_equal(previous.payload + 12, record.payload + 12, leaf_bytes))
        return AX_CATALOG_STATE;
    *private_bytes += record.total;
    if (name && match && leaf_bytes == name_bytes &&
        bytes_equal(record.payload + 12, name, name_bytes)) {
      if (found++)
        return AX_CATALOG_STATE;
      *match = record;
    }
  }
  return step < 0 ? AX_CATALOG_STATE : AX_CATALOG_OK;
}
static struct ax_catalog_body* loaded_body(struct ax_stock_app* app) {
  if (!app->meta.body) {
    /* The stock lazy loader rereads settings; preserve pending user edits. */
    uint32_t angle = app->meta.angle, format = app->meta.format;
    uint32_t digits = app->meta.digits, complex_mode = app->meta.complex_mode;
    ((void (*)(struct ax_stock_app*))AX_STOCK(APP_LOAD_BODY))(app);
    app->meta.angle = angle;
    app->meta.format = format;
    app->meta.digits = digits;
    app->meta.complex_mode = complex_mode;
  }
  return app->meta.body && ax_catalog_body_valid(app->meta.body, app->meta.body->bytes)
             ? app->meta.body
             : 0;
}
static struct ax_catalog_body* workspace_body(struct ax_stock_app* selected) {
  struct ax_stock_app** apps = app_array();
  for (uint32_t i = 0, n = app_count(); apps && i < n; ++i)
    if (apps[i] == selected)
      return selected->meta.type == AX_CATALOG_TYPE ? loaded_body(selected) : 0;
  return 0;
}
uint32_t ax_catalog_workspace_id(struct ax_stock_app* selected) {
  struct ax_catalog_body* body = workspace_body(selected);
  return body ? body->app_id : 0;
}
int32_t ax_catalog_parse_distribution(const void* source, uint32_t body_bytes,
                                      struct ax_catalog_body* body, const uint8_t** data,
                                      uint32_t* bytes) {
  if (!body || !data || !bytes)
    return AX_CATALOG_ARGUMENT;
  *data = 0;
  *bytes = 0;
  if (!source || body_bytes < sizeof(*body) || body_bytes > INT32_MAX)
    return AX_CATALOG_STATE;
  bytes_copy(body, source, sizeof(*body));
  if (!ax_catalog_body_valid(body, body_bytes) || !body->app_id || body->app_id > INT32_MAX ||
      !body->app_version || body->app_version > INT32_MAX)
    return AX_CATALOG_STATE;
  const uint8_t* metadata = (const uint8_t*)source + sizeof(*body);
  uint32_t private_bytes;
  if (workspace_metadata(metadata, body->metadata_bytes, 0, 0, 0, &private_bytes))
    return AX_CATALOG_STATE;
  struct metadata_record record;
  int32_t status = distribution_bytes(metadata, body->metadata_bytes, &record);
  if (status == 1) {
    *data = record.payload;
    *bytes = record.bytes;
  }
  return status;
}
int32_t ax_catalog_body_distribution(const struct ax_catalog_body* body, uint32_t body_bytes,
                                     const uint8_t** data, uint32_t* bytes) {
  struct ax_catalog_body header;
  return ax_catalog_parse_distribution(body, body_bytes, &header, data, bytes);
}
int32_t ax_catalog_distribution(struct ax_stock_app* app, const uint8_t** data, uint32_t* bytes) {
  struct ax_catalog_body* body = workspace_body(app);
  return ax_catalog_body_distribution(body, body ? body->bytes : 0, data, bytes);
}
int32_t ax_catalog_transfer_parts(struct ax_stock_app* app, const uint8_t** note,
                                  uint32_t* note_bytes, const uint8_t** program,
                                  uint32_t* program_bytes) {
  if (!note || !note_bytes || !program || !program_bytes || !workspace_body(app))
    return AX_CATALOG_ARGUMENT;
  *note = 0;
  *note_bytes = 0;
  *program = 0;
  *program_bytes = 0;
  if (!app->meta.note)
    ((void (*)(struct ax_stock_app*))AX_STOCK(APP_SAVE))(app);
  struct original_note {
    uint32_t bytes;
    const uint8_t* data;
  };
  const struct original_note* original = app->meta.note;
  if (!original || (original->bytes && !original->data) || original->bytes > INT32_MAX ||
      (original->bytes & 1u))
    return AX_CATALOG_STATE;
  const uint16_t* source = ((const uint16_t* (*)(void*))AX_STOCK(PROGRAM_SOURCE))(app->program);
  /* The original Program getter uses NULL for an empty associated Program.
   * Its UTF-16 length helper is explicitly NULL-safe (19D44A); the original
   * App sender uses this same pair at 13F7A2. Empty is a valid section. */
  uint32_t units = ((uint32_t (*)(const uint16_t*))AX_STOCK(UTF16_LENGTH))(source);
  if (units > INT32_MAX / 2u)
    return AX_CATALOG_STATE;
  *note = original->data;
  *note_bytes = original->bytes;
  *program = (const uint8_t*)source;
  *program_bytes = units * 2u;
  return AX_CATALOG_OK;
}
static struct ax_stock_app* lookup_name(const uint16_t* name) {
  return ((struct ax_stock_app * (*)(void*, const uint16_t*)) AX_STOCK(APP_FIND))(manager(), name);
}
int ax_catalog_name_valid(const uint16_t* name) {
  if (!name || !*name || *name == '&')
    return 0;
  uint32_t units = 0;
  while (units <= AX_CATALOG_NAME_UNITS && name[units]) {
    uint32_t c = name[units];
    if (c < 32u || c == '/' || c == '\\' || c == ':' || c == '*' || c == '?' || c == '"' ||
        c == '<' || c == '>' || c == '|')
      return 0;
    if (c >= 0xDC00u && c <= 0xDFFFu &&
        (!units || name[units - 1u] < 0xD800u || name[units - 1u] > 0xDBFFu))
      return 0;
    if (units && name[units - 1u] >= 0xD800u && name[units - 1u] <= 0xDBFFu &&
        (c < 0xDC00u || c > 0xDFFFu))
      return 0;
    ++units;
  }
  return units <= AX_CATALOG_NAME_UNITS && name[units - 1u] != ' ' && name[units - 1u] != '.' &&
         !(name[units - 1u] >= 0xD800u && name[units - 1u] <= 0xDBFFu);
}
struct ax_stock_app* ax_catalog_find_name(const uint16_t* name) {
  return manager() && ax_catalog_name_valid(name) ? lookup_name(name) : 0;
}
static void delete_app(struct ax_stock_app* app) {
  ((void (*)(void*, struct ax_stock_app*))AX_STOCK(APP_REMOVE))(manager(), app);
}

/* Decode a bounded UTF-8 metadata slice into the actual stock App-name
 * representation. Reserved path characters are replaced, never interpreted
 * as directories. A supplementary character is kept only as a whole pair. */
uint32_t ax_catalog_name_utf16(uint16_t out[32], const char* text, uint32_t bytes) {
  uint32_t in = 0, n = 0;
  while (text && in < bytes && n < AX_CATALOG_NAME_UNITS) {
    uint32_t c = (uint8_t)text[in++], need = 0, min = 0;
    if (c >= 0xc2 && c <= 0xdf) {
      c &= 31;
      need = 1;
      min = 0x80;
    } else if (c >= 0xe0 && c <= 0xef) {
      c &= 15;
      need = 2;
      min = 0x800;
    } else if (c >= 0xf0 && c <= 0xf4) {
      c &= 7;
      need = 3;
      min = 0x10000;
    } else if (c >= 0x80)
      c = 0xfffd;
    if (need) {
      uint32_t at = in, ok = need <= bytes - in;
      for (uint32_t j = 0; ok && j < need; ++j) {
        uint32_t q = (uint8_t)text[in + j];
        if ((q & 0xc0) != 0x80)
          ok = 0;
        else
          c = (c << 6) | (q & 63);
      }
      if (!ok || c < min || c > 0x10ffff || (c >= 0xd800 && c <= 0xdfff)) {
        c = 0xfffd;
        in = at;
      } else
        in += need;
    }
    if (c < 32 || c == '/' || c == '\\' || c == ':' || c == '*' || c == '?' || c == '"' ||
        c == '<' || c == '>' || c == '|' || (!n && c == '&'))
      c = '_';
    if (c >= 0x10000) {
      if (n + 2 > AX_CATALOG_NAME_UNITS)
        break;
      c -= 0x10000;
      out[n++] = (uint16_t)(0xd800 + (c >> 10));
      out[n++] = (uint16_t)(0xdc00 + (c & 1023));
    } else
      out[n++] = (uint16_t)c;
  }
  while (n && (out[n - 1] == ' ' || out[n - 1] == '.'))
    --n;
  if (!n) {
    const char fallback[] = "Aspex";
    while (fallback[n]) {
      out[n] = (uint8_t)fallback[n];
      ++n;
    }
  }
  if (out[0] < 128 && !(out[0] >= 'A' && out[0] <= 'Z') && !(out[0] >= 'a' && out[0] <= 'z'))
    out[0] = 'A';
  out[n] = 0;
  for (uint32_t i = n + 1; i < 32; ++i)
    out[i] = 0;
  return n;
}

static int file_head(const uint16_t* name, struct ax_catalog_body* body) {
  uint32_t header[7];
  int32_t h = -1;
  if (!typed_open(name, &h, 0))
    return 0;
  int ok = file_read(h, header, sizeof(header)) == (int32_t)sizeof(header) &&
           header[0] == AX_CATALOG_TYPE && header[1] == AX_CATALOG_SCHEMA &&
           file_read(h, body, sizeof(*body)) == (int32_t)sizeof(*body) &&
           ax_catalog_body_valid(body, header[6]);
  if (file_close(h))
    ok = 0;
  return ok;
}
static uint32_t app_id(struct ax_stock_app* app) {
  struct ax_catalog_body head;
  if (app->meta.type != AX_CATALOG_TYPE)
    return 0;
  if (app->meta.body && ax_catalog_body_valid(app->meta.body, app->meta.body->bytes))
    return app->meta.body->app_id;
  return file_head(app->name, &head) ? head.app_id : 0;
}
struct ax_stock_app* ax_catalog_find(uint32_t id) {
  struct ax_stock_app** apps = app_array();
  for (uint32_t i = 0, n = app_count(); apps && i < n; ++i)
    if (app_id(apps[i]) == id && id)
      return apps[i];
  return 0;
}
uint32_t ax_catalog_native_count(void) {
  uint32_t found = 0;
  struct ax_stock_app** apps = app_array();
  for (uint32_t i = 0, n = app_count(); apps && i < n; ++i)
    if (apps[i]->meta.type == AX_CATALOG_TYPE)
      ++found;
  return found;
}
uint32_t ax_catalog_stock_count(void) {
  return app_count();
}
struct ax_stock_app* ax_catalog_stock_at(uint32_t i) {
  struct ax_stock_app** apps = app_array();
  return apps && i < app_count() ? apps[i] : 0;
}
uint32_t ax_catalog_stock_id(struct ax_stock_app* app) {
  return app ? app_id(app) : 0;
}

static int write_body_bytes(const uint16_t* name, const void* body, uint32_t bytes,
                            const struct ax_stock_app_meta* meta) {
  const uint32_t head[7] = {AX_CATALOG_TYPE,
                            AX_CATALOG_SCHEMA,
                            meta ? meta->angle : 0,
                            meta ? meta->format : 0,
                            meta ? meta->digits : 4,
                            meta ? meta->complex_mode : 0,
                            bytes};
  int32_t h = -1;
  if (!typed_open(name, &h, 1))
    return 0;
  int ok = file_write(h, head, sizeof(head)) == (int32_t)sizeof(head) &&
           file_write(h, body, bytes) == (int32_t)bytes;
  if (file_close(h))
    ok = 0;
  return ok;
}
static int write_body(const uint16_t* name, const struct ax_catalog_body* body,
                      const struct ax_stock_app_meta* meta) {
  return write_body_bytes(name, body, body->bytes, meta);
}
static int verify_body_bytes(const uint16_t* name, const void* body, uint32_t bytes,
                             const struct ax_stock_app_meta* meta) {
  const uint32_t head[7] = {AX_CATALOG_TYPE,
                            AX_CATALOG_SCHEMA,
                            meta ? meta->angle : 0,
                            meta ? meta->format : 0,
                            meta ? meta->digits : 4,
                            meta ? meta->complex_mode : 0,
                            bytes};
  uint8_t buf[64];
  uint32_t read_head[7];
  int32_t h = -1;
  if (!typed_open(name, &h, 0))
    return 0;
  int ok = file_read(h, read_head, sizeof(read_head)) == (int32_t)sizeof(read_head);
  for (uint32_t i = 0; ok && i < sizeof(head) / sizeof(head[0]); ++i)
    ok = read_head[i] == head[i];
  const uint8_t* source = body;
  for (uint32_t offset = 0; ok && offset < bytes;) {
    uint32_t part = bytes - offset;
    if (part > sizeof(buf))
      part = sizeof(buf);
    ok = file_read(h, buf, part) == (int32_t)part && bytes_equal(buf, source + offset, part);
    offset += part;
  }
  if (ok && file_read(h, buf, 1) != 0)
    ok = 0;
  if (file_close(h))
    ok = 0;
  return ok;
}
static int verify_body(const uint16_t* name, const struct ax_catalog_body* body,
                       const struct ax_stock_app_meta* meta) {
  return verify_body_bytes(name, body, body->bytes, meta);
}
static uint32_t workspace_name_bytes(const char* name) {
  uint32_t bytes = 0;
  if (!name)
    return 0;
  while (name[bytes]) {
    if (bytes == 0x7FFFFFE0u)
      return 0;
    ++bytes;
  }
  return bytes;
}
int32_t ax_catalog_workspace_read(struct ax_stock_app* app, const char* name, const void** data,
                                  uint32_t* bytes) {
  uint32_t name_bytes = workspace_name_bytes(name), private_bytes;
  if (!data || !bytes || !name_bytes)
    return AX_CATALOG_ARGUMENT;
  *data = 0;
  *bytes = 0;
  struct ax_catalog_body* body = workspace_body(app);
  if (!body)
    return AX_CATALOG_STATE;
  struct metadata_record match;
  int32_t status = workspace_metadata((const uint8_t*)(body + 1), body->metadata_bytes, name,
                                      name_bytes, &match, &private_bytes);
  if (status)
    return status;
  if (!match.total)
    return AX_CATALOG_NOT_FOUND;
  *bytes = read_u32(match.payload + 8);
  *data = match.payload + 12 + name_bytes;
  return AX_CATALOG_OK;
}
int32_t ax_catalog_workspace_replace(struct ax_stock_app* app, const char* name, const void* data,
                                     uint32_t bytes) {
  uint32_t name_bytes = workspace_name_bytes(name), private_bytes;
  if (!name_bytes || (!data && bytes) || bytes > 0x7FFFFFFFu - 23u - name_bytes)
    return AX_CATALOG_ARGUMENT;
  struct ax_catalog_body* old = workspace_body(app);
  if (!old)
    return AX_CATALOG_STATE;
  struct metadata_record match;
  int32_t status = workspace_metadata((const uint8_t*)(old + 1), old->metadata_bytes, name,
                                      name_bytes, &match, &private_bytes);
  if (status)
    return status;
  uint32_t payload_bytes = 12 + name_bytes + bytes;
  uint32_t record_bytes = 8 + ((payload_bytes + 3u) & ~3u);
  uint32_t kept = old->bytes - match.total;
  if (kept > 0x7FFFFFFFu - record_bytes)
    return AX_CATALOG_MEMORY;
  uint32_t total = kept + record_bytes;
  struct ax_catalog_body* body = allocate(total);
  if (!body)
    return AX_CATALOG_MEMORY;
  *body = *old;
  body->bytes = total;
  body->metadata_bytes = total - sizeof(*body);
  const uint8_t* source = (const uint8_t*)(old + 1);
  uint8_t* target = (uint8_t*)(body + 1);
  uint32_t prefix = match.total ? match.start : old->metadata_bytes;
  bytes_copy(target, source, prefix);
  uint32_t after = prefix + match.total;
  bytes_copy(target + prefix, source + after, old->metadata_bytes - after);
  target += old->metadata_bytes - match.total;
  write_u32(target, AX_CATALOG_WORKSPACE_TLV);
  write_u32(target + 4, payload_bytes);
  write_u32(target + 8, WORKSPACE_MAGIC);
  write_u32(target + 12, name_bytes);
  write_u32(target + 16, bytes);
  bytes_copy(target + 20, name, name_bytes);
  bytes_copy(target + 20 + name_bytes, data, bytes);
  for (uint32_t i = 8 + payload_bytes; i < record_bytes; ++i)
    target[i] = 0;
  if (!write_body(app->name, body, &app->meta) || !verify_body(app->name, body, &app->meta) ||
      ax_stock_storage_sync()) {
    /* Keep the live old object and try to restore its original file. The
     * caller receives failure even when the restoration itself succeeds. */
    write_body(app->name, old, &app->meta);
    ax_stock_storage_sync();
    release(body);
    return AX_CATALOG_IO;
  }
  app->meta.body = body;
  app->flags = (app->flags & ~1u) | 2u;
  app->cached_size = -1;
  release(old);
  return AX_CATALOG_OK;
}
int32_t ax_catalog_distribution_resolved(struct ax_stock_app* app,
                                         const struct ax_catalog_info* info) {
  struct ax_catalog_body* old = workspace_body(app);
  if (!old || !info || info->app_id != old->app_id || info->entry_kind != AX_CATALOG_GUI ||
      (info->metadata_bytes && !info->metadata))
    return AX_CATALOG_STATE;
  uint32_t private_bytes;
  if (workspace_metadata((const uint8_t*)(old + 1), old->metadata_bytes, 0, 0, 0, &private_bytes))
    return AX_CATALOG_STATE;
  struct metadata_record record;
  int32_t status = distribution_record(old, &record);
  if (status <= 0)
    return status;
  uint32_t supplied_private;
  if (workspace_metadata(info->metadata, info->metadata_bytes, 0, 0, 0, &supplied_private) ||
      supplied_private)
    return AX_CATALOG_ARGUMENT;
  uint32_t cursor = 0;
  while (next_metadata(info->metadata, info->metadata_bytes, &cursor, &record) > 0)
    if (record.type == AX_CATALOG_DISTRIBUTION_TLV)
      return AX_CATALOG_ARGUMENT;
  if (info->metadata_bytes > INT32_MAX - sizeof(*old) ||
      private_bytes > INT32_MAX - sizeof(*old) - info->metadata_bytes)
    return AX_CATALOG_MEMORY;
  uint32_t total = sizeof(*old) + info->metadata_bytes + private_bytes;
  struct ax_catalog_body* body = allocate(total);
  if (!body)
    return AX_CATALOG_MEMORY;
  *body = (struct ax_catalog_body){AX_CATALOG_MAGIC,
                                   AX_CATALOG_SCHEMA,
                                   total,
                                   info->app_id,
                                   info->version,
                                   info->state,
                                   info->entry_kind,
                                   info->metadata_bytes + private_bytes};
  const uint8_t* source = (const uint8_t*)(old + 1);
  uint8_t* target = (uint8_t*)(body + 1);
  bytes_copy(target, info->metadata, info->metadata_bytes);
  uint32_t copied = info->metadata_bytes;
  cursor = 0;
  while (next_metadata(source, old->metadata_bytes, &cursor, &record) > 0)
    if (record.type == AX_CATALOG_WORKSPACE_TLV) {
      bytes_copy(target + copied, source + record.start, record.total);
      copied += record.total;
    }
  if (!write_body(app->name, body, &app->meta) || !verify_body(app->name, body, &app->meta) ||
      ax_stock_storage_sync()) {
    write_body(app->name, old, &app->meta);
    ax_stock_storage_sync();
    release(body);
    return AX_CATALOG_IO;
  }
  app->meta.body = body;
  app->flags = (app->flags & ~1u) | 2u;
  app->cached_size = -1;
  release(old);
  return AX_CATALOG_OK;
}
static int32_t finish(struct ax_catalog_result* out, int32_t status) {
  if (out)
    out->status = status;
  return status;
}

static uint32_t note_text(uint16_t* out, uint32_t at, const char* text, uint32_t bytes) {
  uint32_t i = 0;
  while (i < bytes) {
    uint32_t c = (uint8_t)text[i++], n = 0, min = 0;
    if (c >= 0xc2 && c <= 0xdf) {
      c &= 31;
      n = 1;
      min = 0x80;
    } else if (c >= 0xe0 && c <= 0xef) {
      c &= 15;
      n = 2;
      min = 0x800;
    } else if (c >= 0xf0 && c <= 0xf4) {
      c &= 7;
      n = 3;
      min = 0x10000;
    } else if (c >= 0x80)
      c = 0xfffd;
    if (n) {
      uint32_t valid = n <= bytes - i;
      for (uint32_t k = 0; valid && k < n; ++k) {
        uint32_t v = (uint8_t)text[i + k];
        if ((v & 0xc0) != 0x80)
          valid = 0;
        else
          c = (c << 6) | (v & 63);
      }
      if (!valid || c < min || c > 0x10ffff || (c >= 0xd800 && c <= 0xdfff))
        c = 0xfffd;
      else
        i += n;
    }
    if (!c)
      c = 0xfffd;
    if (c >= 0x10000) {
      c -= 0x10000;
      out[at++] = (uint16_t)(0xd800 + (c >> 10));
      out[at++] = (uint16_t)(0xdc00 + (c & 1023));
    } else
      out[at++] = (uint16_t)c;
  }
  return at;
}
static uint32_t note_ascii(uint16_t* out, uint32_t at, const char* text) {
  while (*text)
    out[at++] = (uint8_t)*text++;
  return at;
}
static uint32_t note_number(uint16_t* out, uint32_t at, uint32_t value) {
  static const uint32_t powers[] = {1000000000u, 100000000u, 10000000u, 1000000u, 100000u,
                                    10000u,      1000u,      100u,      10u,      1u};
  uint32_t started = 0;
  for (uint32_t i = 0; i < 10; ++i) {
    uint32_t d = 0;
    while (value >= powers[i]) {
      value -= powers[i];
      ++d;
    }
    if (d || started || i == 9) {
      out[at++] = (uint16_t)('0' + d);
      started = 1;
    }
  }
  return at;
}
static int32_t initial_note(const struct ax_catalog_info* info, struct ax_stock_app* app) {
  /* Shift+Apps is the stock App-note view. Its contents belong to the
   * user once created: preserve every existing file and any loaded note,
   * including an intentionally empty or unsaved note. */
  if (app->meta.note || (app->flags & 4u))
    return AX_CATALOG_OK;
  int32_t h = -1;
  if (note_open(app->name, &h, 0))
    return file_close(h) ? AX_CATALOG_IO : AX_CATALOG_OK;
  if ((uint32_t)h != 0xF030500Cu)
    return AX_CATALOG_IO;
  const uint8_t* description = 0;
  uint32_t description_bytes = 0, at = 0;
  while (at < info->metadata_bytes) {
    uint32_t remain = info->metadata_bytes - at;
    if (remain < 8)
      return AX_CATALOG_ARGUMENT;
    const uint8_t* p = info->metadata + at;
    uint32_t type = (uint32_t)p[0] | ((uint32_t)p[1] << 8);
    uint32_t n = read_u32(p + 4);
    if (n > remain - 8 || n > UINT32_MAX - 3)
      return AX_CATALOG_ARGUMENT;
    if (type == 2) {
      description = p + 8;
      description_bytes = n;
    }
    uint32_t padded = (n + 3u) & ~3u;
    if (padded > remain - 8)
      return AX_CATALOG_ARGUMENT;
    at += 8 + padded;
  }
  if (description_bytes > UINT32_MAX - 192u ||
      info->display_name_bytes > UINT32_MAX - description_bytes - 192u ||
      info->display_name_bytes + description_bytes + 192u > UINT32_MAX / 2u)
    return AX_CATALOG_MEMORY;
  uint32_t capacity = (info->display_name_bytes + description_bytes + 192u) * 2u;
  uint16_t* text = allocate(capacity);
  if (!text)
    return AX_CATALOG_MEMORY;
  uint32_t n = note_text(text, 0, info->display_name, info->display_name_bytes);
  n = note_ascii(text, n, "\nAspex native application\nInitial package version ");
  n = note_number(text, n, info->version >> 16);
  text[n++] = '.';
  n = note_number(text, n, (info->version >> 8) & 255u);
  text[n++] = '.';
  n = note_number(text, n, info->version & 255u);
  n = note_ascii(text, n, "\nApp ID ");
  n = note_number(text, n, info->app_id);
  n = note_ascii(text, n, "\n\n");
  n = note_text(text, n, (const char*)description, description_bytes);
  n = note_ascii(text, n, "\n\nThis note is editable and is preserved by updates.");
  int32_t status = AX_CATALOG_IO;
  if (note_open(app->name, &h, 1)) {
    int ok = file_write(h, text, n * 2u) == (int32_t)(n * 2u);
    if (file_close(h))
      ok = 0;
    if (ok)
      status = AX_CATALOG_OK;
  }
  release(text);
  return status;
}

int32_t ax_catalog_create_distribution_bytes(const uint16_t* name, const void* source,
                                             uint32_t bytes,
                                             const struct ax_stock_app_meta* settings,
                                             const struct ax_catalog_info* info,
                                             const struct ax_catalog_parts* parts) {
  struct ax_catalog_body header;
  const uint8_t* payload;
  uint32_t payload_bytes;
  if (!manager() || !ax_catalog_name_valid(name) || !settings || !info ||
      ax_catalog_parse_distribution(source, bytes, &header, &payload, &payload_bytes) < 0 ||
      header.app_id != info->app_id ||
      (parts &&
       (((parts->note_bytes | parts->program_bytes) & 1u) || (parts->note_bytes && !parts->note) ||
        (parts->program_bytes && !parts->program) || parts->program_bytes > INT32_MAX - 2u)))
    return AX_CATALOG_ARGUMENT;
  if (lookup_name(name))
    return AX_CATALOG_CONFLICT;
  /* Refuse unregistered files too: a damaged directory is not permission to
   * overwrite recoverable user content. Note creation must be equally safe. */
  const uint32_t kinds[] = {2, 7, 8};
  for (uint32_t i = 0; i < 3; ++i) {
    int32_t handle = -1;
    int opened = ((int (*)(uint32_t, const uint16_t*, int32_t*, int))AX_STOCK(TYPED_FILE_OPEN))(
        kinds[i], name, &handle, 0);
    if (opened) {
      file_close(handle);
      return AX_CATALOG_CONFLICT;
    }
    if ((uint32_t)handle != 0xF030500Cu)
      return AX_CATALOG_IO;
  }
  struct ax_stock_app initial = {0};
  uint32_t units = 0;
  do {
    initial.name[units] = name[units];
  } while (name[units++]);
  int32_t status = AX_CATALOG_OK;
  if (!parts)
    status = initial_note(info, &initial);
  else {
    int32_t handle = -1;
    if (!note_open(name, &handle, 1))
      status = AX_CATALOG_IO;
    else {
      if (file_write(handle, parts->note, parts->note_bytes) != (int32_t)parts->note_bytes)
        status = AX_CATALOG_IO;
      if (file_close(handle))
        status = AX_CATALOG_IO;
    }
  }
  /* Verify explicit Note bytes before registration, including an empty Note;
   * empty is a user value, not a request for a generated replacement. */
  if (!status && parts) {
    int32_t handle = -1;
    if (!note_open(name, &handle, 0))
      status = AX_CATALOG_IO;
    else {
      uint8_t buffer[256];
      for (uint32_t at = 0; at < parts->note_bytes && !status;) {
        uint32_t count = parts->note_bytes - at;
        if (count > sizeof(buffer))
          count = sizeof(buffer);
        if (file_read(handle, buffer, count) != (int32_t)count ||
            !bytes_equal(buffer, parts->note + at, count))
          status = AX_CATALOG_IO;
        at += count;
      }
      if (!status && file_read(handle, buffer, 1))
        status = AX_CATALOG_IO;
      if (file_close(handle))
        status = AX_CATALOG_IO;
    }
  }
  if (!status && (!write_body_bytes(name, source, bytes, settings) ||
                  !verify_body_bytes(name, source, bytes, settings) || ax_stock_storage_sync()))
    status = AX_CATALOG_IO;
  if (status) {
    ((void (*)(uint32_t, const uint16_t*))AX_STOCK(TYPED_FILE_REMOVE))(2, name);
    ((void (*)(uint32_t, const uint16_t*))AX_STOCK(TYPED_FILE_REMOVE))(7, name);
    ax_stock_storage_sync();
    return status;
  }
  ((int (*)(const uint16_t*))AX_STOCK(APP_RELOAD))(name);
  struct ax_stock_app* app = lookup_name(name);
  if (!app) {
    ((void (*)(uint32_t, const uint16_t*))AX_STOCK(TYPED_FILE_REMOVE))(2, name);
    ((void (*)(uint32_t, const uint16_t*))AX_STOCK(TYPED_FILE_REMOVE))(7, name);
    ax_stock_storage_sync();
    return AX_CATALOG_STATE;
  }
  if (app->meta.type != AX_CATALOG_TYPE)
    status = AX_CATALOG_STATE;
  /* Registration is lazy. Inspect the persisted fixed header without loading
   * another complete body while the caller still owns its transport bytes. */
  if (!status && app_id(app) != header.app_id)
    status = AX_CATALOG_STATE;
  if (!status && parts && parts->program_bytes) {
    uint8_t* owned = allocate(parts->program_bytes + 2u);
    if (!owned)
      status = AX_CATALOG_MEMORY;
    else {
      bytes_copy(owned, parts->program, parts->program_bytes);
      owned[parts->program_bytes] = owned[parts->program_bytes + 1u] = 0;
      /* The original F7 receiver passes ownership to this same parser.
       * Syntax-invalid PPL still owns and persists its exact editable source;
       * source readback, not successful compilation, defines App import. */
      ((int (*)(void*, uint16_t*, int, int))AX_STOCK(PROGRAM_REPLACE))(app->program,
                                                                       (uint16_t*)owned, 1, 1);
      const uint16_t* source = ((const uint16_t* (*)(void*))AX_STOCK(PROGRAM_SOURCE))(app->program);
      if (!source ||
          ((uint32_t (*)(const uint16_t*))AX_STOCK(UTF16_LENGTH))(source) !=
              parts->program_bytes / 2u ||
          !bytes_equal(source, parts->program, parts->program_bytes))
        status = AX_CATALOG_IO;
    }
  }
  /* The original valid-type constructor registers a clean, lazy App and
   * reads these settings from its persisted header. Enforce that contract
   * after linked Program import too: a dirty NULL body cannot be serialized
   * by the permanent class if installation fails and the user turns OFF. */
  if (!status &&
      ((app->flags & 1u) || app->meta.version != AX_CATALOG_SCHEMA ||
       app->meta.angle != settings->angle || app->meta.format != settings->format ||
       app->meta.digits != settings->digits || app->meta.complex_mode != settings->complex_mode))
    status = AX_CATALOG_STATE;
  if (!status && ax_stock_storage_sync())
    status = AX_CATALOG_IO;
  if (status) {
    /* This call created the name after checking all three backing objects.
     * A failed initial import can remove only that newly owned App. */
    delete_app(app);
    ax_stock_storage_sync();
  }
  return status;
}
int32_t ax_catalog_create_distribution(const uint16_t* name, const struct ax_catalog_body* body,
                                       const struct ax_stock_app_meta* settings,
                                       const struct ax_catalog_info* info,
                                       const struct ax_catalog_parts* parts) {
  return ax_catalog_create_distribution_bytes(name, body, body ? body->bytes : 0, settings, info,
                                              parts);
}

static int32_t upsert_one(const struct ax_catalog_info* info, struct ax_stock_app* old,
                          struct ax_catalog_result* out) {
  uint16_t name[32];
  uint32_t units = 0;
  if (old) {
    /* The stock directory name is a user preference after installation.
     * Stock SAVE creates another named App with the same package ID.
     * Each copy keeps its own name, note, Program and numeric settings. */
    bytes_copy(name, old->name, sizeof(name));
  } else
    units = ax_catalog_name_utf16(name, info->display_name, info->display_name_bytes);
  struct ax_stock_app* conflict = lookup_name(name);
  if (conflict && conflict != old) {
    if (old)
      return finish(out, AX_CATALOG_CONFLICT);
    /* Deterministic collision suffix; never overwrite a stock/user App. */
    if (units > 20)
      units = 20;
    if (units && name[units - 1] >= 0xd800 && name[units - 1] <= 0xdbff)
      --units;
    name[units++] = ' ';
    name[units++] = '[';
    for (uint32_t i = 0; i < 8; ++i) {
      uint32_t d = (info->app_id >> (28 - 4 * i)) & 15;
      name[units++] = (uint16_t)(d < 10 ? '0' + d : 'A' + d - 10);
    }
    name[units++] = ']';
    name[units] = 0;
    conflict = lookup_name(name);
    if (conflict && conflict != old)
      return finish(out, AX_CATALOG_CONFLICT);
  }
  struct ax_catalog_body* previous = old ? loaded_body(old) : 0;
  if (old && !previous)
    return finish(out, AX_CATALOG_STATE);
  if (previous) {
    struct metadata_record pending;
    int32_t pending_status = distribution_record(previous, &pending);
    if (pending_status)
      return finish(out, pending_status < 0 ? pending_status : AX_CATALOG_OK);
  }
  uint32_t private_bytes = 0;
  if (previous && workspace_metadata((const uint8_t*)(previous + 1), previous->metadata_bytes, 0, 0,
                                     0, &private_bytes))
    return finish(out, AX_CATALOG_STATE);
  if (info->metadata_bytes > 0x7FFFFFFFu - sizeof(struct ax_catalog_body) ||
      private_bytes > 0x7FFFFFFFu - sizeof(struct ax_catalog_body) - info->metadata_bytes)
    return finish(out, AX_CATALOG_MEMORY);
  uint32_t total = sizeof(struct ax_catalog_body) + info->metadata_bytes + private_bytes;
  struct ax_catalog_body* body = allocate(total);
  if (!body)
    return finish(out, AX_CATALOG_MEMORY);
  *body = (struct ax_catalog_body){AX_CATALOG_MAGIC,
                                   AX_CATALOG_SCHEMA,
                                   total,
                                   info->app_id,
                                   info->version,
                                   info->state,
                                   info->entry_kind,
                                   info->metadata_bytes + private_bytes};
  bytes_copy(body + 1, info->metadata, info->metadata_bytes);
  if (private_bytes) {
    uint32_t cursor = 0, copied = info->metadata_bytes;
    struct metadata_record record;
    const uint8_t* data = (const uint8_t*)(previous + 1);
    while (next_metadata(data, previous->metadata_bytes, &cursor, &record) > 0)
      if (record.type == AX_CATALOG_WORKSPACE_TLV) {
        bytes_copy((uint8_t*)(body + 1) + copied, data + record.start, record.total);
        copied += record.total;
      }
  }
  const struct ax_stock_app_meta* settings = old ? &old->meta : 0;
  if (old && old->meta.body && ax_catalog_body_valid(old->meta.body, old->meta.body->bytes) &&
      old->meta.body->bytes == total && bytes_equal(old->meta.body, body, total) &&
      verify_body(name, body, settings)) {
    /* AXF metadata is authoritative. Matching RAM alone is insufficient:
     * confirm the original file before avoiding an unchanged rewrite. */
    release(body);
    return finish(out, initial_note(info, old));
  }
  if (!write_body(name, body, settings) || !verify_body(name, body, settings)) {
    /* Restore the previous descriptor on a failed same-name update.
     * The separately journalled AXF remains authoritative for repair. */
    if (old && old->meta.body && ax_catalog_body_valid(old->meta.body, old->meta.body->bytes))
      write_body(name, old->meta.body, settings);
    else
      ((void (*)(uint32_t, const uint16_t*))AX_STOCK(TYPED_FILE_REMOVE))(2, name);
    release(body);
    return finish(out, AX_CATALOG_IO);
  }
  struct ax_stock_app* app = old;
  if (!app) {
    ((int (*)(const uint16_t*))AX_STOCK(APP_RELOAD))(name);
    app = lookup_name(name);
    if (!app || app->meta.type != AX_CATALOG_TYPE) {
      release(body);
      return finish(out, AX_CATALOG_STATE);
    }
  }
  release(app->meta.body);
  app->meta.body = body;
  app->meta.type = AX_CATALOG_TYPE;
  app->meta.version = AX_CATALOG_SCHEMA;
  app->flags = (app->flags & ~1u) | 2u;
  app->cached_size = -1;
  if (out) {
    out->created += !old;
    out->updated += !!old;
  }
  return finish(out, initial_note(info, app));
}

int32_t ax_catalog_upsert(const struct ax_catalog_info* info, struct ax_catalog_result* out) {
  if (out)
    *out = (struct ax_catalog_result){0};
  if (!info || !info->app_id || info->entry_kind > AX_CATALOG_GUI || !manager() ||
      info->metadata_bytes > UINT32_MAX - sizeof(struct ax_catalog_body) ||
      (info->metadata_bytes && !info->metadata))
    return finish(out, AX_CATALOG_ARGUMENT);
  uint32_t private_bytes;
  if (workspace_metadata(info->metadata, info->metadata_bytes, 0, 0, 0, &private_bytes) ||
      private_bytes)
    return finish(out, AX_CATALOG_ARGUMENT);
  if (out) {
    out->app_id = info->app_id;
    out->version = info->version;
  }
  struct ax_stock_app** apps = app_array();
  uint32_t found = 0;
  int32_t status = AX_CATALOG_OK;
  for (uint32_t i = 0, n = app_count(); apps && i < n; ++i) {
    if (app_id(apps[i]) != info->app_id)
      continue;
    ++found;
    /* Updating an existing object never changes the directory array.
     * Allocate a separate owned body for each SAVE copy. A failed file
     * must not prevent other aliases from reflecting a committed AXF
     * transaction; retain the first error so a later sync can repair it. */
    int32_t current = upsert_one(info, apps[i], out);
    if (!status && current)
      status = current;
  }
  return found ? finish(out, status) : upsert_one(info, 0, out);
}

static int32_t remove_one(struct ax_stock_app* app, struct ax_catalog_result* out) {
  uint16_t name[32];
  bytes_copy(name, app->name, sizeof(name));
  delete_app(app);
  int32_t h = -1;
  if (typed_open(name, &h, 0)) {
    file_close(h);
    return AX_CATALOG_IO;
  }
  if ((uint32_t)h != 0xF030500Cu)
    return AX_CATALOG_IO;
  if (out)
    ++out->removed;
  return AX_CATALOG_OK;
}

int32_t ax_catalog_remove_copy(struct ax_stock_app* selected, uint32_t id,
                               struct ax_catalog_result* out) {
  if (out) {
    *out = (struct ax_catalog_result){0};
    out->app_id = id;
  }
  if (!selected || !id || !manager())
    return finish(out, AX_CATALOG_ARGUMENT);
  struct ax_stock_app** apps = app_array();
  uint32_t found = 0, other = 0;
  for (uint32_t i = 0, n = app_count(); apps && i < n; ++i) {
    if (apps[i] == selected)
      found = app_id(apps[i]) == id;
    else if (app_id(apps[i]) == id)
      other = 1;
  }
  /* Validate membership before following selected. No pointer in this
   * request is trusted merely because it came from an earlier UI frame. */
  if (!found)
    return finish(out, AX_CATALOG_STATE);
  if (!other)
    return finish(out, AX_CATALOG_LAST_COPY);
  return finish(out, remove_one(selected, out));
}

int32_t ax_catalog_remove(uint32_t id, struct ax_catalog_result* out) {
  if (out) {
    *out = (struct ax_catalog_result){0};
    out->app_id = id;
  }
  if (!id || !manager())
    return finish(out, AX_CATALOG_ARGUMENT);
  struct ax_stock_app* app;
  while ((app = ax_catalog_find(id)) != 0) {
    int32_t status = remove_one(app, out);
    if (status)
      return finish(out, status);
  }
  return finish(out, AX_CATALOG_OK);
}
int32_t ax_catalog_remove_resolved(uint32_t id, struct ax_catalog_result* out) {
  if (out) {
    *out = (struct ax_catalog_result){0};
    out->app_id = id;
  }
  if (!id || !manager())
    return finish(out, AX_CATALOG_ARGUMENT);
  uint32_t count = app_count();
  while (count) {
    struct ax_stock_app* app = ax_catalog_stock_at(--count);
    if (app_id(app) != id)
      continue;
    const uint8_t* payload;
    uint32_t bytes;
    /* An invalid body also belongs to its user: do not delete evidence of an
     * interrupted/unsupported import merely because no AXF was installed. */
    if (ax_catalog_distribution(app, &payload, &bytes))
      continue;
    int32_t status = remove_one(app, out);
    if (status)
      return finish(out, status);
  }
  return finish(out, AX_CATALOG_OK);
}
