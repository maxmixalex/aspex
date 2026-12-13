/* SPDX-License-Identifier: GPL-2.0-or-later
 * Cold CAS values use explicit page offsets. The UI overlay owns the store;
 * no code, AST, callback or UI-module pointer is stored in its records. */
#include "notebook.h"
#include "aspex_services.h"
#include "aspex_system_information_service.h"
#include <string.h>

#define HEADER_BYTES 24u
#define NOTEBOOK_MAGIC 0x314e4345u
#define NOTEBOOK_APPROX_MAGIC 0x414e4345u
#define SPACE_MARGIN_SECTORS 16u

static uint32_t crc_step(uint32_t crc, const void* data, uint32_t bytes) {
  const unsigned char* source = data;
  for (uint32_t i = 0; i < bytes; ++i) {
    crc ^= source[i];
    for (unsigned bit = 0; bit < 8; ++bit)
      crc = (crc >> 1) ^ (0xedb88320u & (0u - (crc & 1u)));
  }
  return crc;
}
static uint32_t length(const char* value, uint32_t capacity) {
  if (!value)
    return 0;
  for (uint32_t i = 0; i < capacity; ++i)
    if (!value[i])
      return i + 1u;
  return 0;
}
static uint32_t get32(const unsigned char* value) {
  return value[0] | (uint32_t)value[1] << 8 | (uint32_t)value[2] << 16 | (uint32_t)value[3] << 24;
}
static void put32(unsigned char* value, uint32_t word) {
  for (unsigned i = 0; i < 4; ++i)
    value[i] = (unsigned char)(word >> (i * 8));
}
static ax_status capacity(const struct ax_api* api, uint32_t bytes) {
  struct ax_service service = {.size = sizeof(service)};
  ax_status status = aspex_query_service(api, AX_SERVICE_SYSTEM_INFORMATION, 1, &service);
  if (status)
    return status;
  if (service.id != AX_SERVICE_SYSTEM_INFORMATION || service.version != 1 || !service.table ||
      service.table_bytes < AX_SYSTEM_INFORMATION_STORAGE_BYTES || service.context != api->context)
    return AX_E_ABI;
  const struct ax_system_information_api* information = service.table;
  if (information->size < AX_SYSTEM_INFORMATION_STORAGE_BYTES || !information->status)
    return AX_E_ABI;
  struct ax_storage_status space = {0};
  status = information->status(service.context, &space);
  if (status)
    return status;
  if (space.host_owned)
    return AX_E_BUSY;
  if (space.dirty)
    return AX_E_READ_ONLY;
  if (space.free_sectors == AX_STORAGE_UNKNOWN_FREE)
    return AX_E_UNAVAILABLE;
  return space.free_sectors >= (bytes + 511u) / 512u + SPACE_MARGIN_SECTORS ? AX_OK : AX_E_RESOURCE;
}
ax_status cas_notebook_open(struct cas_notebook* book, const struct ax_api* api) {
  if (!book || book->store || book->api || book->pending_release || !api || !api->mem_alloc ||
      !api->mem_free)
    return AX_E_ARGUMENT;
  ax_status status = capacity(api, CAS_NOTEBOOK_LOGICAL_BYTES);
  if (status)
    return status;
  /* Keep an ordinary record per page plus its unpublished append slot in
   * the UI's cache. Complete longer records retain the same paged capacity;
   * the UI destroys this owner before the engine is loaded. */
  struct axp_config config = {sizeof(config), CAS_NOTEBOOK_LOGICAL_BYTES, 512,
                              CAS_NOTEBOOK_COUNT + 1u, 8192};
  status = axp_create_lazy(api, &config, &book->store);
  if (status == AX_E_RESOURCE && !book->store) {
    /* Only a fully rolled-back create may retry the original small cache.
     * A retained cleanup owner or any other error must reach the caller. */
    config.cache_pages = 1;
    config.ram_limit_bytes = 2048;
    status = axp_create_lazy(api, &config, &book->store);
  }
  if (book->store)
    book->api = api;
  if (!status) {
    book->count = 0;
    book->staging = 0;
  }
  return status;
}
static ax_status write_exact(struct axp_store* store, uint32_t offset, const void* data,
                             uint32_t bytes) {
  ax_u32 completed = 0;
  ax_status status = axp_write(store, offset, data, bytes, &completed);
  return status ? status : completed == bytes ? AX_OK : AX_E_IO;
}
static ax_status read_exact(struct axp_store* store, uint32_t offset, void* data, uint32_t bytes) {
  ax_u32 completed = 0;
  ax_status status = axp_read(store, offset, data, bytes, &completed);
  return status ? status : completed == bytes ? AX_OK : AX_E_IO;
}
ax_status cas_notebook_append(struct cas_notebook* book, const struct cas_view* view,
                              const char* session) {
  if (!book || !book->store || !book->api || !view || !view->expression ||
      view->expression_capacity != CAS_EXPRESSION_BYTES || book->count > CAS_NOTEBOOK_COUNT ||
      book->staging > CAS_NOTEBOOK_COUNT)
    return AX_E_ARGUMENT;
  uint32_t sizes[3] = {length(view->expression, CAS_EXPRESSION_BYTES),
                       length(view->answer, sizeof(view->answer)),
                       length(session, CAS_SESSION_BYTES)};
  if (!sizes[0] || !sizes[1] || !sizes[2])
    return AX_E_RANGE;
  uint32_t total = sizes[0] + sizes[1] + sizes[2];
  if (total > CAS_NOTEBOOK_SLOT_BYTES - HEADER_BYTES)
    return AX_E_RANGE;
  ax_status status = capacity(book->api, HEADER_BYTES + total);
  if (status)
    return status;
  const char* values[3] = {view->expression, view->answer, session};
  unsigned char header[HEADER_BYTES];
  put32(header, view->answer_approximate ? NOTEBOOK_APPROX_MAGIC : NOTEBOOK_MAGIC);
  put32(header + 4, total);
  for (unsigned i = 0; i < 3; ++i)
    put32(header + 8u + i * 4u, sizes[i]);
  uint32_t checksum = crc_step(~0u, header, 20);
  for (unsigned i = 0; i < 3; ++i)
    checksum = crc_step(checksum, values[i], sizes[i]);
  put32(header + 20, ~checksum);
  uint32_t base = book->staging * CAS_NOTEBOOK_SLOT_BYTES, offset = base + HEADER_BYTES;
  for (unsigned i = 0; i < 3; ++i) {
    status = write_exact(book->store, offset, values[i], sizes[i]);
    if (status)
      return status;
    offset += sizes[i];
  }
  status = write_exact(book->store, base, header, sizeof(header));
  if (status)
    return status;
  /* The old index is untouched until every staged byte is in the store.
   * Dirty cache pages are valid owned data; eviction writes them as needed.
   * This transient store is never recovered after close. Only save() commits
   * durable history, so flushing its cache here adds no durability.
   * No committed slot is overwritten, including after a failed append. */
  uint32_t next = book->count < CAS_NOTEBOOK_COUNT ? book->count + 1u : book->records[0].slot;
  if (book->count == CAS_NOTEBOOK_COUNT) {
    /* Both spans are within the fixed eight-record array and may overlap. */
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    memmove(book->records, book->records + 1, (CAS_NOTEBOOK_COUNT - 1u) * sizeof(book->records[0]));
    --book->count;
  }
  book->records[book->count++] =
      (struct cas_notebook_record){book->staging, ~crc_step(~0u, values[0], sizes[0]), sizes[0]};
  book->staging = next;
  return AX_OK;
}
static ax_status recall_record(struct cas_notebook* book, uint32_t ordinal, const char* expression,
                               struct cas_view* view, char* session, unsigned restore_variables) {
  uint32_t expression_bytes = length(expression, CAS_EXPRESSION_BYTES);
  if (!book || !book->store || !book->api || !view || !view->expression ||
      view->expression_capacity != CAS_EXPRESSION_BYTES || (expression && !expression_bytes) ||
      (restore_variables && !session) || restore_variables > 1 ||
      book->count > CAS_NOTEBOOK_COUNT || ordinal >= book->count)
    return AX_E_ARGUMENT;
  uint32_t expression_crc = ~crc_step(~0u, expression, expression_bytes);
  if (book->pending_release) {
    ax_status released = book->api->mem_free(book->api->context, book->pending_release);
    if (released)
      return released;
    book->pending_release = NULL;
  }
  for (uint32_t i = ordinal + 1u; i; i = 0) {
    const struct cas_notebook_record* record = &book->records[i - 1u];
    if (record->slot > CAS_NOTEBOOK_COUNT)
      return AX_E_TYPE;
    if (expression &&
        (record->expression_crc != expression_crc || record->expression_bytes != expression_bytes))
      continue;
    unsigned char header[HEADER_BYTES];
    ax_status status =
        read_exact(book->store, record->slot * CAS_NOTEBOOK_SLOT_BYTES, header, sizeof(header));
    if (status)
      return status;
    uint32_t total = get32(header + 4),
             sizes[3] = {get32(header + 8), get32(header + 12), get32(header + 16)};
    if ((get32(header) != NOTEBOOK_MAGIC && get32(header) != NOTEBOOK_APPROX_MAGIC) || !sizes[0] ||
        sizes[0] > CAS_EXPRESSION_BYTES || !sizes[1] || sizes[1] > CAS_ANSWER_BYTES || !sizes[2] ||
        sizes[2] > CAS_SESSION_BYTES || total != sizes[0] + sizes[1] + sizes[2] ||
        total > CAS_NOTEBOOK_SLOT_BYTES - HEADER_BYTES)
      return AX_E_TYPE;
    char* candidate = book->api->mem_alloc(book->api->context, total);
    if (!candidate)
      return AX_E_RESOURCE;
    status = read_exact(book->store, record->slot * CAS_NOTEBOOK_SLOT_BYTES + HEADER_BYTES,
                        candidate, total);
    if (!status && ~crc_step(crc_step(~0u, header, 20), candidate, total) != get32(header + 20))
      status = AX_E_TYPE;
    uint32_t at = 0;
    for (unsigned j = 0; !status && j < 3; at += sizes[j], ++j)
      if (length(candidate + at, sizes[j]) != sizes[j])
        status = AX_E_TYPE;
    int matches = !status && (!expression || !strcmp(expression, candidate));
    if (matches) {
      /* record_header bounds each size by the corresponding destination;
       * candidate owns their validated, checked-total allocation. */
      // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
      memcpy(view->expression, candidate, sizes[0]);
      // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
      memcpy(view->answer, candidate + sizes[0], sizes[1]);
      view->answer_approximate = get32(header) == NOTEBOOK_APPROX_MAGIC;
      if (restore_variables)
        // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
        memcpy(session, candidate + sizes[0] + sizes[1], sizes[2]);
    }
    ax_status released = book->api->mem_free(book->api->context, candidate);
    if (released)
      book->pending_release = candidate;
    if (status || released)
      return status ? status : released;
    if (matches)
      return AX_OK;
  }
  return AX_E_NOT_FOUND;
}
ax_status cas_notebook_recall(struct cas_notebook* book, const char* expression,
                              struct cas_view* view, char* session, unsigned restore_variables) {
  if (!book || book->count > CAS_NOTEBOOK_COUNT || !length(expression, CAS_EXPRESSION_BYTES))
    return AX_E_ARGUMENT;
  for (uint32_t i = book->count; i; --i) {
    ax_status status = recall_record(book, i - 1u, expression, view, session, restore_variables);
    if (status != AX_E_NOT_FOUND)
      return status;
  }
  return AX_E_NOT_FOUND;
}
ax_status cas_notebook_recall_at(struct cas_notebook* book, uint32_t ordinal, struct cas_view* view,
                                 char* session, unsigned restore_variables) {
  return recall_record(book, ordinal, NULL, view, session, restore_variables);
}
ax_status cas_notebook_history(struct cas_notebook* book, struct history* output) {
  if (!book || !book->store || !output || book->count > CAS_NOTEBOOK_COUNT)
    return AX_E_ARGUMENT;
  struct history candidate = {0};
  unsigned char buffer[512];
  for (uint32_t i = 0; i < book->count; ++i) {
    const struct cas_notebook_record* record = &book->records[i];
    if (!record->expression_bytes || record->expression_bytes > CAS_EXPRESSION_BYTES ||
        record->slot > CAS_NOTEBOOK_COUNT)
      return AX_E_TYPE;
    uint32_t checksum = ~0u;
    for (uint32_t at = 0; at < record->expression_bytes;) {
      uint32_t part = record->expression_bytes - at;
      if (part > sizeof(buffer))
        part = sizeof(buffer);
      ax_status status = read_exact(
          book->store, record->slot * CAS_NOTEBOOK_SLOT_BYTES + HEADER_BYTES + at, buffer, part);
      if (status)
        return status;
      for (uint32_t j = 0; j < part; ++j)
        if ((buffer[j] == 0) != (at + j + 1u == record->expression_bytes))
          return AX_E_TYPE;
      checksum = crc_step(checksum, buffer, part);
      if (at < HISTORY_LENGTH) {
        uint32_t copied = HISTORY_LENGTH - at < part ? HISTORY_LENGTH - at : part;
        /* copied is bounded by both the buffer chunk and entry's unused suffix. */
        // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
        memcpy(candidate.entry[i] + at, buffer, copied);
      }
      at += part;
    }
    if (~checksum != record->expression_crc)
      return AX_E_TYPE;
    if (record->expression_bytes > sizeof(candidate.entry[0])) {
      /* Exactly the final three preview cells and its terminating NUL. */
      // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
      memcpy(candidate.entry[i] + HISTORY_LENGTH - 3u, "...", 4);
      candidate.preview_mask |= 1u << i;
    }
  }
  candidate.count = book->count;
  *output = candidate;
  return AX_OK;
}

/* A record contains a complete engine session as well as display text. Keep
 * typed-value histories out of the old reader's namespace, just like ECS2. */
static const char* filenames[2][2] = {{"history2.0.cas", "history2.1.cas"},
                                      {"history.0.cas", "history.1.cas"}};
#define FILE_MAGIC 0x324e4345u
static ax_status file_read(const struct ax_api* api, ax_i32 file, void* data, uint32_t bytes) {
  unsigned char* target = data;
  while (bytes) {
    ax_i32 count = api->file_read(api->context, file, target, bytes);
    if (count <= 0 || (uint32_t)count > bytes)
      return count < 0 ? count : AX_E_IO;
    bytes -= (uint32_t)count;
    target += count;
  }
  return AX_OK;
}
static ax_status file_write(const struct ax_api* api, ax_i32 file, const void* data,
                            uint32_t bytes) {
  const unsigned char* source = data;
  while (bytes) {
    ax_i32 count = api->file_write(api->context, file, source, bytes);
    if (count <= 0 || (uint32_t)count > bytes)
      return count < 0 ? count : AX_E_IO;
    bytes -= (uint32_t)count;
    source += count;
  }
  return AX_OK;
}
/* Each target file_write is a durable storage transaction. Coalesce record
 * fragments without changing the invalid-header/body/commit-header order. */
struct notebook_writer {
  const struct ax_api* api;
  ax_i32 file;
  uint32_t used;
  unsigned char data[1024];
};
static ax_status writer_flush(struct notebook_writer* writer) {
  if (!writer->used)
    return AX_OK;
  ax_status status = file_write(writer->api, writer->file, writer->data, writer->used);
  if (!status)
    writer->used = 0;
  return status;
}
static ax_status writer_append(struct notebook_writer* writer, const void* data, uint32_t bytes) {
  const unsigned char* source = data;
  while (bytes) {
    uint32_t part = sizeof(writer->data) - writer->used;
    if (part > bytes)
      part = bytes;
    /* Both spans are bounded by the remaining chunk and buffer capacity. */
    // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
    memcpy(writer->data + writer->used, source, part);
    writer->used += part;
    source += part;
    bytes -= part;
    if (writer->used == sizeof(writer->data)) {
      ax_status status = writer_flush(writer);
      if (status)
        return status;
    }
  }
  return AX_OK;
}
static int record_header(const unsigned char* header) {
  uint32_t a = get32(header + 8), b = get32(header + 12), c = get32(header + 16);
  return (get32(header) == NOTEBOOK_MAGIC || get32(header) == NOTEBOOK_APPROX_MAGIC) && a &&
         a <= CAS_EXPRESSION_BYTES && b && b <= CAS_ANSWER_BYTES && c && c <= CAS_SESSION_BYTES &&
         get32(header + 4) == a + b + c && a + b + c <= CAS_NOTEBOOK_SLOT_BYTES - HEADER_BYTES;
}
ax_status cas_notebook_preview(struct cas_notebook* book, uint32_t ordinal, void* context,
                               void (*paint)(void*, unsigned, const char*)) {
  if (!book || !book->store || !book->api || !paint || ordinal >= book->count ||
      book->count > CAS_NOTEBOOK_COUNT || book->records[ordinal].slot > CAS_NOTEBOOK_COUNT)
    return AX_E_ARGUMENT;
  if (book->pending_release) {
    ax_status status = book->api->mem_free(book->api->context, book->pending_release);
    if (status)
      return status;
    book->pending_release = NULL;
  }
  uint32_t base = book->records[ordinal].slot * CAS_NOTEBOOK_SLOT_BYTES;
  unsigned char header[HEADER_BYTES], buffer[512];
  ax_status status = read_exact(book->store, base, header, sizeof(header));
  if (status || !record_header(header))
    return status ? status : AX_E_TYPE;
  uint32_t sizes[3] = {get32(header + 8), get32(header + 12), get32(header + 16)};
  uint32_t crc = crc_step(~0u, header, 20), offset = base + HEADER_BYTES;
  for (unsigned part = 0; part < 3; ++part)
    for (uint32_t at = 0; at < sizes[part];) {
      uint32_t bytes = sizes[part] - at;
      if (bytes > sizeof(buffer))
        bytes = sizeof(buffer);
      status = read_exact(book->store, offset + at, buffer, bytes);
      if (status)
        return status;
      for (unsigned i = 0; i < bytes; ++i)
        if ((buffer[i] == 0) != (at + i + 1u == sizes[part]))
          return AX_E_TYPE;
      crc = crc_step(crc, buffer, bytes);
      at += bytes;
      if (at == sizes[part])
        offset += sizes[part];
    }
  if (~crc != get32(header + 20))
    return AX_E_TYPE;
  uint32_t capacity = sizes[0] > sizes[1] ? sizes[0] : sizes[1];
  char* source = book->api->mem_alloc(book->api->context, capacity);
  if (!source)
    return AX_E_RESOURCE;
  offset = base + HEADER_BYTES;
  for (unsigned part = 0; !status && part < 2; ++part) {
    status = read_exact(book->store, offset, source, sizes[part]);
    if (!status && length(source, sizes[part]) != sizes[part])
      status = AX_E_TYPE;
    if (!status)
      paint(context, part, source);
    offset += sizes[part];
  }
  ax_status released = book->api->mem_free(book->api->context, source);
  if (released)
    book->pending_release = source;
  return status ? status : released;
}
/* Verify the whole file, every nested checksum and each string boundary.
 * Optional import targets a new empty transient store, never the live view. */
static ax_status load_slot(const struct ax_api* api, unsigned legacy, unsigned slot,
                           struct cas_notebook* book, uint32_t* generation) {
  ax_i32 file = api->file_open_named(api->context, filenames[legacy][slot], AX_FILE_READ);
  if (file < 0)
    return file;
  unsigned char header[HEADER_BYTES], record[HEADER_BYTES], buffer[512];
  ax_status status = file_read(api, file, header, sizeof(header));
  uint32_t count = 0, body = 0, checksum = 0;
  if (!status) {
    count = get32(header + 12);
    body = get32(header + 16);
    checksum = crc_step(~0u, header, 20);
    if (get32(header) != FILE_MAGIC || get32(header + 4) != (legacy ? 1u : 2u) ||
        !get32(header + 8) || (get32(header + 8) & 1u) != slot || !count ||
        count > CAS_NOTEBOOK_COUNT || body > CAS_NOTEBOOK_COUNT * CAS_NOTEBOOK_SLOT_BYTES)
      status = AX_E_TYPE;
  }
  uint32_t received = 0;
  for (uint32_t i = 0; !status && i < count; ++i) {
    status = file_read(api, file, record, sizeof(record));
    if (!status && !record_header(record))
      status = AX_E_TYPE;
    if (status)
      break;
    checksum = crc_step(checksum, record, sizeof(record));
    uint32_t record_crc = crc_step(~0u, record, 20), bytes = get32(record + 4);
    uint32_t ends[3] = {get32(record + 8), get32(record + 8) + get32(record + 12), bytes};
    uint32_t expression_crc = ~0u;
    if (book)
      status = write_exact(book->store, i * CAS_NOTEBOOK_SLOT_BYTES, record, sizeof(record));
    for (uint32_t at = 0; !status && at < bytes;) {
      uint32_t part = bytes - at < sizeof(buffer) ? bytes - at : sizeof(buffer);
      status = file_read(api, file, buffer, part);
      if (status)
        break;
      for (uint32_t j = 0; j < part; ++j) {
        int end = at + j + 1u == ends[0] || at + j + 1u == ends[1] || at + j + 1u == ends[2];
        if ((buffer[j] == 0) != end) {
          status = AX_E_TYPE;
          break;
        }
      }
      if (status)
        break;
      if (at < ends[0])
        expression_crc =
            crc_step(expression_crc, buffer, ends[0] - at < part ? ends[0] - at : part);
      record_crc = crc_step(record_crc, buffer, part);
      checksum = crc_step(checksum, buffer, part);
      if (book)
        status =
            write_exact(book->store, i * CAS_NOTEBOOK_SLOT_BYTES + HEADER_BYTES + at, buffer, part);
      at += part;
    }
    if (!status && ~record_crc != get32(record + 20))
      status = AX_E_TYPE;
    if (!status && book)
      book->records[i] = (struct cas_notebook_record){i, ~expression_crc, ends[0]};
    received += HEADER_BYTES + bytes;
  }
  if (!status && (received != body || ~checksum != get32(header + 20)))
    status = AX_E_TYPE;
  if (!status && api->file_read(api->context, file, buffer, 1) != 0)
    status = AX_E_TYPE;
  ax_status closed = api->file_close(api->context, file);
  if (!status)
    status = closed;
  /* The source slot is already durable and fully validated. Keep imported
   * pages in the transient cache; later eviction preserves them if needed. */
  if (!status) {
    *generation = get32(header + 8);
    if (book) {
      book->count = count;
      book->staging = count;
      book->generation = *generation;
    }
  }
  return status;
}
ax_status cas_notebook_load(struct cas_notebook* book, const struct ax_api* api) {
  if (!book || book->store || book->api || book->pending_release || !api || !api->file_open_named ||
      !api->file_read || !api->file_write || !api->file_close || !api->file_seek)
    return AX_E_ARGUMENT;
  ax_status missing = AX_E_NOT_FOUND;
  for (unsigned legacy = 0; legacy < 2; ++legacy) {
    uint32_t generations[2] = {0, 0};
    ax_status statuses[2];
    for (unsigned slot = 0; slot < 2; ++slot)
      statuses[slot] = load_slot(api, legacy, slot, NULL, &generations[slot]);
    if (statuses[0] && statuses[1]) {
      if (statuses[0] != AX_E_NOT_FOUND || statuses[1] != AX_E_NOT_FOUND)
        missing = AX_E_IO;
      continue;
    }
    unsigned chosen = !statuses[1] && (statuses[0] || generations[1] > generations[0]);
    ax_status status = cas_notebook_open(book, api);
    if (!status)
      status = load_slot(api, legacy, chosen, book, &generations[chosen]);
    if (status)
      cas_notebook_close(book);
    return status;
  }
  return missing;
}
ax_status cas_notebook_save(struct cas_notebook* book) {
  if (!book || !book->store || !book->api || !book->count || book->count > CAS_NOTEBOOK_COUNT ||
      book->generation == UINT32_MAX || !book->api->file_open_named)
    return AX_E_ARGUMENT;
  const struct ax_api* api = book->api;
  uint32_t total = 0;
  unsigned char header[HEADER_BYTES], record[HEADER_BYTES];
  struct notebook_writer writer = {.api = api};
  for (unsigned i = 0; i < book->count; ++i) {
    ax_status status = read_exact(book->store, book->records[i].slot * CAS_NOTEBOOK_SLOT_BYTES,
                                  record, sizeof(record));
    if (status || !record_header(record))
      return status ? status : AX_E_TYPE;
    total += HEADER_BYTES + get32(record + 4);
  }
  ax_status status = capacity(api, total + HEADER_BYTES);
  if (status)
    return status;
  uint32_t next = book->generation + 1u;
  ax_i32 file = api->file_open_named(api->context, filenames[0][next & 1u], AX_FILE_WRITE);
  if (file < 0)
    return file;
  writer.file = file;
  /* WRITE has truncated the inactive slot. Its first buffered bytes are an
   * invalid header, committed together with the first body chunk. No valid
   * header is published until all body bytes and checksums have succeeded. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  memset(header, 0, sizeof(header));
  status = writer_append(&writer, header, sizeof(header));
  put32(header, FILE_MAGIC);
  put32(header + 4, 2);
  put32(header + 8, next);
  put32(header + 12, book->count);
  put32(header + 16, total);
  uint32_t checksum = crc_step(~0u, header, 20);
  for (unsigned i = 0; !status && i < book->count; ++i) {
    uint32_t base = book->records[i].slot * CAS_NOTEBOOK_SLOT_BYTES;
    status = read_exact(book->store, base, record, sizeof(record));
    if (status || !record_header(record)) {
      status = status ? status : AX_E_TYPE;
      break;
    }
    uint32_t record_crc = crc_step(~0u, record, 20), bytes = get32(record + 4);
    checksum = crc_step(checksum, record, sizeof(record));
    status = writer_append(&writer, record, sizeof(record));
    for (uint32_t at = 0; !status && at < bytes;) {
      uint32_t part = sizeof(writer.data) - writer.used;
      if (part > bytes - at)
        part = bytes - at;
      unsigned char* target = writer.data + writer.used;
      status = read_exact(book->store, base + HEADER_BYTES + at, target, part);
      if (status)
        break;
      record_crc = crc_step(record_crc, target, part);
      checksum = crc_step(checksum, target, part);
      writer.used += part;
      at += part;
      if (writer.used == sizeof(writer.data))
        status = writer_flush(&writer);
    }
    if (!status && ~record_crc != get32(record + 20))
      status = AX_E_TYPE;
  }
  if (!status)
    status = writer_flush(&writer);
  put32(header + 20, ~checksum);
  if (!status && api->file_seek(api->context, file, 0, AX_SEEK_SET) != 0)
    status = AX_E_IO;
  if (!status)
    status = file_write(api, file, header, sizeof(header));
  ax_status closed = api->file_close(api->context, file);
  if (!status)
    status = closed;
  if (!status)
    book->generation = next;
  return status;
}
ax_status cas_notebook_close(struct cas_notebook* book) {
  if (!book)
    return AX_E_ARGUMENT;
  ax_status status = AX_OK;
  if (book->pending_release) {
    if (!book->api || !book->api->mem_free)
      return AX_E_ARGUMENT;
    status = book->api->mem_free(book->api->context, book->pending_release);
    if (status)
      return status;
    book->pending_release = NULL;
  }
  if (book->store)
    status = axp_destroy(&book->store);
  if (!book->store) {
    book->api = NULL;
    book->count = book->staging = book->generation = 0;
  }
  return status;
}
