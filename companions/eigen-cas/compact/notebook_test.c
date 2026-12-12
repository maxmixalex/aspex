/* SPDX-License-Identifier: GPL-2.0-or-later
 * Real SDK pages and a real temporary file. This is a host provider contract,
 * not original-OS, target-memory or physical-storage acceptance. */
#include "notebook.h"
#include "aspex_transient_service.h"
#include "aspex_system_information_service.h"
#ifdef CAS_NOTEBOOK_ARM
#include "notebook_arm_io.h"
#else
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#endif
#include <string.h>

struct allocation {
  void* pointer;
  unsigned bytes;
};
static struct allocation allocations[16];
static FILE* temporary;
static FILE* persistent[4];
static unsigned live, peak, handles, open_calls, free_sectors = 4096;
static unsigned dirty, host_owned, fail_alloc, fail_free, fail_close, absent;
static unsigned write_calls, read_calls, fail_write, fail_read;
static unsigned write_limit = 113, persistent_write_calls, persistent_write_bytes;
static unsigned fail_persistent_close, fail_persistent_seek;
static unsigned deny_preferred_cache, preferred_cache_bytes, preferred_denials, allocation_calls;
static ax_i32 transient_error;
static struct axp_stats preferred_stats, compact_stats;
static const char* names[] = {"history2.0.cas", "history2.1.cas", "history.0.cas", "history.1.cas"};
static ax_u32 ui_keys[2];
static unsigned ui_key_count, ui_key_at, ui_epochs;
static void* surface(void* context) {
  assert(context == (void*)1);
  return context;
}
static void pixel(void* target, ax_i32 x, ax_i32 y, ax_u32 color) {
  assert(target == (void*)1 && x >= 0 && x < 256 && y >= 0 && y < 127 && color <= 7);
}
static void line(void* target, ax_i32 x, ax_i32 y, ax_i32 x2, ax_i32 y2, ax_u32 color) {
  pixel(target, x, y, color);
  pixel(target, x2, y2, color);
}
static ax_u32 key_wait(ax_u32 wait) {
  assert(wait == 100 && ui_key_at < ui_key_count);
  return ui_keys[ui_key_at++];
}
static void* allocate(void* context, ax_u32 bytes) {
  assert(context == (void*)1);
  ++allocation_calls;
  if (deny_preferred_cache && bytes == preferred_cache_bytes) {
    ++preferred_denials;
    return NULL;
  }
  if (fail_alloc) {
    --fail_alloc;
    return NULL;
  }
  for (unsigned i = 0; i < 16; ++i)
    if (!allocations[i].pointer) {
      void* value = malloc(bytes);
      assert(value);
      allocations[i] = (struct allocation){value, bytes};
      live += bytes;
      if (live > peak)
        peak = live;
      return value;
    }
  abort();
}
static ax_status release(void* context, void* pointer) {
  assert(context == (void*)1);
  if (fail_free) {
    --fail_free;
    return AX_E_IO;
  }
  for (unsigned i = 0; i < 16; ++i)
    if (allocations[i].pointer == pointer) {
      live -= allocations[i].bytes;
      memset(pointer, 0xa5, allocations[i].bytes);
      free(pointer);
      allocations[i] = (struct allocation){0};
      return AX_OK;
    }
  abort();
}
static ax_i32 open_file(void* context) {
  assert(context == (void*)1 && !temporary);
  if (transient_error)
    return transient_error;
  temporary = tmpfile();
  assert(temporary);
  ++handles;
  ++open_calls;
  return 17;
}
static ax_i32 open_named(void* context, const char* name, ax_u32 mode) {
  assert(context == (void*)1 && (mode == AX_FILE_READ || mode == AX_FILE_WRITE));
  for (unsigned i = 0; i < 4; ++i)
    if (!strcmp(name, names[i])) {
      assert(!persistent[i]);
      persistent[i] = fopen(name, mode == AX_FILE_READ ? "rb" : "wb+");
      if (!persistent[i])
        return AX_E_NOT_FOUND;
      ++handles;
      return 18 + (ax_i32)i;
    }
  abort();
}
static FILE* stream(ax_i32 file) {
  assert(file >= 17 && file <= 21);
  FILE* result = file == 17 ? temporary : persistent[file - 18];
  assert(result);
  return result;
}
static ax_status close_file(void* context, ax_i32 file) {
  assert(context == (void*)1 && handles);
  if (file == 17 && fail_close) {
    --fail_close;
    return AX_E_IO;
  }
  assert(!fclose(stream(file)));
  if (file == 17)
    temporary = NULL;
  else
    persistent[file - 18] = NULL;
  --handles;
  if (file != 17 && fail_persistent_close) {
    --fail_persistent_close;
    return AX_E_IO;
  }
  return AX_OK;
}
static ax_i32 seek_file(void* context, ax_i32 file, ax_i32 offset, ax_u32 origin) {
  assert(context == (void*)1 && origin == AX_SEEK_SET && offset >= 0);
  if (file != 17 && fail_persistent_seek) {
    --fail_persistent_seek;
    return AX_E_IO;
  }
  return fseek(stream(file), offset, SEEK_SET) ? AX_E_IO : offset;
}
static ax_i32 read_file(void* context, ax_i32 file, void* output, ax_u32 bytes) {
  assert(context == (void*)1 && handles);
  if (++read_calls == fail_read)
    return AX_E_IO;
  if (bytes > 73)
    bytes = 73;
  return (ax_i32)fread(output, 1, bytes, stream(file));
}
static ax_i32 write_file(void* context, ax_i32 file, const void* input, ax_u32 bytes) {
  assert(context == (void*)1 && handles);
  if (++write_calls == fail_write)
    return AX_E_IO;
  if (write_limit && bytes > write_limit)
    bytes = write_limit;
  if (file != 17) {
    ++persistent_write_calls;
    persistent_write_bytes += bytes;
  }
  return (ax_i32)fwrite(input, 1, bytes, stream(file));
}
static ax_status space(void* context, struct ax_storage_status* output) {
  assert(context == (void*)1);
  *output = (struct ax_storage_status){4096, free_sectors, dirty, host_owned};
  return AX_OK;
}
static const struct ax_transient_api transient = {sizeof(transient), open_file};
static const struct ax_system_information_api information = {sizeof(information), space, NULL,
                                                             NULL};
static ax_status query(void* context, ax_u32 id, ax_u32 version, struct ax_service* output) {
  assert(context == (void*)1 && version == 1);
  if (absent)
    return AX_E_UNAVAILABLE;
  if (id == AX_SERVICE_TRANSIENT_FILES)
    *output =
        (struct ax_service){sizeof(*output), id, 1, 0, sizeof(transient), &transient, context};
  else if (id == AX_SERVICE_SYSTEM_INFORMATION)
    *output =
        (struct ax_service){sizeof(*output), id, 1, 0, sizeof(information), &information, context};
  else
    return AX_E_UNAVAILABLE;
  return AX_OK;
}
static const struct ax_api api = {.magic = AX_API_MAGIC,
                                  .major = 1,
                                  .minor = 8,
                                  .size = sizeof(api),
                                  .capabilities =
                                      AX_CAP_SYSTEM_SERVICES | AX_CAP_FILE_SEEK | AX_CAP_MEMORY,
                                  .context = (void*)1,
                                  .mem_alloc = allocate,
                                  .mem_free = release,
                                  .query_service = query,
                                  .file_open_named = open_named,
                                  .file_read = read_file,
                                  .file_write = write_file,
                                  .file_seek = seek_file,
                                  .file_close = close_file,
                                  .managed_surface = surface,
                                  .pixel = pixel,
                                  .line = line,
                                  .key_wait = key_wait};
static char checkpoint_buffer[CAS_MATH_CHECKPOINT_BYTES];
static char value_expression[CAS_EXPRESSION_BYTES], recalled_expression[CAS_EXPRESSION_BYTES];
static struct cas_view value = {.expression = value_expression,
                                .expression_capacity = CAS_EXPRESSION_BYTES},
                       recalled = {.expression = recalled_expression,
                                   .expression_capacity = CAS_EXPRESSION_BYTES},
                       before;
static char definitions[CAS_SESSION_BYTES], restored[CAS_SESSION_BYTES];
static void unchanged(struct cas_notebook* book, const char* expression, unsigned restore,
                      ax_status expected) {
  before = recalled;
  char old_expression[CAS_EXPRESSION_BYTES];
  memcpy(old_expression, recalled.expression, sizeof(old_expression));
  char old_session[CAS_SESSION_BYTES];
  memcpy(old_session, restored, sizeof(old_session));
  assert(cas_notebook_recall(book, expression, &recalled, restored, restore) == expected);
  assert(!memcmp(&before, &recalled, sizeof(before)));
  assert(!memcmp(old_expression, recalled.expression, sizeof(old_expression)));
  assert(!memcmp(old_session, restored, sizeof(old_session)));
}
static void enter_ui(ax_u32 action) {
  ui_keys[0] = action;
  ui_keys[1] = AX_KEY_F5;
  ui_key_count = action == AX_KEY_F5 ? 1 : 2;
  ui_key_at = 0;
  ax_i32 status = cas_ui_entry_session(&api, &value, definitions);
#ifndef CAS_NOTEBOOK_ARM
  if (status != CAS_UI_SAVE)
    fprintf(stderr, "UI epoch %u returned %d; mode=%u selected=%u cursor=%u history=%u\n",
            ui_epochs, status, value.function_mode, value.selected, value.cursor,
            value.command_history.count);
#endif
  assert(status == CAS_UI_SAVE);
  assert(ui_key_at == ui_key_count && !live && !handles);
  ++ui_epochs;
}
static void ui_contract(void) {
  /* A successful engine result enters the UI; all history allocations and
   * handles must be gone BEFORE its next request reaches the supervisor. */
  value = (struct cas_view){.magic = CAS_PHASE_MAGIC,
                            .version = CAS_PHASE_VERSION,
                            .bytes = sizeof(value),
                            .expression = value_expression,
                            .expression_capacity = CAS_EXPRESSION_BYTES,
                            .math_checkpoint = checkpoint_buffer,
                            .initialized = 1,
                            .heap_budget = CAS_ENGINE_HEAP_BUDGET,
                            .matrix_rows = 2,
                            .matrix_columns = 2,
                            .result_selection = UINT16_MAX,
                            .input_selection = UINT16_MAX,
                            .notebook_pending = 1};
  strcpy(value.expression, "a+1");
  strcpy(value.answer, "9\n");
  strcpy(definitions, "a=8\n");
  enter_ui(AX_KEY_F5);
  assert(!value.notebook_pending && value.notebook_available && value.command_history.count == 2);
  value.function_mode = 4;
  value.selected = 0;
  enter_ui(AX_KEY_F2);
  assert(!strcmp(value.expression, "100!") && strlen(value.answer) == 159 &&
         !strcmp(definitions, "a=8\n"));
  value.function_mode = 4;
  value.selected = 0;
  enter_ui(AX_KEY_F3);
  assert(!strcmp(definitions, "a=7\n"));
  strcpy(value.expression, "a+1");
  value.cursor = 3;
  strcpy(value.answer, "10\n");
  strcpy(definitions, "a=9\n");
  value.notebook_pending = 1;
  enter_ui(AX_KEY_F5);
  assert(value.command_history.count == 3);
  value.function_mode = 4;
  value.selected = 1;
  enter_ui(AX_KEY_F2);
  assert(!strcmp(value.answer, "9\n") && !strcmp(definitions, "a=9\n"));
  value.function_mode = 4;
  value.selected = 1;
  enter_ui(AX_KEY_F3);
  assert(!strcmp(value.answer, "9\n") && !strcmp(definitions, "a=8\n"));
  /* Simulate a new launch's empty POD history and independent current vars. */
  memset(&value.command_history, 0, sizeof(value.command_history));
  value.notebook_available = 0;
  strcpy(definitions, "a=99\n");
  enter_ui(AX_KEY_F5);
  assert(value.command_history.count == 3);
  value.function_mode = 4;
  value.selected = 2;
  enter_ui(AX_KEY_F3);
  assert(!strcmp(value.answer, "10\n") && !strcmp(definitions, "a=9\n"));
  free_sectors = 0;
  value.notebook_pending = 1;
  strcpy(value.answer, "11\n");
  enter_ui(AX_KEY_F5);
  assert(value.notebook_pending && !value.notebook_available && !strcmp(value.answer, "11\n"));
  free_sectors = 4096;
  value.notebook_pending = 0;
  fail_close = 2;
  ui_keys[0] = AX_KEY_F1;
  ui_key_at = 0;
  ui_key_count = 1;
  assert(cas_ui_entry_session(&api, &value, definitions) == AX_E_IO);
  assert(ui_key_at == 1 && live && handles == 1);
  /* Model invocation cleanup, which owns raw allocations and file tokens;
   * it invokes no callback into the retired UI module. */
  assert(!close_file((void*)1, 17));
  for (unsigned i = 0; i < 16; ++i)
    if (allocations[i].pointer)
      assert(!release((void*)1, allocations[i].pointer));
  assert(!live && !handles);
}
static unsigned preview_parts;
static void preview_record(void* context, unsigned part, const char* source) {
  const struct cas_view* expected = context;
  assert(part == preview_parts++);
  assert(!strcmp(source, part ? expected->answer : expected->expression));
}
static uint32_t migration_crc(uint32_t crc, const unsigned char* bytes, size_t count) {
  for (size_t i = 0; i < count; ++i) {
    crc ^= bytes[i];
    for (unsigned bit = 0; bit < 8; ++bit)
      crc = (crc >> 1) ^ (0xedb88320u & (0u - (crc & 1u)));
  }
  return crc;
}
static uint32_t file_crc(const char* name) {
  FILE* file = fopen(name, "rb");
  assert(file);
  unsigned char bytes[512];
  uint32_t crc = UINT32_MAX;
  size_t count;
  while ((count = fread(bytes, 1, sizeof(bytes), file)))
    crc = migration_crc(crc, bytes, count);
  assert(!fclose(file));
  return ~crc;
}
static void typed_history_migration(void) {
  struct cas_notebook book = {0};
  strcpy(value.expression, "1+2");
  strcpy(value.answer, "3\n");
  strcpy(definitions, "last=quote(3)\n");
  assert(!cas_notebook_open(&book, &api));
  assert(!cas_notebook_append(&book, &value, definitions));
  assert(!cas_notebook_save(&book) && book.generation == 1);
  assert(!cas_notebook_close(&book));
  FILE *source = fopen(names[1], "rb"), *legacy = fopen(names[3], "wb+");
  assert(source && legacy);
  unsigned char header[24], buffer[512];
  assert(fread(header, 1, sizeof(header), source) == sizeof(header) && header[4] == 2);
  header[4] = 1;
  uint32_t crc = migration_crc(UINT32_MAX, header, 20);
  assert(fwrite(header, 1, sizeof(header), legacy) == sizeof(header));
  size_t count;
  while ((count = fread(buffer, 1, sizeof(buffer), source))) {
    crc = migration_crc(crc, buffer, count);
    assert(fwrite(buffer, 1, count, legacy) == count);
  }
  for (unsigned i = 0; i < 4; ++i)
    header[20 + i] = (unsigned char)(~crc >> (8u * i));
  assert(!fseek(legacy, 0, SEEK_SET) &&
         fwrite(header, 1, sizeof(header), legacy) == sizeof(header));
  assert(!fclose(source) && !fclose(legacy) && !remove(names[1]));
  uint32_t original = file_crc(names[3]);
  assert(!cas_notebook_load(&book, &api) && book.generation == 1 && book.count == 1);
  assert(!cas_notebook_recall_at(&book, 0, &recalled, restored, 1));
  assert(!strcmp(recalled.answer, "3\n") && !strcmp(restored, "last=quote(3)\n"));
  strcpy(value.expression, "list(1)");
  strcpy(value.answer, "list(1)\n");
  strcpy(definitions, "last=quote(axvalue(\"1L1.Q+1.00000001+1.00000001\"))\n");
  assert(!cas_notebook_append(&book, &value, definitions));
  fail_write = write_calls + 1;
  assert(cas_notebook_save(&book) == AX_E_IO && book.generation == 1);
  fail_write = 0;
  assert(file_crc(names[3]) == original);
  assert(!cas_notebook_save(&book) && book.generation == 2);
  assert(!cas_notebook_close(&book) && !handles && !live);
  assert(!cas_notebook_load(&book, &api) && book.generation == 2 && book.count == 2);
  assert(!cas_notebook_recall_at(&book, 1, &recalled, restored, 1));
  assert(!strcmp(recalled.answer, value.answer) && !strcmp(restored, definitions));
  assert(!cas_notebook_close(&book) && file_crc(names[3]) == original);
  /* Future format versions are rejected even with a complete old fallback. */
  source = fopen(names[0], "rb+");
  assert(source && !fseek(source, 4, SEEK_SET) && fputc(99, source) != EOF && !fclose(source));
  assert(!cas_notebook_load(&book, &api) && book.generation == 1 && book.count == 1);
  assert(!cas_notebook_recall_at(&book, 0, &recalled, restored, 1));
  assert(!strcmp(recalled.answer, "3\n") && !strcmp(restored, "last=quote(3)\n"));
  assert(!cas_notebook_close(&book) && !handles && !live);
  assert(!remove(names[0]) && !remove(names[3]));
}
static void buffered_save_faults(void) {
  struct cas_notebook book = {0};
  assert(!cas_notebook_open(&book, &api));
  for (unsigned i = 0; i < CAS_NOTEBOOK_COUNT; ++i) {
    strcpy(value.expression, "0+1");
    value.expression[0] = (char)('0' + i);
    strcpy(value.answer, "1\n");
    value.answer[0] = (char)('1' + i);
    strcpy(definitions, "last=quote(1)\n");
    definitions[11] = (char)('1' + i);
    assert(!cas_notebook_append(&book, &value, definitions));
  }
  write_limit = 0;
  unsigned before_calls = persistent_write_calls, before_bytes = persistent_write_bytes;
  assert(!cas_notebook_save(&book) && book.generation == 1);
  /* 8 complete 46-byte records: invalid header/body together, then commit. */
  assert(persistent_write_calls - before_calls == 2 &&
         persistent_write_bytes - before_bytes == 416);
  assert(!cas_notebook_close(&book) && !live && !handles);
  uint32_t committed = file_crc(names[1]);
  for (unsigned failure = 1; failure <= 4; ++failure) {
    assert(!cas_notebook_load(&book, &api) && book.generation == 1 && book.count == 8);
    strcpy(value.expression, "1+1");
    strcpy(value.answer, "2\n");
    strcpy(definitions, "last=quote(2)\n");
    assert(!cas_notebook_append(&book, &value, definitions));
    if (failure == 4)
      fail_persistent_seek = 1;
    else {
      /* The third case stops after a successful short prefix of the first
       * combined write; its invalid header cannot publish a generation. */
      write_limit = failure == 3 ? 113u : 0u;
      fail_write = write_calls + (failure == 3 ? 2u : failure);
    }
    assert(cas_notebook_save(&book) == AX_E_IO && book.generation == 1);
    fail_write = 0;
    write_limit = 0;
    assert(!fail_persistent_seek);
    assert(!cas_notebook_close(&book) && !live && !handles);
    assert(file_crc(names[1]) == committed);
    assert(!cas_notebook_load(&book, &api) && book.generation == 1 && book.count == 8);
    assert(!cas_notebook_recall_at(&book, 7, &recalled, restored, 1));
    assert(!strcmp(recalled.expression, "7+1") && !strcmp(recalled.answer, "8\n") &&
           !strcmp(restored, "last=quote(8)\n"));
    assert(!cas_notebook_close(&book) && !live && !handles);
  }
  write_limit = 113;
  assert(!remove(names[0]) && !remove(names[1]));
}
static void cache_working_set(void) {
  const struct axp_config config = {sizeof(config), CAS_NOTEBOOK_LOGICAL_BYTES, 512,
                                    CAS_NOTEBOOK_COUNT + 1u, 8192};
  assert(!axp_required_ram(&config, &preferred_cache_bytes));
  assert(preferred_cache_bytes > 2048 && preferred_cache_bytes <= 8192);
  buffered_save_faults();
  for (unsigned small = 0; small < 2; ++small) {
    deny_preferred_cache = small;
    struct cas_notebook book = {0};
    unsigned before_open = open_calls;
    assert(!cas_notebook_open(&book, &api) && !temporary);
    for (unsigned i = 0; i < CAS_NOTEBOOK_COUNT; ++i) {
      memcpy(value.expression, "0+1", sizeof("0+1"));
      value.expression[0] = (char)('0' + i);
      memcpy(value.answer, "1\n", sizeof("1\n"));
      value.answer[0] = (char)('1' + i);
      memcpy(definitions, "last=quote(1)\n", sizeof("last=quote(1)\n"));
      definitions[11] = (char)('1' + i);
      assert(!cas_notebook_append(&book, &value, definitions));
    }
    assert(!cas_notebook_save(&book) && book.generation == 1);
    assert(!cas_notebook_close(&book) && !handles && !live);
    assert(!cas_notebook_load(&book, &api) && book.count == CAS_NOTEBOOK_COUNT);
    strcpy(value.expression, "1+1");
    strcpy(value.answer, "2\n");
    strcpy(definitions, "last=quote(2)\n");
    assert(!cas_notebook_append(&book, &value, definitions));
    assert(!cas_notebook_save(&book) && book.generation == 2);
    assert(!cas_notebook_history(&book, &recalled.command_history));
    assert(recalled.command_history.count == CAS_NOTEBOOK_COUNT &&
           !strcmp(recalled.command_history.entry[CAS_NOTEBOOK_COUNT - 1u], "1+1"));
    assert(!cas_notebook_recall_at(&book, CAS_NOTEBOOK_COUNT - 1u, &recalled, restored, 1));
    assert(!strcmp(recalled.expression, value.expression) &&
           !strcmp(recalled.answer, value.answer) && !strcmp(restored, definitions));
    struct axp_stats* stats = small ? &compact_stats : &preferred_stats;
    stats->size = sizeof(*stats);
    assert(!axp_get_stats(book.store, stats));
    assert(stats->logical_bytes == CAS_NOTEBOOK_LOGICAL_BYTES && !stats->pinned_pages);
    if (small) {
      assert(stats->cache_pages == 1 && stats->allocated_ram_bytes <= 2048 && stats->page_reads &&
             stats->page_writes);
    } else {
      assert(stats->cache_pages == CAS_NOTEBOOK_COUNT + 1u &&
             stats->allocated_ram_bytes == preferred_cache_bytes && !stats->page_reads &&
             !stats->page_writes && stats->dirty_pages == CAS_NOTEBOOK_COUNT + 1u);
      assert(open_calls == before_open && !temporary && !handles);
      /* Preferred RAM is a cache, never a record-size limit. */
      memset(value.expression, '7', CAS_EXPRESSION_BYTES - 1u);
      value.expression[CAS_EXPRESSION_BYTES - 1u] = 0;
      memset(value.answer, '8', sizeof(value.answer) - 1u);
      value.answer[sizeof(value.answer) - 1u] = 0;
      memset(definitions, 'v', sizeof(definitions) - 1u);
      definitions[sizeof(definitions) - 1u] = 0;
      assert(!cas_notebook_append(&book, &value, definitions));
      assert(!cas_notebook_save(&book) && book.generation == 3);
      assert(!cas_notebook_close(&book) && !handles && !live);
      assert(!cas_notebook_load(&book, &api) && book.count == CAS_NOTEBOOK_COUNT);
      assert(!cas_notebook_recall_at(&book, CAS_NOTEBOOK_COUNT - 1u, &recalled, restored, 1));
      assert(!strcmp(recalled.expression, value.expression) &&
             !strcmp(recalled.answer, value.answer) && !strcmp(restored, definitions));
    }
    assert(!cas_notebook_close(&book) && !handles && !live);
    assert(!remove(names[0]) && !remove(names[1]));
  }
  deny_preferred_cache = 0;
  struct cas_notebook book = {0};
  fail_alloc = 1;
  assert(!cas_notebook_open(&book, &api));
  struct axp_stats stats = {.size = sizeof(stats)};
  assert(!axp_get_stats(book.store, &stats) && stats.cache_pages == 1);
  assert(!cas_notebook_close(&book) && !handles && !live);
  fail_alloc = 2;
  assert(cas_notebook_open(&book, &api) == AX_E_RESOURCE && !book.store && !book.api && !handles &&
         !live);
  unsigned calls = allocation_calls, opens = open_calls;
  transient_error = AX_E_IO;
  assert(!cas_notebook_open(&book, &api) && book.store && !handles &&
         live == preferred_cache_bytes && allocation_calls == calls + 1u && open_calls == opens);
  strcpy(value.expression, "1+1");
  strcpy(value.answer, "2\n");
  strcpy(definitions, "last=quote(2)\n");
  assert(!cas_notebook_append(&book, &value, definitions));
  assert(axp_flush(book.store) == AX_E_IO && !handles && book.count == 1);
  assert(!cas_notebook_recall_at(&book, 0, &recalled, restored, 1) &&
         !strcmp(recalled.answer, value.answer));
  transient_error = AX_E_RESOURCE;
  assert(axp_flush(book.store) == AX_E_RESOURCE && !handles && allocation_calls == calls + 2u &&
         live == preferred_cache_bytes);
  transient_error = 0;
  fail_free = 1;
  assert(cas_notebook_close(&book) == AX_E_IO && book.store && !handles &&
         live == preferred_cache_bytes);
  assert(!cas_notebook_close(&book) && !book.store && !book.api && !handles && !live);
  /* Keep every existing long-record/fault position on the actual compact
   * fallback; admission to the preferred cache is denied, not simulated. */
  deny_preferred_cache = 1;
  open_calls = 0;
}
int main(void) {
  cache_working_set();
  struct cas_notebook book = {0};
  assert(!cas_notebook_close(&book));
  book.pending_release = &book;
  assert(cas_notebook_load(&book, &api) == AX_E_ARGUMENT && book.pending_release == &book);
  assert(cas_notebook_close(&book) == AX_E_ARGUMENT && book.pending_release == &book);
  book.pending_release = NULL;
  for (unsigned variant = 0; variant < 5; ++variant) {
    absent = variant == 0;
    dirty = variant == 1;
    host_owned = variant == 2;
    free_sectors = variant == 3 ? AX_STORAGE_UNKNOWN_FREE : variant == 4 ? 100 : 4096;
    assert(cas_notebook_open(&book, &api) < 0);
    assert(!book.store && !live && !handles && !open_calls);
  }
  absent = dirty = host_owned = 0;
  free_sectors = 4096;
  fail_alloc = 1;
  assert(cas_notebook_open(&book, &api) < 0 && !book.store && !handles && !live);
  assert(!cas_notebook_open(&book, &api));
  struct axp_stats stats = {.size = sizeof(stats)};
  assert(!axp_get_stats(book.store, &stats));
  assert(stats.allocated_ram_bytes <= 2048 && stats.cache_bytes == 512);
  strcpy(value.expression, "100!");
  strcpy(value.answer, "93326215443944152681699238856266700490715968264381621468592963895"
                       "21759999322991560894146397615651828625369792082722375825118521091"
                       "6864000000000000000000000000\n");
  strcpy(definitions, "a=7\n");
  value.answer_approximate = 1;
  assert(!cas_notebook_append(&book, &value, definitions));
  preview_parts = 0;
  assert(!cas_notebook_preview(&book, 0, &value, preview_record) && preview_parts == 2);
  strcpy(restored, "current=9\n");
  assert(!cas_notebook_recall(&book, "100!", &recalled, restored, 0));
  assert(!strcmp(recalled.expression, value.expression) && !strcmp(recalled.answer, value.answer));
  assert(!strcmp(restored, "current=9\n") && recalled.answer_approximate == 1);
  assert(!cas_notebook_recall(&book, "100!", &recalled, restored, 1));
  assert(!strcmp(restored, definitions));
  assert(!cas_notebook_save(&book) && book.generation == 1);
  assert(!cas_notebook_close(&book) && !handles && !live);
  memset(&recalled, 0, sizeof(recalled));
  recalled.expression = recalled_expression;
  recalled.expression_capacity = CAS_EXPRESSION_BYTES;
  assert(!cas_notebook_load(&book, &api) && book.generation == 1 && book.count == 1);
  assert(!cas_notebook_recall_at(&book, 0, &recalled, restored, 1));
  assert(!strcmp(value.answer, recalled.answer) && !strcmp(definitions, restored) &&
         recalled.answer_approximate == 1);
  unchanged(&book, "not-present", 1, AX_E_NOT_FOUND);
  /* Full records force dirty eviction and later page-in under a 512-byte
   * cache; more than the cache's capacity must survive phase-style reentry. */
  for (unsigned i = 0; i < sizeof(value.answer) - 1; ++i)
    value.answer[i] = (char)('0' + i % 10);
  value.answer[sizeof(value.answer) - 1] = 0;
  memset(definitions, 'v', sizeof(definitions) - 1);
  definitions[sizeof(definitions) - 1] = 0;
  unsigned appended = 1;
  for (unsigned i = 0; i < 12; ++i) {
    snprintf(value.expression, CAS_EXPRESSION_BYTES, "case%u", i);
    assert(!cas_notebook_append(&book, &value, definitions));
    ++appended;
    assert(!cas_notebook_recall(&book, value.expression, &recalled, restored, 1));
    assert(!strcmp(recalled.answer, value.answer) && !strcmp(restored, definitions));
  }
  assert(book.count == CAS_NOTEBOOK_COUNT);
  unchanged(&book, "100!", 1, AX_E_NOT_FOUND);
  unchanged(&book, "case3", 1, AX_E_NOT_FOUND);
  assert(!cas_notebook_recall(&book, "case4", &recalled, restored, 1));
  /* Failed writes can only damage the staging slot, never a committed
   * calculation. A later full retry must return all original bytes. */
  unsigned fault_cases = 0;
  for (unsigned failure = 1; failure <= 48; ++failure) {
    uint32_t old_count = book.count, old_staging = book.staging;
    struct cas_notebook_record records[CAS_NOTEBOOK_COUNT];
    memcpy(records, book.records, sizeof(records));
    strcpy(value.expression, "retry");
    fail_write = write_calls + failure;
    assert(cas_notebook_append(&book, &value, definitions) == AX_E_IO);
    fail_write = 0;
    assert(book.count == old_count && book.staging == old_staging &&
           !memcmp(records, book.records, sizeof(records)));
    assert(!cas_notebook_recall(&book, "case4", &recalled, restored, 1));
    ++fault_cases;
  }
  assert(!cas_notebook_append(&book, &value, definitions));
  ++appended;
  assert(!cas_notebook_recall(&book, "retry", &recalled, restored, 1));
  assert(!strcmp(value.answer, recalled.answer) && !strcmp(definitions, restored));
  fail_alloc = 1;
  unchanged(&book, "case5", 1, AX_E_RESOURCE);
  fail_read = read_calls + 1;
  unchanged(&book, "case6", 1, AX_E_IO);
  fail_read = 0;
  assert(!cas_notebook_recall(&book, "retry", &recalled, restored, 1));
  fail_free = 1;
  assert(cas_notebook_recall(&book, "retry", &recalled, restored, 1) == AX_E_IO);
  assert(book.pending_release);
  assert(!cas_notebook_recall(&book, "retry", &recalled, restored, 1) && !book.pending_release);
  /* Each write failure leaves the previous committed file recoverable. */
  unsigned save_faults = 0;
  for (unsigned failure = 1; failure <= 64; ++failure) {
    fail_write = write_calls + failure;
    assert(cas_notebook_save(&book) == AX_E_IO && book.generation == 1 && handles == 1);
    fail_write = 0;
    ++save_faults;
  }
  fail_persistent_close = 1;
  assert(cas_notebook_save(&book) == AX_E_IO && book.generation == 1 && handles == 1);
  assert(!cas_notebook_save(&book) && book.generation == 2 && handles == 1);
  assert(!axp_get_stats(book.store, &stats));
  assert(stats.backed_pages > 100 && stats.page_reads && stats.page_writes &&
         stats.write_bytes > CAS_NOTEBOOK_LOGICAL_BYTES && !stats.pinned_pages);
  assert(!cas_notebook_close(&book) && !handles && !live);
  assert(!cas_notebook_load(&book, &api) && book.generation == 2 && book.count == 8);
  assert(!cas_notebook_history(&book, &recalled.command_history));
  assert(recalled.command_history.count == 8 &&
         !strcmp(recalled.command_history.entry[7], "retry"));
  assert(!cas_notebook_recall_at(&book, 7, &recalled, restored, 1));
  assert(!strcmp(value.answer, recalled.answer) && !strcmp(definitions, restored));
  free_sectors = 0;
  assert(cas_notebook_append(&book, &value, definitions) == AX_E_RESOURCE);
  free_sectors = 4096;
  ax_u32 byte = 0;
  const char corrupt = '!';
  assert(!axp_write(book.store, book.records[book.count - 1u].slot * CAS_NOTEBOOK_SLOT_BYTES + 24,
                    &corrupt, 1, &byte) &&
         byte == 1);
  unchanged(&book, "retry", 1, AX_E_TYPE);
  fail_close = 1;
  assert(cas_notebook_close(&book) == AX_E_IO && book.store && handles);
  assert(!cas_notebook_close(&book) && !book.store && !handles && !live);
  FILE* damaged = fopen(names[0], "rb+");
  assert(damaged && !fseek(damaged, 0, SEEK_SET) && fputc('!', damaged) != EOF && !fclose(damaged));
  assert(!cas_notebook_load(&book, &api) && book.generation == 1 && book.count == 1);
  assert(!cas_notebook_recall_at(&book, 0, &recalled, restored, 1));
  assert(!strcmp(recalled.expression, "100!") && strlen(recalled.answer) == 159 &&
         !strcmp(restored, "a=7\n"));
  assert(!cas_notebook_close(&book) && !handles && !live);
  for (unsigned i = 0; i < 16; ++i) {
    assert(!cas_notebook_open(&book, &api));
    assert(!cas_notebook_append(&book, &value, definitions));
    assert(!cas_notebook_close(&book) && !book.store && !handles && !live);
  }
  ui_contract();
  /* Complete long records cross cache pages. A menu preview must never be
   * persisted or executed as though it were the complete input. */
  assert(!cas_notebook_load(&book, &api));
  memset(value.expression, '7', CAS_EXPRESSION_BYTES - 1u);
  value.expression[CAS_EXPRESSION_BYTES - 1u] = 0;
  memset(value.answer, '8', sizeof(value.answer) - 1u);
  value.answer[sizeof(value.answer) - 1u] = 0;
  strcpy(definitions, "a=12\n");
  assert(!cas_notebook_append(&book, &value, definitions));
  assert(!cas_notebook_save(&book));
  assert(!cas_notebook_close(&book) && !handles && !live);
  assert(!cas_notebook_load(&book, &api));
  assert(!cas_notebook_history(&book, &recalled.command_history));
  unsigned ordinal = book.count - 1u;
  assert(recalled.command_history.preview_mask & (1u << ordinal));
  assert(strlen(recalled.command_history.entry[ordinal]) == HISTORY_LENGTH);
  char preview_session[4096] = "a=12\n";
  assert(!history_append(&recalled.command_history, preview_session, sizeof(preview_session)));
  assert(!strstr(preview_session, "..."));
  assert(!cas_notebook_recall_at(&book, ordinal, &recalled, restored, 1));
  assert(!strcmp(recalled.expression, value.expression) && !strcmp(recalled.answer, value.answer) &&
         !strcmp(restored, definitions));
  /* Corruption beyond the displayed prefix is still covered by its CRC. */
  assert(!axp_write(book.store, book.records[ordinal].slot * CAS_NOTEBOOK_SLOT_BYTES + 24u + 600u,
                    &corrupt, 1, &byte));
  assert(cas_notebook_history(&book, &recalled.command_history) == AX_E_TYPE);
  assert(!cas_notebook_close(&book) && !handles && !live);
  assert(!remove(names[0]) && !remove(names[1]));
  typed_history_migration();
#ifndef CAS_NOTEBOOK_ARM
  printf("{\"status\":\"PASS\",\"host_sanitizers\":[\"address\",\"undefined\"],"
         "\"complete_records\":%u,\"write_fault_positions\":%u,\"save_fault_positions\":%u,"
         "\"repeated_lifecycles\":16,\"ui_epochs_without_retained_owners\":9,"
         "\"failed_ui_cleanup_blocks_evaluation\":true,\"persistent_generation_crc_fallback\":true,"
         "\"typed_format_migration\":true,"
         "\"preferred_cache_bytes\":%u,\"preferred_ram_bytes\":%u,"
         "\"preferred_page_reads\":%u,\"preferred_page_writes\":%u,"
         "\"compact_working_set_reads\":%u,\"compact_working_set_writes\":%u,"
         "\"preferred_allocation_denials\":%u,"
         "\"cache_bytes\":%u,\"library_ram_bytes\":%u,\"logical_bytes\":%u,"
         "\"page_reads\":%u,\"page_writes\":%u,\"read_bytes\":%u,\"write_bytes\":%u,"
         "\"provider_peak_bytes\":%u,\"final_allocations_bytes\":%u,\"final_files\":%u,"
         "\"original_os_execution\":false,\"physical_hardware_execution\":false}\n",
         appended, fault_cases, save_faults, preferred_stats.cache_bytes,
         preferred_stats.allocated_ram_bytes, preferred_stats.page_reads,
         preferred_stats.page_writes, compact_stats.page_reads, compact_stats.page_writes,
         preferred_denials, stats.cache_bytes, stats.allocated_ram_bytes, stats.logical_bytes,
         stats.page_reads, stats.page_writes, stats.read_bytes, stats.write_bytes, peak, live,
         handles);
#else
  extern struct axp_stats cas_notebook_stats;
  extern unsigned cas_notebook_peak;
  cas_notebook_stats = stats;
  cas_notebook_peak = peak;
  assert(appended == 14 && fault_cases == 48 && save_faults == 64);
#endif
  assert(ui_epochs == 9);
  return 0;
}
#ifdef CAS_NOTEBOOK_ARM
struct axp_stats cas_notebook_stats;
unsigned cas_notebook_peak;
#endif
